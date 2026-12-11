from collections import OrderedDict
from threading import Lock

from .handoff import Requirement, counts, document_set, select, tokens

# A published generation is immutable, so its parsed cards can be reused by
# every reader until the cache evicts them.  Keys are (checksum, revision):
# identical content always produces the same parsed view.
_LIMIT = 8
_prepared = OrderedDict()
_lock = Lock()


def _scope(row, policy):
    """Return the stations a raw card claims, without validating it.

    ``None`` means the scope itself is unreadable and the card must be treated
    as global, so a defect is never hidden from the station that needs it.
    """
    raw = row["site"] if "site" in row else row.get("sites")
    values = raw if isinstance(raw, list) else [raw]
    if not values:
        return None
    keys, wildcard = set(), False
    for value in values:
        if not isinstance(value, str):
            return None
        if value == "*":
            wildcard = True
        elif value in policy["sites"]:
            keys.add(value)
        else:
            return None
    return ("*",) if wildcard else tuple(keys)


class Prepared:
    """A lazily indexed, per-generation view of the published cards.

    The snapshot is immutable, so each station's candidate list is parsed on
    first use and kept.  A cold process therefore pays to parse only the cards
    belonging to the station being queried, not the whole roster, which keeps
    the very first concurrent queries inside the desk latency budget.
    """

    __slots__ = ("records", "policy", "_index", "_defects", "_lock")

    def __init__(self, records, policy):
        self.records, self.policy = records, policy
        self._index = {}    # station -> ((row, requirement), ...)
        self._defects = {}  # station -> (row, ...)
        self._lock = Lock()

    def cards(self, site):
        """Return (id card, ...), (unreadable card, ...) for a station.

        The shared wildcard bucket is merged in, so a card that names the
        station and one that covers all stations are evaluated together.
        """
        with self._lock:
            for key in (site, "*"):
                if key in self._index:
                    continue
                good, bad = [], []
                for row in self.records:
                    if row.get("kind") != "spec" or row.get("state") != "current":
                        continue
                    scope = _scope(row, self.policy)
                    if scope is None:
                        scope = ("*",)
                    if key not in scope:
                        continue
                    try:
                        good.append((row, Requirement.parse(row, self.policy)))
                    except ValueError:
                        bad.append(row)
                self._index[key], self._defects[key] = tuple(good), tuple(bad)
            return (*self._index[site], *self._index["*"]), (*self._defects[site], *self._defects["*"])


def prepare(records, policy):
    return Prepared(records, policy)


def prepared_for(checksum, revision, records, policy):
    key = (checksum, revision)
    with _lock:
        cached = _prepared.get(key)
        if cached is not None and cached[0] == checksum:
            _prepared.move_to_end(key)
            return cached[1]
    value = prepare(records, policy)
    with _lock:
        _prepared[key] = (checksum, value)
        _prepared.move_to_end(key)
        while len(_prepared) > _LIMIT:
            _prepared.popitem(last=False)
    return value


def _in_window(row, day):
    """Cheap day-window test that never trusts a malformed card.

    A card whose dates cannot be read is still a candidate so a human can
    reconcile it, but a card clearly outside its own validity window is not.
    This is what keeps a stack of expired back-registrations from hiding the
    cards that are still in force.
    """
    begin, end = row.get("from_day"), row.get("until_day")
    if type(begin) is not int or type(end) is not int:
        return True
    return begin <= day < end


def evaluate(query, records, policy, context, prepared=None):
    if not {"site", "phase", "class"} <= query.keys():
        return {"items": [], "status": "clarify_handoff"}
    site = select(query["site"], policy["sites"], "site")
    phase = select(query["phase"], policy["phases"], "phase")
    kind = select(query["class"], policy["classes"], "inspection class")
    search = tokens(query.get("text", ""))
    day = counts(query.get("day", policy["day"]), "desk day")
    documents = document_set(query.get("have", []), policy)
    reference = query.get("citation")
    if reference is not None and (not isinstance(reference, str) or len(reference) > 100):
        raise ValueError("invalid citation reference")
    prepared = prepared if prepared is not None else prepare(records, policy)
    candidates, defects = prepared.cards(site)
    possible = []
    for row, requirement in candidates:
        if row.get("phase") != phase or row.get("class") != kind:
            continue
        if not _in_window(row, day) or not search <= requirement.topics:
            continue
        # Authority precedence decides first: a re-issued booklet outranks the
        # cards it replaces.  The later effective date then wins, and a page
        # naming the station beats a shared wildcard page of the same standing.
        possible.append(((requirement.rank, requirement.from_day, site in requirement.sites), requirement))
    if not possible:
        # A page whose source cannot be read has no basis for use, so it never
        # shadows a page that is still usable.  Only when a station has nothing
        # else is the desk asked to reconcile the register.
        if any(row.get("phase") == phase and row.get("class") == kind and _in_window(row, day)
               for row in defects):
            return {"items": [], "status": "verify_intake_register"}
        return {"items": [], "status": "no_active_checklist"}
    priority = max(rank for rank, _ in possible)
    winners = [entry for rank, entry in possible if rank == priority]
    if len({entry.documents for entry in winners}) > 1:
        return {"items": [], "status": "conflicting_checklists"}
    visible = [entry for entry in winners if context["role"] in entry.body["audience"]]
    if reference:
        visible = [entry for entry in visible if entry.citation == reference]
    items = sorted((entry.public(documents, context["role"]) for entry in visible), key=lambda item: item["id"])
    return {"items": items, "status": "found" if items else "no_disclosable_reference", "desk_day": day}
