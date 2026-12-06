import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from catalog import apply
from discover import cutoff,is_excluded_island_apartment,save,read
from publish import update_watchlist
from regions import focused_plan, is_excluded_query, plan

DAY=dt.date(2026,12,1)
BASE={"id":"test","name":"Camp","location":"Example","state":"OR","url":"https://example.org/camp","price":120000,"added":"2025-01-01"}
def observe(**fields):
    return {"id":"test","evidence":"Dated listing history","source":BASE["url"],**fields}


class DiscoveryTests(unittest.TestCase):
    def test_calendar_months(self):
        self.assertEqual(cutoff(DAY),dt.date(2026,8,1))
        self.assertEqual(cutoff(dt.date(2024,6,30)),dt.date(2024,2,29))

    def test_exact_boundary_and_unknown(self):
        for observations in [[],[observe(originalListed="2026-08-01")]]:
            public,archive,_=apply([BASE],[],observations,DAY)
            self.assertEqual(len(public),1)
            self.assertFalse(archive)

    def test_archive_and_replay(self):
        obs=[observe(originalListed="2026-07-31")]
        public,archive,_=apply([BASE],[],obs,DAY)
        self.assertEqual(archive[0]["added"],BASE["added"])
        self.assertEqual(apply(public,archive,obs,DAY)[:2],(public,archive))

    def test_price_replay_and_conflict(self):
        obs=[observe(status="active",currentPrice=110000,previousPrice=120000)]
        public,arch,_=apply([BASE],[],obs,DAY)
        self.assertEqual(len(apply(public,arch,obs,DAY)[0][0]["priceHistory"]),1)
        with self.assertRaises(ValueError):
            apply([dict(BASE,price=90000)],[],obs,DAY)

    def test_watch_reduction(self):
        w={"id":"test","url":BASE["url"],"askingUSD":300000}
        first=update_watchlist([],[observe(watch=w)],DAY)
        second=update_watchlist(first,[observe(watch=dict(w,askingUSD=275000))],DAY)
        self.assertEqual(len(second[0]["history"]),2)

    def test_regional_and_historical_queries(self):
        all_jobs=list(plan(DAY,"all"))
        self.assertEqual(len({area for area,_ in all_jobs}),11)
        self.assertEqual({area for area,_ in plan(DAY,"resorts")},{"OR","CA","WA"})
        self.assertTrue(any("historical closure" in q for _,q in all_jobs))
        for planner in (plan, focused_plan):
            queries = list(planner(DAY, "all"))
            self.assertFalse(any("maine" in query.lower() for _, query in queries))
            self.assertTrue(any(area == "SX" and "detached house" in query and "$250,000" in query
                                for area, query in queries))
            self.assertTrue(any(area == "VI" and "St. Croix" in query and "under $250,000" in query
                                for area, query in queries))

    def test_sint_maarten_apartment_queries_and_leads_are_excluded(self):
        self.assertTrue(is_excluded_query("SX", "Sint Maarten studio condo for sale"))
        self.assertTrue(is_excluded_island_apartment({"region": "SX", "title": "Studio apartment in Maho"}))
        self.assertFalse(is_excluded_island_apartment({"region": "SX", "title": "House with a guest studio"}))
        self.assertFalse(is_excluded_island_apartment({"region": "FR", "title": "Condo in France"}))

    def test_publication_rejects_maine_and_only_admits_sint_maarten_houses(self):
        record = dict(BASE, acres=.2, categories=["getaway"],
                      features=["buildings"], image="https://example.org/unit.jpg")
        observation = observe(status="active", identityChecked=True, photoChecked=True,
                              originalListed="2026-11-10")
        with self.assertRaisesRegex(ValueError, "Maine"):
            apply([], [], [dict(observation, record=dict(record, state="ME", acres=2))], DAY)
        house = dict(observation, record=dict(record, state="SX", propertyType="house"), residentialVerified=True,
                     advertisedUSD=True)
        self.assertEqual(apply([], [], [house], DAY)[2]["added"], ["test"])
        with self.assertRaisesRegex(ValueError, "existing dwelling"):
            apply([], [], [dict(house, residentialVerified=False)], DAY)
        with self.assertRaisesRegex(ValueError, "must be houses"):
            apply([], [], [dict(house, record=dict(house["record"], propertyType="condo"))], DAY)

    def test_st_croix_price_type_and_requested_older_listing(self):
        record = dict(BASE, state="VI", island="St. Croix", propertyType="house", acres=.23,
                      price=57000, categories=["getaway"], features=["buildings"], image="https://example.org/house.jpg")
        obs = observe(status="active", identityChecked=True, photoChecked=True,
                      originalListed="2026-03-09", record=record, advertisedUSD=True, residentialVerified=True)
        self.assertEqual(apply([], [], [obs], DAY)[2]["expired"], ["test"])
        rows, archived, result = apply([], [], [dict(obs, keepWhileAvailable=True)], DAY)
        self.assertEqual(result["added"], ["test"])
        self.assertEqual(rows[0]["originalListed"], "2026-03-09")
        self.assertEqual(apply(rows, archived, [], DAY)[0], rows)
        self.assertEqual(apply(rows, archived, [observe(status="sold")], DAY)[0], [])
        with self.assertRaisesRegex(ValueError, "below"):
            apply([], [], [dict(obs, record=dict(record, price=250000))], DAY)
        with self.assertRaisesRegex(ValueError, "houses"):
            apply([], [], [dict(obs, record=dict(record, propertyType="condo"))], DAY)
        self.assertTrue(is_excluded_island_apartment({"region": "VI", "title": "Studio in Christiansted"}))

    def test_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"sub/state.json"
            save(p,{"pages":[1]})
            save(p,{"pages":[1,2]})
            self.assertEqual(read(p)["pages"],[1,2])

    def test_duplicate_alias(self):
        r=dict(BASE,id="alias",acres=2,categories=["getaway"],features=[],image="https://example.org/camp.jpg")
        obs=observe(id="alias",status="active",record=r,identityChecked=True,photoChecked=True,originalListed="2026-11-10")
        public,_,report=apply([BASE],[],[obs],DAY)
        self.assertEqual(public,[BASE])
        self.assertEqual(report["duplicates"],["alias"])
