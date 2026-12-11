import time
from concurrent.futures import ThreadPoolExecutor

from app.domain.contracts import POLICY
from tests.support import CatalogCase, VIEWER

# The seeded defaults describe "south" and "north", so a wider roster must keep
# both.  Injected cards deliberately outrank the seeded samples so the station
# under test is unambiguous.
STATIONS = ["south", "north", "east", "west", "up", "down"]
POLICY_WITH_SIX = {**POLICY, "sites": STATIONS}
LIVE_RANK = 6
SWAP_RANK = 7


def card(station, key, *, until=190, section="A.1", rank=LIVE_RANK, required=None, phase="transfer"):
    return {"kind": "spec", "class": "annual", "phase": phase, "site": station,
            "revision": 1, "state": "current", "from_day": 17, "until_day": until,
            "topics": ["logbook", "handoff"], "id": key, "title": f"{key} annual card",
            "source": f"HP-{key[-3:]}", "section": section, "rank": rank,
            "required": required or ["cover-sheet", "inspection-receipt"],
            "audience": ["viewer", "editor", "publisher"]}


def desk(station, **extra):
    return {"text": "logbook", "site": station, "phase": "transfer", "class": "annual",
            "have": ["cover-sheet"], "day": 90, **extra}


class StationTests(CatalogCase):
    def setUp(self):
        super().setUp()
        self.generation = self.seed()
        self.staged = self.edit("stage", {"policy": POLICY_WITH_SIX}, "stage-six-stations")["revision"]
        self.generation = self.edit("publish", {"revision": self.staged,
                                   "expected_generation": self.generation}, "publish-six-stations")["generation"]

    def ingest_cards(self, records, key, staged=None):
        self.edit("ingest", {"events": [{"id": row["id"], "sequence": 1, "record": row}
                                        for row in records]}, key)
        self.generation = self.edit("publish", {"revision": staged or self.staged,
                                   "expected_generation": self.generation}, f"pub-{key}")["generation"]

    def booklet(self, station, generation=None):
        query = desk(station) if generation is None else desk(station, generation=generation)
        return self.catalog.search(VIEWER, query)

    def test_swapping_in_replacement_pages_keeps_old_booklet_serving(self):
        live = [card(station, f"IS-{index + 1:03d}") for index, station in enumerate(STATIONS)]
        self.ingest_cards(live, "live")
        held = self.generation
        for index, station in enumerate(STATIONS):
            self.assertEqual(self.booklet(station)["items"][0]["id"], live[index]["id"])

        shared = card("*", "IS-900", rank=SWAP_RANK, required=["cover-sheet"])
        shared.pop("site")
        shared["sites"] = STATIONS[:5]
        self.ingest_cards([shared, card("down", "IS-906", rank=SWAP_RANK, required=["cover-sheet"])], "swap")
        self.assertGreater(self.generation, held)

        # Stations holding the new booklet see it, with the receipt waived.
        for station in STATIONS:
            result = self.booklet(station)
            self.assertEqual(result["items"][0]["missing"], [])
            self.assertEqual(result["items"][0]["id"], "IS-906" if station == "down" else "IS-900")

        # A window that reports the booklet still in its hand keeps the old cards.
        for index, station in enumerate(STATIONS):
            pinned = self.booklet(station, held)
            self.assertEqual(pinned["generation"], held)
            self.assertEqual(pinned["latest_generation"], self.generation)
            self.assertEqual(pinned["items"][0]["id"], live[index]["id"])

    def test_back_registered_old_cards_are_kept_but_not_served(self):
        live = [card(station, f"IS-{index + 1:03d}") for index, station in enumerate(STATIONS)]
        self.ingest_cards(live, "live")
        for index, station in enumerate(STATIONS):
            self.ingest_cards([card(station, f"IS-9{index:02d}", until=80, section="")], f"old-{index}")
            for other, expected in enumerate(live):
                self.assertEqual(self.booklet(STATIONS[other])["items"][0]["id"], expected["id"])
        with self.catalog.store.transaction() as db:
            rows = db.execute("SELECT COUNT(*) FROM documents WHERE withdrawn=0").fetchone()[0]
        self.assertGreaterEqual(rows, len(live) + len(STATIONS))

    def test_retrying_an_interrupted_swap_does_not_add_a_second_swap(self):
        live = [card(station, f"IS-{index + 1:03d}") for index, station in enumerate(STATIONS)]
        self.ingest_cards(live, "live")
        staged = self.edit("stage", {"policy": {**POLICY_WITH_SIX, "swap": 1}}, "swap-stage")["revision"]
        first = self.edit("publish", {"revision": staged, "expected_generation": self.generation}, "swap-receipt")
        retry = self.edit("publish", {"revision": staged, "expected_generation": first["generation"]},
                          "swap-receipt-retry")
        self.assertEqual(retry["generation"], first["generation"])
        with self.catalog.store.transaction() as db:
            swaps = db.execute("SELECT COUNT(*) FROM releases").fetchone()[0]
        # Seed, roster policy, roster cards, replacement booklet: no extra swap.
        self.assertEqual(swaps, 4)

    def test_six_desks_share_the_register_within_the_desk_deadline(self):
        cards = []
        for index, station in enumerate(STATIONS):
            cards.extend(card(station, f"IS-{index:02d}{number:03d}", phase="request")
                         for number in range(200))
        cards.extend(card(station, f"IS-7{index:02d}") for index, station in enumerate(STATIONS))
        self.ingest_cards(cards, "roster")

        queries = [{"text": "", "site": station, "phase": "request", "class": "annual",
                    "have": ["cover-sheet"], "day": 90} for station in STATIONS]
        for query in queries:  # first read decodes and verifies the generation
            self.catalog.search(VIEWER, query)

        samples = []

        def work(offset):
            local = []
            for step in range(30):
                start = time.perf_counter()
                self.catalog.search(VIEWER, queries[(offset + step) % len(queries)])
                local.append((time.perf_counter() - start) * 1000)
            return local

        with ThreadPoolExecutor(max_workers=6) as pool:
            for batch in pool.map(work, range(6)):
                samples.extend(batch)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95)]
        self.assertLessEqual(p95, 50 * 0.8, f"p95 {p95:.1f} ms leaves no margin under the 50 ms limit")
