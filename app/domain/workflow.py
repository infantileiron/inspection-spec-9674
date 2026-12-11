from .handoff import Requirement, counts


def apply(command, payload, records, policy, context):
    if command not in {"publish_intake_revision", "expire_intake_source"} or context["role"] != "publisher":
        raise ValueError("handoff register publisher required")
    current = next((row for row in records if row["id"] == payload.get("id") and row.get("kind") == "spec"), None)
    if current is None or current.get("state") != "current" or counts(payload.get("revision"), "revision", 1) != current["revision"]:
        raise ValueError("stale checklist revision")
    note = payload.get("note")
    if not isinstance(note, str) or not 8 <= len(note.strip()) <= 160:
        raise ValueError("provide a receiving desk change note")
    item = {**current, "revision": current["revision"] + 1}
    if command == "expire_intake_source":
        item["until_day"] = counts(payload.get("expiry"), "new expiry", current["from_day"] + 1, current["until_day"] - 1)
    else:
        fields = ("source", "section", "required", "from_day", "until_day")
        item.update({field: payload.get(field) for field in fields})
        if item["source"] == current["source"]:
            raise ValueError("new checklist revision needs a new source")
    amended = Requirement.parse(item, policy)
    item["revision_log"] = [*current.get("revision_log", []), {"previous_source": current["source"],
                            "next_citation": amended.citation, "note": note.strip(), "generation": context["generation"] + 1}]
    return {"changes": [item], "response": {"reference": amended.citation, "until_day": item["until_day"]}}
