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


STATIONS = ["south", "north", "east", "west", "up", "down"]
STATION_POLICY = {**POLICY, "sites": STATIONS}
DESK = {"phase": "transfer", "class": "annual", "have": ["cover-sheet"], "day": 90,
        "text": "logbook"}


def card(station, key, *, until=190, source_day=17, section="A.1", rank=3,
         required=None, fulfill=None):
    return {"kind": "spec", "class": "annual", "phase": "transfer", "site": station,
            "revision": 1, "state": "current", "from_day": source_day, "until_day": until,
            "topics": ["logbook", "handoff"], "id": key, "title": f"{key} annual card",
            "source": f"HP-{key[-3:]}", "section": section, "rank": rank,
            "required": required or ["cover-sheet", "inspection-receipt"],
            "audience": ["viewer", "editor", "publisher"], "fulfill": fulfill}


class BackRegistrationTests(TestCase):
    """The register keeps old cards, but they must not shadow the live ones."""

    def register(self):
        live = [card(station, f"IS-{index + 1:03d}") for index, station in enumerate(STATIONS)]
        return live

    def query(self, station):
        return {**DESK, "site": station}

    def test_expired_back_registrations_do_not_hide_current_cards(self):
        live = self.register()
        register = list(live)
        for index, station in enumerate(STATIONS):
            # Back-registered card: stopped at day 80 and its source page wore off.
            register.append(card(station, f"IS-9{index:02d}", until=80, source_day=1, section=""))
            result = evaluate(self.query(station), register, STATION_POLICY, VIEWER)
            self.assertEqual([row["id"] for row in result["items"]], [live[index]["id"]])
        self.assertEqual(len(register), 12)

    def test_each_station_still_resolves_its_own_current_card(self):
        register = self.register() + [card(station, f"IS-9{index:02d}", until=80, source_day=1, section="")
                                      for index, station in enumerate(STATIONS)]
        for index, station in enumerate(STATIONS):
            result = evaluate(self.query(station), register, STATION_POLICY, VIEWER)
            self.assertEqual(result["status"], "found")
            self.assertEqual(result["items"][0]["id"], f"IS-{index + 1:03d}")

    def test_unreadable_card_for_another_station_is_not_global(self):
        register = self.register()
        register.append(card("north", "IS-900", section=""))
        self.assertEqual(evaluate(self.query("south"), register, STATION_POLICY, VIEWER)["status"], "found")

    def test_unreadable_matching_card_does_not_shadow_a_usable_card(self):
        register = self.register()
        broken = card("south", "IS-901", rank=9, section="")
        result = evaluate(self.query("south"), [*register, broken], STATION_POLICY, VIEWER)
        self.assertEqual([row["id"] for row in result["items"]], [register[0]["id"]])

    def test_unreadable_card_alone_asks_for_reconciliation(self):
        only = [card("east", "IS-902", section="")]
        self.assertEqual(evaluate(self.query("east"), only, STATION_POLICY, VIEWER)["status"],
                         "verify_intake_register")


class ReplacementPageTests(TestCase):
    """Afternoon swap: five stations share one page, the sixth gets its own."""

    def baseline(self):
        return [card(station, f"IS-{index + 1:03d}") for index, station in enumerate(STATIONS)]

    def shared_page(self):
        page = card("*", "IS-900", rank=4, required=["cover-sheet"])
        page["sites"] = STATIONS[:5]
        page.pop("site")
        return page

    def test_shared_page_serves_the_first_five_and_keeps_the_sixth(self):
        register = [*self.baseline(), self.shared_page(), card("down", "IS-906", rank=4, required=["cover-sheet"])]
        for station in STATIONS[:5]:
            result = evaluate({**DESK, "site": station}, register, STATION_POLICY, VIEWER)
            self.assertEqual([row["id"] for row in result["items"]], ["IS-900"])
            self.assertEqual(result["items"][0]["missing"], [])
        sixth = evaluate({**DESK, "site": "down"}, register, STATION_POLICY, VIEWER)
        self.assertEqual([row["id"] for row in sixth["items"]], ["IS-906"])

    def test_shared_page_can_be_published_as_a_single_card(self):
        page = card("*", "IS-900", rank=4, required=["cover-sheet"])
        page["site"] = STATIONS[:5]
        result = evaluate({**DESK, "site": "west"}, [*self.baseline(), page], STATION_POLICY, VIEWER)
        self.assertEqual([row["id"] for row in result["items"]], ["IS-900"])

    def test_new_card_waives_the_receipt_copy(self):
        register = [*self.baseline(), self.shared_page()]
        old = evaluate({**DESK, "site": "east"}, self.baseline(), STATION_POLICY, VIEWER)["items"][0]
        new = evaluate({**DESK, "site": "east"}, register, STATION_POLICY, VIEWER)["items"][0]
        self.assertEqual(old["missing"], ["inspection-receipt"])
        self.assertEqual(new["missing"], [])

    def test_cover_only_desk_still_sees_id_and_outstanding_documents(self):
        register = [*self.baseline(), self.shared_page()]
        result = evaluate({**DESK, "site": "up"}, register, STATION_POLICY, VIEWER)
        self.assertEqual(result["items"][0]["id"], "IS-900")
        self.assertEqual(result["items"][0]["status"], "desk_packet_complete")

    def test_a_page_cannot_be_both_default_and_station_specific(self):
        page = card("*", "IS-902", rank=4, required=["cover-sheet"])
        page["site"] = ["*", "south"]
        # The contradictory page is unusable, so the valid original still serves.
        result = evaluate({**DESK, "site": "south"}, [*self.baseline(), page], STATION_POLICY, VIEWER)
        self.assertEqual([row["id"] for row in result["items"]], ["IS-001"])
