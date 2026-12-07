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
        self.assertEqual(len({area for area,_ in all_jobs}),9)
        self.assertEqual({area for area,_ in plan(DAY,"resorts")},{"OR","CA","WA"})
        self.assertTrue(any("historical closure" in q for _,q in all_jobs))
        for planner in (plan, focused_plan):
            queries = list(planner(DAY, "all"))
            self.assertFalse(any("maine" in query.lower() for _, query in queries))
            self.assertFalse(any(area in {"SX", "VI"} for area, query in queries))
            self.assertTrue(any(area == "OR" and "western Oregon" in query for area, query in queries))
            self.assertTrue(any(area == "WA" and "western Washington" in query for area, query in queries))

    def test_caribbean_geography_exclusion(self):
        self.assertTrue(is_excluded_query("SX", "Sint Maarten house for sale"))
        self.assertTrue(is_excluded_island_apartment({"region":"VI","title":"House"}))
        self.assertTrue(is_excluded_island_apartment({"region":"US","title":"House in St. Croix"}))
        self.assertFalse(is_excluded_island_apartment({"region":"PR","title":"House in Puerto Rico"}))
        self.assertFalse(is_excluded_island_apartment({"region":"MX","title":"Caribbean coast house"}))
        record = dict(BASE, acres=.2, categories=["getaway"], features=["buildings"], image="https://example.org/unit.jpg")
        obs=observe(status="active",identityChecked=True,photoChecked=True,originalListed="2026-11-10",residentialVerified=True,advertisedUSD=True)
        for state in ("SX","VI","JM"):
            with self.assertRaisesRegex(ValueError,"Caribbean"):
                apply([],[],[dict(obs,record=dict(record,state=state))],DAY)
            public,archive,result=apply([dict(record,state=state)],[],[],DAY)
            self.assertEqual(public,[])
            self.assertEqual(archive[0]["added"],BASE["added"])
            self.assertEqual(result["geographyExcluded"],["test"])
        with self.assertRaisesRegex(ValueError,"Maine"):
            apply([],[],[dict(obs,record=dict(record,state="ME"))],DAY)
        self.assertEqual(apply([],[],[dict(obs,record=dict(record,state="PR"))],DAY)[2]["added"],["test"])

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
