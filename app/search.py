from app.domain.contracts import DEMOS
from app.domain.engine import evaluate, prepare, prepared_for
from app.errors import BusinessError, Missing
from app.jsoncodec import dump, integer, object_value
from app.policies import get
from app.postings import lookup
from app.releases import active, checked_snapshot, get_release


def _pinned(db, query):
    """Resolve the booklet a desk reported holding.

    A window that quotes the booklet number it is still working from keeps
    being served from that booklet while colleagues receive the replacement.
    """
    if "generation" not in query:
        return None, None
    generation = integer(query["generation"], "generation", 1)
    release = get_release(db, generation)
    return release, get(db, release["revision"])


def context_for(actor, current, query):
    context = {"actor": actor.name, "role": actor.role,
               "revision": current["revision"], "generation": current["generation"]}
    if "minute" in query:
        context["minute"] = query["minute"]
    return context


def execute(query, rows, policy, context, prepared=None):
    query = object_value(query, "query")
    if sum(len(str(key)) for key in query) > 1500 or len(dump(query).encode("utf-8")) > 16000:
        raise BusinessError("Query exceeds its size limit")
    try:
        result = object_value(evaluate(query, rows, policy, context, prepared), "result")
        items = result.get("items")
        if not isinstance(items, list) or any(not isinstance(item, dict) or
             not isinstance(item.get("id"), str) or not item["id"] for item in items):
            raise BusinessError("Invalid item list returned by search")
        dump(result)
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise BusinessError(str(error)[:300]) from error
    return result


def live_search(db, query, actor):
    query = object_value(query, "query")
    current = active(db)
    if current is None:
        raise Missing("Publish a catalog before searching")
    pinned, pinned_policy = _pinned(db, query)
    release, policy = (pinned, pinned_policy) if pinned is not None else (current, get(db, current["revision"]))
    rows = checked_snapshot(db, release)
    context = context_for(actor, release, query)
    label = query.get("text", "") or ""
    if isinstance(label, str):
        context["lexical_ids"] = lookup(db, release["generation"], label)
    prepared = prepared_for(release["checksum"], release["revision"],
                            [body for _, _, body in rows], policy)
    result = execute(query, [body for _, _, body in rows], policy, context, prepared)
    observed = {**result, "generation": release["generation"], "revision": release["revision"],
                "snapshot": release["checksum"]}
    if pinned is not None:
        # The window is working from a superseded booklet; tell it what the
        # counter has moved on to without changing the answer it is receiving.
        observed["latest_generation"] = current["generation"]
    return observed


def validate_examples(rows, policy, actor, examples=None, current=None, prepared=None):
    current = current or {"revision": 0, "generation": 0}
    cases = examples if examples is not None else DEMOS
    if not isinstance(cases, (list, tuple)) or not 1 <= len(cases) <= 100:
        raise BusinessError("Supply 1–100 query examples")
    if prepared is None:
        # Draft input is mutable, so it is validated against a fresh parse rather
        # than the cache keyed by content that has not been published yet.
        prepared = prepare(rows, policy)
    output = []
    for case in cases:
        if not isinstance(case, (list, tuple)) or len(case) != 2:
            raise BusinessError("Each example is [query, expected_top_id]")
        query, expected = case
        query = object_value(query, "example query")
        if expected is not None and not isinstance(expected, str):
            raise BusinessError("Expected item ID must be a string or null")
        result = execute(query, rows, policy, context_for(actor, current, query), prepared)
        actual = result["items"][0]["id"] if result["items"] else None
        output.append({"expected": expected, "actual": actual, "pass": actual == expected})
    return {"matched": sum(row["pass"] for row in output), "total": len(output), "cases": output}
