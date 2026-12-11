import hashlib
from collections import OrderedDict
from threading import Lock

from app.errors import Conflict, Missing
from app.inventory import change_number, rows_at_head, snapshot_digest
from app.jsoncodec import dump, integer, load
from app.policies import get
from app.postings import build

# Parsed release snapshots are immutable once published, so each reader can
# reuse one decode of a generation.  The mapping is bounded and only ever
# holds values that still match the checksum recorded for that generation.
_CACHE_LIMIT = 8
_snapshots = OrderedDict()
_snapshots_lock = Lock()
# Guards the one-time decode of a generation so concurrent readers wait for a
# single load instead of each materializing their own copy.
_load_lock = Lock()
# Cheap structural summary of each verified generation.  Any change to the
# stored rows changes this summary, which triggers a full digest before the
# cached decode is trusted again.
_summaries = OrderedDict()
_summaries_lock = Lock()

_SHAPE = ("SELECT COUNT(*),COALESCE(SUM(sequence),0),COALESCE(SUM(LENGTH(body)),0),"
          "COALESCE(SUM(LENGTH(document_id)),0) FROM release_documents WHERE generation=?")


def _database_file(db):
    row = db.execute("PRAGMA database_list").fetchone()
    return row[2] if row else ""


def _cache_key(db, generation):
    return (_database_file(db), generation)


def _remember(key, value):
    with _snapshots_lock:
        _snapshots[key] = value
        _snapshots.move_to_end(key)
        while len(_snapshots) > _CACHE_LIMIT:
            _snapshots.popitem(last=False)


def _forget(key):
    with _snapshots_lock:
        _snapshots.pop(key, None)
    with _summaries_lock:
        _summaries.pop(key, None)


def shape(db, generation):
    return tuple(db.execute(_SHAPE, (generation,)).fetchone())


def raw_digest(db, generation):
    """Digest a stored generation without decoding any record body.

    ``snapshot_digest`` hashes ``[[id, sequence, body], ...]`` where each body
    is the canonical JSON already stored in ``release_documents``.  SQLite
    assembles those same bytes (``json_quote`` matches the canonical encoder),
    so the digest is exact while avoiding a decode and re-encode per record.
    """
    row = db.execute(
        "SELECT group_concat('['||json_quote(document_id)||','||sequence||','||body||']',',') "
        "FROM (SELECT document_id,sequence,body FROM release_documents "
        "WHERE generation=? ORDER BY document_id)", (generation,)).fetchone()
    return hashlib.sha256(("[" + (row[0] or "") + "]").encode("utf-8")).hexdigest()


def active(db):
    row = db.execute("SELECT releases.* FROM releases JOIN live USING(generation)").fetchone()
    return dict(row) if row else None


def require_generation(db, expected):
    integer(expected, "expected_generation")
    current = active(db)
    observed = current["generation"] if current else 0
    if observed != expected:
        raise Conflict("Publication changed", details={"generation": observed})
    return current


def get_release(db, generation):
    integer(generation, "generation", 1)
    row = db.execute("SELECT * FROM releases WHERE generation=?", (generation,)).fetchone()
    if row is None:
        raise Missing("Release does not exist")
    return dict(row)


def all_releases(db):
    return [dict(row) for row in db.execute("SELECT * FROM releases ORDER BY generation DESC LIMIT 100")]


def materialized(db, generation):
    return [(row["document_id"], row["sequence"], load(row["body"])) for row in db.execute(
        "SELECT * FROM release_documents WHERE generation=? ORDER BY document_id", (generation,))]


def checked_snapshot(db, release):
    generation = release["generation"]
    key = _cache_key(db, generation)
    observed = shape(db, generation)
    with _snapshots_lock:
        cached = _snapshots.get(key)
        if cached is not None:
            _snapshots.move_to_end(key)
    with _summaries_lock:
        verified = _summaries.get(key)
    if cached is not None and verified == observed:
        return cached[1]
    # The publication's checksum must stay a live proof of what is stored, so a
    # generation is fully digested before its decode is trusted.  Reading the
    # (cheap) structural summary first means the digest only runs when the rows
    # could actually have changed.
    with _load_lock:
        with _snapshots_lock:
            cached = _snapshots.get(key)
        if cached is not None:
            with _summaries_lock:
                verified = _summaries.get(key)
            if verified == observed:
                return cached[1]
        if raw_digest(db, generation) != release["checksum"]:
            _forget(key)
            raise Conflict("Published snapshot does not match its checksum")
        with _summaries_lock:
            _summaries[key] = observed
            _summaries.move_to_end(key)
            while len(_summaries) > _CACHE_LIMIT:
                _summaries.popitem(last=False)
        rows = materialized(db, generation)
        _remember(key, (release["checksum"], rows))
        return rows


def publish(db, revision, expected, actor, reason="publish", target=None):
    previous = require_generation(db, expected)
    get(db, revision)
    if target is None:
        records = rows_at_head(db)
    else:
        template = checked_snapshot(db, get_release(db, target))
        current_by_id = {key: (seq, body) for key, seq, body in rows_at_head(db)}
        # A new value, ACL or withdrawal supersedes the historical value even during rollback.
        records = [(key, *current_by_id[key]) for key, _, _ in template if key in current_by_id]
    signature = snapshot_digest(records)
    high_water = change_number(db)
    if previous and reason == "publish" and all(
        previous[key] == value for key, value in
        (("checksum", signature), ("revision", revision), ("high_water", high_water))
    ):
        return previous
    generation = db.execute(
        "INSERT INTO releases(revision,parent,high_water,checksum,reason,actor) VALUES (?,?,?,?,?,?)",
        (revision, previous["generation"] if previous else None, high_water, signature, reason, actor)
    ).lastrowid
    db.executemany("INSERT INTO release_documents VALUES (?,?,?,?)",
                   [(generation, key, sequence, dump(body)) for key, sequence, body in records])
    build(db, generation, previous["generation"] if previous else None, records)
    db.execute("INSERT INTO live VALUES (1,?) ON CONFLICT(singleton) DO UPDATE SET generation=excluded.generation",
               (generation,))
    return get_release(db, generation)
