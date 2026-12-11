from .handoff import Requirement, counts, document_set, select, tokens


def evaluate(query, records, policy, context):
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
    possible = []
    for row in records:
        if row.get("kind") != "spec" or row.get("state") != "current" or row.get("phase") != phase or row.get("class") != kind:
            continue
        if row.get("site") not in (site, "*"):
            continue
        try:
            requirement = Requirement.parse(row, policy)
        except ValueError:
            return {"items": [], "status": "verify_intake_register"}
        if not row["from_day"] <= day < row["until_day"] or not search <= requirement.topics:
            continue
        possible.append(((row["site"] == site, row["rank"], row["from_day"]), requirement))
    if not possible:
        return {"items": [], "status": "no_active_checklist"}
    priority = max(rank for rank, _ in possible)
    winners = [entry for rank, entry in possible if rank == priority]
    if len({row.documents for row in winners}) > 1:
        return {"items": [], "status": "conflicting_checklists"}
    visible = [entry for entry in winners if context["role"] in entry.body["audience"]]
    if reference:
        visible = [entry for entry in visible if entry.citation == reference]
    items = sorted((entry.public(documents, context["role"]) for entry in visible), key=lambda item: item["id"])
    return {"items": items, "status": "found" if items else "no_disclosable_reference", "desk_day": day}
