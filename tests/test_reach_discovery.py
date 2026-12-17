import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from reach_discovery import clean_url, make_lead, read_candidates, plan, VERSION

class AgentReachTest(unittest.TestCase):
    def test_direct_lead_has_no_price_claim(self):
        url="https://www.zillow.com/homedetails/123-Main-St/123456_zpid/?utm_campaign=test"
        item=make_lead({"url":url,"title":"123 Main Street","text":"Former church $99,000"}, "OR","property","query")
        self.assertEqual(item["disposition"],"review-candidate")
        self.assertNotIn("price",item)
        self.assertNotIn("?",item["url"])
        self.assertTrue(item["leadTags"])
    def test_auction_and_social_are_private(self):
        for url,lane in [("https://govdeals.com/asset/123/456","auction"),
                         ("https://www.reddit.com/r/oregon/comments/123","social")]:
            item=make_lead({"url":url,"title":"Former school for sale"},"OR",lane,"query")
            self.assertEqual(item["disposition"],"private-lead-only")
    def test_unrelated_and_unsafe_urls(self):
        self.assertIsNone(clean_url("https://user:pw@zillow.com/homedetails/123"))
        self.assertIsNone(clean_url("http://localhost:80/"))
        self.assertIsNone(make_lead({"url":"https://costco.com/fridge","title":"Mini fridge"},"OR","property","query"))
        self.assertIsNone(make_lead({"url":"https://example.com/church","title":"Church"},"OR","social","query"))
    def test_receipt_revalidation(self):
        base={"date":"2026-12-17","version":VERSION,"leads":[{"disposition":"review-candidate","region":"OR","url":"https://zillow.com/homedetails/123","leadTags":["church"],"price":1},{"disposition":"review-candidate","region":"OR","url":"https://example.com/homedetails/123","leadTags":["church"]}]}
        self.assertEqual(len(read_candidates(base,"2026-12-17")),1)
        self.assertNotIn("price",read_candidates(base,"2026-12-17")[0])
        self.assertEqual(read_candidates(base,"2026-12-18"),[])
        self.assertEqual(read_candidates(dict(base,leads=42),"2026-12-17"),[])
    def test_regions_retained(self):
        self.assertEqual({r for r,_,_ in plan()},{"OR","WA","CA","PR","MX","ES","FR","West","US"})
