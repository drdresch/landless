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

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

class Pipeline(unittest.TestCase):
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
            self.assertEqual(called[-1]["properties"],1)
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
