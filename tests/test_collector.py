"""Regression coverage for source failures, interruption and read-only collection."""
import contextlib
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import checkpoint
import collect
import discover
import regions
import sources


class Collector(unittest.TestCase):
    def test_a_source_with_results_retries_only_failed_pages(self):
        home="https://agency.example"
        first=b'<link rel="next" href="/page/2"><a href="/listing/one">One</a>'
        second=b'<a href="/listing/two">Two</a>'
        source={"domain":"agency.example","region":"OR"}
        with patch.object(sources,"fetch",side_effect=[(home,"text/html",first),ValueError("blocked")]):
            prior=sources.inventory(source)
        self.assertEqual(prior["remaining"],[home+"/page/2"])
        self.assertEqual(len(prior["results"]),1)
        with patch.object(sources,"fetch",return_value=(home+"/page/2","text/html",second)) as fetch:
            final=sources.inventory(source,prior)
        fetch.assert_called_once_with(home+"/page/2")
        self.assertEqual(final["remaining"],[])
        self.assertEqual(len(final["results"]),2)

    def test_explicit_inventory_budget_resumes_pagination(self):
        home="https://agency.example"
        source={"domain":"agency.example","region":"OR"}
        with patch.object(sources,"fetch",return_value=(home,"text/html",
                          b'<link rel="next" href="/page/2"><a href="/listing/one">One</a>')):
            state=sources.inventory(source,max_pages=1)
        self.assertEqual(state["remaining"],[home+"/page/2"])
        self.assertEqual(len(state["results"]),1)

    def test_challenged_page_cannot_count_as_searched(self):
        home="https://agency.example"
        with patch.object(sources,"fetch",return_value=(home,"text/html",
                          b'<title>Just a moment...</title><a href="/listing/fake">property</a>')):
            state=sources.inventory({"domain":"agency.example","region":"OR"})
        self.assertEqual(state["remaining"],[home])
        self.assertEqual(state["results"],[])
        self.assertIn("challenge",state["visits"][0]["error"])

    def test_parser_requires_explicit_no_results_before_marking_empty(self):
        query="Oregon test"
        with patch.object(regions,"fetch",return_value=("test","text/html",b"<html>blocked</html>")):
            self.assertFalse(regions.page(query,0,"duckduckgo").confirmed_empty)
        markup=b'<div class="no-results">No results found</div>'
        with patch.object(regions,"fetch",return_value=("test","text/html",markup)):
            self.assertTrue(regions.page(query,0,"duckduckgo").confirmed_empty)

    def test_query_page_cap_is_resumable(self):
        query="Oregon former mill for sale"
        with tempfile.TemporaryDirectory() as temp,patch.object(regions,"PRIVATE",Path(temp)):
            def search(job):
                area,q,n=job
                return [{"url":f"https://test.example/listing/{n}","region":area}],[{"matches":1}]
            with patch.object(regions,"search",side_effect=search) as mocked:
                for _ in range(2):
                    list(regions.discover("all",workers=1,page_limit=1,
                                          planner=lambda *a:[("OR",query)]))
            self.assertEqual([c.args[0][2] for c in mocked.call_args_list],[0,1])

    def test_restoring_checkpoint_does_not_restore_a_stale_source_failure(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(checkpoint,"PRIVATE",Path(temp)):
            path="2026-12-05-all-inventory.json"
            success={"updatedAt":"2026-12-05T12:00:00+00:00","remaining":[]}
            failure={"updatedAt":"2026-12-05T11:00:00+00:00","remaining":["failed"]}
            checkpoint.restore({path:{"one":failure}})
            checkpoint.restore({path:{"one":success}})
            checkpoint.restore({path:{"one":failure,"two":failure}})
            result=discover.read(Path(temp)/path)
            self.assertEqual(result,{"one":success,"two":failure})

    def test_sources_and_regional_routes_are_combined_without_publishing(self):
        day=dt.date(2026,12,5)
        with tempfile.TemporaryDirectory() as temp,contextlib.ExitStack() as patcher:
            private=Path(temp)
            for module in (collect,checkpoint):
                patcher.enter_context(patch.object(module,"PRIVATE",private))
                patcher.enter_context(patch.object(module,"today",return_value=day))
            patcher.enter_context(patch.object(collect,"focused_plan",return_value=[
                ("OR","camp"),("FR","camp")]))
            patcher.enter_context(patch.object(collect,"configured_sources",return_value={
                "source.example":{"region":"OR"},"blocked.example":{"region":"FR"}}))
            patcher.enter_context(patch.object(collect,"discover",return_value=[
                {"url":"https://www.source.example/listing/1?utm_source=x","region":"OR"}]))
            def inventory(*args):
                discover.save(private/f"{day}-all-inventory.json",{
                    "source.example":{"visits":[{"links":2}],"results":[
                        {"url":"https://source.example/listing/1","region":"OR"}]},
                    "blocked.example":{"visits":[{"error":"403"}],"results":[]},
                })
            patcher.enter_context(patch.object(collect,"inventories",side_effect=inventory))
            summary=collect.collect("all")
            self.assertEqual(summary["rawLeadCount"],1)
            self.assertFalse(summary["coverageComplete"])
            queue=discover.read(private/f"{day}-all-leads.json")
            self.assertEqual(queue[0]["lanes"],["regional search","source.example"])
            self.assertEqual(summary["regions"]["FR"]["sources"][0]["status"],"blocked")
            self.assertFalse((private/"listings.json").exists())


if __name__=="__main__":
    unittest.main()
