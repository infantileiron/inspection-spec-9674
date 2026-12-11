from dataclasses import dataclass
import re
from unicodedata import normalize


def counts(value, name, start=0, stop=100000):
    if type(value) is not int or not start <= value <= stop:
        raise ValueError(f"invalid {name}")
    return value


def select(value, choices, field):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"unknown {field}")
    return value


def tokens(value):
    if not isinstance(value, str) or len(value) > 140:
        raise ValueError("invalid handoff question text")
    return set(re.findall(r"[^\W_]+", normalize("NFKC", value).casefold()))


def document_set(value, policy):
    if not isinstance(value, list) or len(value) > 25:
        raise ValueError("invalid intake document list")
    return {select(item, policy["documents"], "intake document") for item in value}


@dataclass(frozen=True)
class Requirement:
    body: dict
    citation: str
    documents: frozenset[str]
    topics: frozenset[str]

    @classmethod
    def parse(cls, row, policy):
        begin = counts(row.get("from_day"), "publication date")
        counts(row.get("until_day"), "expiry date", begin + 1)
        counts(row.get("revision"), "revision", 1)
        counts(row.get("rank"), "authority precedence", 0, 20)
        site = select(row.get("site"), [*policy["sites"], "*"], "site")
        select(row.get("phase"), policy["phases"], "phase")
        select(row.get("class"), policy["classes"], "kind of external inspection")
        for field in ("source", "section"):
            value = row.get(field)
            if not isinstance(value, str) or not re.fullmatch(r"[A-Z0-9.-]{2,25}", value):
                raise ValueError("invalid receiving manual excerpt reference")
        roles = row.get("audience")
        if not isinstance(roles, list) or not roles or any(role not in ("viewer", "editor", "publisher") for role in roles):
            raise ValueError("invalid manual access audience")
        raw = row.get("topics")
        if not isinstance(raw, list) or not raw or len(raw) > 12 or not tokens(row.get("title")):
            raise ValueError(f"invalid title or topics for {site}")
        all_topics = set().union(*(tokens(topic) for topic in raw))
        documents = document_set(row.get("required"), policy)
        if not documents:
            raise ValueError("receiving rule must have required records")
        return cls(row, f"{row['id']}:{row['revision']}:{row['source']}", frozenset(documents), frozenset(all_topics))

    def public(self, have, actor):
        row = self.body
        missing = sorted(self.documents - have)
        return {"id": row["id"], "title": row["title"], "citation": self.citation, "reference": row["section"],
                "source": row["source"], "revision": row["revision"], "missing": missing,
                "status": "need_documents" if missing else "desk_packet_complete",
                "appendix": row.get("restricted_appendix") if actor == "publisher" else None}
