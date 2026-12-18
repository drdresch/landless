"""Exercise checkpoints, actual Git conflict replay and HTTP deployment verification."""
import argparse
import contextlib
import datetime as dt
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import catalog
import checkpoint
import daily
import discover
import publish
import regions
import verify
import sources
import search_coverage

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

class Pipeline(unittest.TestCase):
    def test_maine_search_checkpoint_is_not_retried(self):
        day = dt.date(2026, 12, 6)
        with tempfile.TemporaryDirectory() as temp:
            private = Path(temp)
            prior = private/"jobs"/"2026-12-05"/"all"/"US"/"prior.json"
            discover.save(prior, {"query": "Maine camp for sale", "area": "US",
                                  "pages": [{"number": 0, "attempts": []}],
                                  "next": 1, "results": {}, "done": False})
            with patch.object(regions, "PRIVATE", private), patch.object(regions, "today", return_value=day), \
                    patch.object(regions, "search") as search:
                self.assertEqual(list(regions.discover("all", planner=lambda *args: [])), [])
                search.assert_not_called()

    def test_direct_inventory_follows_next(self):
        pages={
            'https://agency.example': '<link rel="next" href="/page/2"><a href="/listing/one">One</a>',
            'https://agency.example/page/2': '<a href="/listing/two">Two</a><a rel="next" href="/page/2">Next</a>',
        }
        with patch.object(sources,"fetch",side_effect=lambda u:(u,"text/html",pages[u].encode())):
            found=sources.inventory({"domain":"agency.example","region":"OR"})
        self.assertEqual([r["title"] for r in found["results"]],["One","Two"])
        self.assertEqual(len(found["visits"]),2)

    def test_pages_fallback_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def page(query,number,engine):
                if engine!="bing":raise OSError("upstream unavailable")
                return [("Camp for sale","https://example.org/property/"+str(min(number,1)))]
            query=[("OR","Oregon former campground for sale")]
            with patch.object(regions,"PRIVATE",root),patch.object(regions,"plan",return_value=query),patch.object(regions,"page",side_effect=page) as provider:
                rows=list(regions.discover("resorts",workers=1))
                self.assertEqual(len(rows),2)
                self.assertEqual(provider.call_count,9)
                self.assertEqual(len(list(regions.discover("resorts",workers=1))),2)
                self.assertEqual(provider.call_count,9)

    def test_morning_queue_starts_each_region_before_more_queries_in_one(self):
        day = dt.date(2026, 12, 4)
        planned = [("OR", "Oregon 1"), ("OR", "Oregon 2"),
                   ("WA", "Washington 1"), ("WA", "Washington 2"),
                   ("FR", "France 1"), ("PR", "Puerto Rico 1")]
        with tempfile.TemporaryDirectory() as temp:
            private = Path(temp)
            with patch.object(regions, "PRIVATE", private), patch.object(regions, "today", return_value=day), \
                    patch.object(regions, "plan", return_value=planned), \
                    patch.object(regions, "search", return_value=([], [{"engine": "brave", "matches": 0}])) as search:
                list(regions.discover("all", workers=1))
            searched = [call.args[0][0] for call in search.call_args_list]
            expected_first_pass = [area for area in regions.REGION_ORDER
                                   if area in {"OR", "WA", "FR", "PR"}]
            self.assertEqual(searched, expected_first_pass + ["OR", "WA"])

    def test_blocked_first_page_retries_next_day_even_if_query_changes(self):
        first = dt.date(2026, 12, 3)
        second = first + dt.timedelta(days=1)
        old = "Oregon camp for sale"
        fresh = "France mill for sale"
        with tempfile.TemporaryDirectory() as temp:
            private = Path(temp)
            with patch.object(regions,"PRIVATE",private), patch.object(regions,"today",return_value=first), \
                    patch.object(regions,"plan",return_value=[("OR",old)]), \
                    patch.object(regions,"search",return_value=([],[{"engine":"brave","error":"HTTP 403"}])):
                self.assertEqual(list(regions.discover("all",workers=1)),[])
            with patch.object(regions,"PRIVATE",private), patch.object(regions,"today",return_value=second), \
                    patch.object(regions,"plan",return_value=[("FR",fresh)]), \
                    patch.object(regions,"search",return_value=([],[{"engine":"brave","matches":0}])) as search:
                list(regions.discover("all",workers=1))
                self.assertEqual([call.args[0] for call in search.call_args_list],
                                 [("FR",fresh,0),("OR",old,0)])
            path=next((private/"jobs"/str(second)/"all"/"OR").glob("*.json"))
            self.assertEqual([page["date"] for page in discover.read(path)["pages"]],[str(first),str(second)])

    def test_backlog_and_fresh_pass_both_run_when_query_is_still_planned(self):
        day=dt.date(2026,12,4)
        query="Oregon camp for sale"
        with tempfile.TemporaryDirectory() as temp:
            private=Path(temp)
            previous=private/"jobs"/"2026-12-03"/"all"/"OR"/"prior.json"
            discover.save(previous,{"query":query,"area":"OR","pages":[{"number":0,"attempts":[]}],
                                    "next":1,"results":{},"done":False})
            with patch.object(regions,"PRIVATE",private), patch.object(regions,"today",return_value=day), \
                    patch.object(regions,"plan",return_value=[("OR",query)]), \
                    patch.object(regions,"search",return_value=([],[{"engine":"brave","matches":0}])) as search:
                list(regions.discover("all",workers=1))
            self.assertEqual([call.args[0][2] for call in search.call_args_list],[0,1])

    def test_coverage_discloses_real_gaps_by_region_and_source(self):
        day=dt.date(2026,12,4)
        with tempfile.TemporaryDirectory() as temp:
            private=Path(temp)
            root=private/"jobs"/str(day)/"all"
            plan=[("OR","camp"),("OR","blocked"),("FR","mill"),("MX","casa")]
            for area,q,attempt in [
                ("OR","camp",{"matches":2}),("OR","blocked",{"error":"HTTP 403"}),
                ("FR","mill",{"matches":0}),
            ]:
                discover.save(root/area/(q+".json"),{"area":area,"query":q,"done":q=="camp",
                    "pages":[{"date":str(day),"attempts":[attempt]}]})
            sources_list={domain:{"region":region} for domain,region in
                          [("one.example","OR"),("two.example","OR"),("three.example","FR"),("four.example","PR")]}
            discover.save(private/(str(day)+"-all-inventory.json"),{
                "one.example":{"visits":[{"links":20}],"results":[{"url":"listing"}]},
                "two.example":{"visits":[{"error":"HTTP 403"}],"results":[]},
                "three.example":{"visits":[{"links":20}],"results":[]},
            })
            with patch.object(search_coverage,"plan",return_value=plan):
                report=search_coverage.summarize(private,day,"all",sources_list)
            self.assertFalse(report["coverageComplete"])
            self.assertEqual(report["counts"]["sources"],dict(searched=1,blocked=1,notReached=1,unverified=1))
            self.assertEqual(report["regions"]["OR"]["counts"]["queries"]["searched"],1)
            self.assertEqual(report["regions"]["FR"]["counts"]["queries"]["unverified"],1)
            self.assertEqual(report["regions"]["MX"]["counts"]["queries"]["notReached"],1)

    def test_full_daily_run_saves_incomplete_receipt_without_skipping_publication(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            private=Path(temp)
            day=dt.date(2026,12,4)
            stack.enter_context(patch.object(daily,"PRIVATE",private))
            stack.enter_context(patch.object(checkpoint,"PRIVATE",private))
            stack.enter_context(patch.object(daily,"today",return_value=day))
            stack.enter_context(patch.object(checkpoint,"today",return_value=day))
            stack.enter_context(patch.object(daily,"run"))
            stack.enter_context(patch.object(daily,"inventories",return_value=[]))
            stack.enter_context(patch.object(daily,"configured_sources",return_value={"a.example":{"region":"FR"}}))
            stack.enter_context(patch.object(search_coverage,"plan",return_value=[("FR","moulin à vendre")]))
            pub=stack.enter_context(patch.object(daily,"publish",return_value={"needsReview":[],"added":["verified"]}))
            with self.assertRaises(SystemExit) as stopped:
                daily.daily(argparse.Namespace(scope="all",region=None,category=None,sync=False,
                                                workers=1,review=None))
            self.assertEqual(stopped.exception.code,1)
            self.assertEqual(pub.call_count,1)
            receipt=discover.read(private/"2026-12-04-all-coverage.json")
            self.assertFalse(receipt["coverageComplete"])
            self.assertEqual(receipt["regions"]["FR"]["counts"]["queries"]["notReached"],1)
            bundle=next((private/"journal"/str(day)/"all").glob("*.gz"))
            (private/"2026-12-04-all-coverage.json").unlink()
            checkpoint.restore_all("all")
            self.assertEqual(discover.read(private/"2026-12-04-all-coverage.json"),receipt)

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as temp,contextlib.ExitStack() as stack:
            base=Path(temp)
            remote=base/"remote.git"
            checkout=base/"work"
            checkout.mkdir()
            git=publish.git
            git(base,"init","--bare","-b","main",str(remote))
            git(checkout,"init","-b","main")
            git(checkout,"config","user.name","Pipeline test")
            git(checkout,"config","user.email","pipeline@example.invalid")
            git(checkout,"remote","add","origin",str(remote))
            private=checkout/"research/pipeline"
            private.mkdir(parents=True)
            public=base/"production"
            public.mkdir()
            server=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Quiet,directory=str(public)))
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            stack.callback(server.server_close)
            stack.callback(server.shutdown)
            site="http://127.0.0.1:"+str(server.server_port)
            (public/"camp.html").write_text("<html><p>"+"Local campground for sale. "*20+"</p></html>")
            record={"id":"camp","state":"OR","price":140000,"location":"Example","name":"Camp","url":site+"/camp.html","added":str(discover.today())}
            expired=dict(record,id="expired",url=site+"/other",originalDateSource="https://example.org/date",originalListed="2020-01-01")
            discover.save(checkout/"listings.json",[record,expired])
            git(checkout,"add",".")
            git(checkout,"commit","-m","Test catalog")
            git(checkout,"push","origin","main")
            for module in [discover,publish,regions,checkpoint]:
                for key,val in [("ROOT",checkout),("PRIVATE",private)]:
                    stack.enter_context(patch.object(module,key,val))
            stack.enter_context(patch.object(daily,"PRIVATE",private))
            called=[]
            def check(data,commit=None):
                latest=git(remote,"rev-parse","main")
                live=subprocess.check_output(["git","--git-dir",str(remote),"show","main:listings.json"])
                (public/"listings.json").write_bytes(live)
                import hashlib
                (public/"release.json").write_text(json.dumps({"commit":latest,"catalogSHA256":hashlib.sha256(live).hexdigest()}))
                called.append(verify.verify(data,commit,site,timeout=2))
                return called[-1]
            stack.enter_context(patch.object(publish,"verify",side_effect=check))
            original=publish.git
            raced=[]
            def race(folder,*args):
                if args[:1]==("push",) and not raced:
                    raced.append(True)
                    other=base/"concurrent"
                    git(base,"clone",str(remote),str(other))
                    git(other,"config","user.name","Concurrent")
                    git(other,"config","user.email","concurrent@example.invalid")
                    rows=discover.read(other/"listings.json")
                    rows[0]["notes"]="concurrent edit"
                    discover.save(other/"listings.json",rows)
                    git(other,"add","listings.json")
                    git(other,"commit","-m","Concurrent change")
                    git(other,"push","origin","main")
                return original(folder,*args)
            stack.enter_context(patch.object(publish,"git",side_effect=race))
            leads=base/"leads.json"
            discover.save(leads,[{"url":site+"/camp.html","region":"OR"}])
            obs=base/"batch.json"
            discover.save(obs,[{"id":"camp","status":"active","currentPrice":120000,"previousPrice":140000,"source":"https://example.org/price","evidence":"Test price history"}])
            args=argparse.Namespace(scope="resorts",region="OR",category="former campground",review=[obs],workers=1,cache=None,leads=leads,sync=True)
            daily.daily(args)
            self.assertEqual(called[-1]["properties"],2)
            self.assertIn("expired",{r["id"] for r in json.loads(git(remote,"show","main:listings.json"))})
            result=json.loads(git(remote,"show","main:listings.json"))[0]
            self.assertEqual(result["notes"],"concurrent edit")
            self.assertEqual(result["price"],120000)
            self.assertTrue(raced)
            p=next(private.glob("*-checks.json"))
            p.unlink()
            checkpoint.restore_all()
            self.assertTrue(any("page opened" in x["status"] for x in discover.read(p)["checks"].values()))
            daily.daily(args)
            self.assertEqual(len(json.loads(git(remote,"show","main:listings.json"))[0]["priceHistory"]),1)

if __name__=="__main__":unittest.main()
