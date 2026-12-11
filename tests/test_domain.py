from unittest import TestCase

from app.domain.contracts import DEMOS, MAIN, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


ACTOR = {"actor": "paperwork-qa", "role": "publisher", "generation": 1}
VIEWER = {**ACTOR, "role": "viewer"}
EXPIRE = {"id": "IS-601", "revision": 1, "expiry": 90, "note": "Handoff form reached its expiry"}


class IntakeSpecTests(TestCase):
    def test_seed(self):
        for query, expected in DEMOS:
            self.assertEqual(next((row["id"] for row in evaluate(query, RECORDS, POLICY, VIEWER)["items"]), None), expected)

    def test_diff_between_provided_and_required(self):
        proof = evaluate(MAIN, RECORDS, POLICY, VIEWER)["items"][0]
        self.assertEqual(proof["missing"], ["inspection-receipt"])
        self.assertEqual(proof["status"], "need_documents")

    def test_viewer_cannot_read_restricted_appendix(self):
        self.assertIsNone(evaluate(MAIN, RECORDS, POLICY, VIEWER)["items"][0]["appendix"])
        self.assertIn("QA-11", evaluate(MAIN, RECORDS, POLICY, ACTOR)["items"][0]["appendix"])

    def test_hidden_north_checklist_blocks_default_fallback(self):
        result = evaluate({**MAIN, "site": "north"}, RECORDS, POLICY, VIEWER)
        self.assertEqual(result["status"], "no_disclosable_reference")
        self.assertFalse(result["items"])

    def test_expired_specific_checklist_changes_lookup(self):
        change = apply("expire_intake_source", EXPIRE, RECORDS, POLICY, ACTOR)["changes"][0]
        self.assertEqual(evaluate(MAIN, [change, *RECORDS[1:]], POLICY, VIEWER)["items"][0]["id"], "IS-603")
        result = evaluate({**MAIN, "citation": "IS-601:1:HP-11"}, [change, *RECORDS[1:]], POLICY, VIEWER)
        self.assertFalse(result["items"])

    def test_scope_conflict_stops_desk_packet(self):
        duplicate = {**RECORDS[0], "id": "IS-699", "required": ["intake-log"]}
        self.assertEqual(evaluate(MAIN, [*RECORDS, duplicate], POLICY, VIEWER)["status"], "conflicting_checklists")

    def test_unknown_signed_record_does_not_count_as_covered(self):
        with self.assertRaisesRegex(ValueError, "intake document"):
            evaluate({**MAIN, "have": ["receipt"]}, RECORDS, POLICY, VIEWER)

    def test_new_source_cannot_reuse_old_source_identifier(self):
        with self.assertRaisesRegex(ValueError, "new source"):
            apply("publish_intake_revision", {**EXPIRE, "source": "HP-11"}, RECORDS, POLICY, ACTOR)

    def test_expiry_requires_role_and_revision(self):
        with self.assertRaisesRegex(ValueError, "publisher"):
            apply("expire_intake_source", EXPIRE, RECORDS, POLICY, VIEWER)
        with self.assertRaisesRegex(ValueError, "stale"):
            apply("expire_intake_source", {**EXPIRE, "revision": 2}, RECORDS, POLICY, ACTOR)
