import copy, datetime as dt, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import crosscheck
from verification_lookup import read_lookup
from catalog import apply

RED="https://www.redfin.com/OR/Trail/Highway-62-97541/home/131079548"
CB="https://www.coldwellbankerhomes.com/or/trail/0-or-62/pid_73810694/"
MLS="220228876"
ADDRESS=dict(streetAddress="0 Or-62",addressLocality="Trail",addressRegion="OR",postalCode="97541")
PHOTO="https://ssl.cdn-redfin.com/photo/199/bigphoto/876/220228876_0.jpg"
def fixture(url,source):
    description="A parcel with an old barn and a creek through the property."
    node={"@type":["Product","RealEstateListing"],"url":url,"name":"0 Or-62",
          "description":description,"mainEntity":{"address":ADDRESS.copy()},
          "offers":{"url":url,"price":110000,"priceCurrency":"USD","availability":"https://schema.org/InStock"},
          "image":PHOTO}
    if source=="redfin":
        text=f"0 Or-62, Trail, OR 97541 | MLS# {MLS} | Redfin\nOverview\nStreet View\n11 photos\nFor sale\n$110,000\nLand\n2.62\nacres (lot)\n0 Or-62, Trail, OR 97541\nAbout this home\n{description}\n•Source:MLSCO #{MLS}\nPayment calculator\nSale and tax history for 0 Or-62\nSale History\nMLSCO #{MLS}\nOct 16, 2026\nPrice Changed\n$110,000\nSep 18, 2026\nListed\n$125,000\nMLSCO #102991288\nMay 5, 2020\nListing Removed\n—\nPublic record\nAPN\n10217182\n"
    else:
        text=f"0 Or-62, Trail, OR 97541 - MLS {MLS} - Coldwell Banker\n0 Or-62 Trail, OR 97541\nView All Photos\n$110,000\nFor Sale\nActive\nResidential Lots\nProperty Description\n{description}\nFull Property Details\nLot Size (Acres): 2.62\nAPN: 10217182\nPrice & Sales History for 0 Or-62\n10/16/2026\nPrice Reduced\n$110,000\n-12%\nMLS\n9/18/2026\nListed\n$125,000\n—\nMLS\nDisclaimer: Historical sales information"
    return dict(url=url,final=url,canonical=url,status="opened; evidence review required",sha256="fixture",text=text,structured=[node])
def fixture_pair():
    a=fixture(RED,"redfin");a["alternateEvidence"]=[fixture(CB,"coldwell")];return a
def photo(_):return dict(status="decoded",pixels=[1280,960],photoType="photograph")

class CrosscheckTests(unittest.TestCase):
    def run_decision(self,a,existing=None,screen=photo):
        with patch.object(crosscheck,"today",return_value=dt.date(2026,12,17)):
            return crosscheck.decide(a,existing or [],[],screen)
    def test_real_format_pairs_publish_only_with_matching_fields(self):
        r=self.run_decision(fixture_pair())
        self.assertEqual(r["originalListed"],"2026-09-18")
        self.assertEqual(r["record"]["parcel"],"10217182")
        self.assertEqual(r["record"]["price"],110000)
        rows,_,out=apply([],[],[r],dt.date(2026,12,17))
        self.assertEqual(len(rows),1);self.assertEqual(out["added"],[r["id"]])
    def test_no_publication_on_single_source(self):
        a=fixture_pair();a["alternateEvidence"]=[]
        with self.assertRaisesRegex(ValueError,"two corroborating"):self.run_decision(a)
    def test_conflicting_price(self):
        a=fixture_pair();b=a["alternateEvidence"][0]
        b["structured"][0]["offers"]["price"]=120000;b["text"]=b["text"].replace("$110,000","$120,000")
        with self.assertRaisesRegex(ValueError,"disagree"):self.run_decision(a)
    def test_conflicting_address(self):
        a=fixture_pair();b=a["alternateEvidence"][0]
        b["structured"][0]["mainEntity"]["address"]["streetAddress"]="123 Different Rd"
        b["text"]=b["text"].replace("0 Or-62","123 Different Rd")
        with self.assertRaises(ValueError):self.run_decision(a)
    def test_pending_status(self):
        a=fixture_pair();a["alternateEvidence"][0]["text"]=a["alternateEvidence"][0]["text"].replace("\nActive\n","\nPending\n")
        with self.assertRaises(ValueError):self.run_decision(a)
    def test_missing_history_does_not_exclude_active_listing_or_invent_date(self):
        a=fixture_pair();a["alternateEvidence"][0]["text"]=a["alternateEvidence"][0]["text"].split("Price & Sales History")[0]
        a["alternateEvidence"][0]["structured"][0]["datePosted"]="2026-12-01"
        self.assertEqual(self.run_decision(a)["originalListed"],"2026-09-18")
        a["text"]=a["text"].split("Sale and tax history")[0]+"\nAPN\n10217182\n"
        a["structured"][0]["datePosted"]="2026-12-01"
        self.assertIsNone(self.run_decision(a)["originalListed"])
    def test_parcel_and_photo_required(self):
        a=fixture_pair();a["alternateEvidence"][0]["text"]=a["alternateEvidence"][0]["text"].replace("APN: 10217182","APN: 10217183")
        with self.assertRaisesRegex(ValueError,"parcel"):self.run_decision(a)
        with self.assertRaisesRegex(ValueError,"photographs"):self.run_decision(fixture_pair(),screen=lambda _:dict(status="decoded",pixels=[1280,960],photoType="map"))
    def test_blocked_existing_source_can_be_crosschecked(self):
        a={"url":"https://www.zillow.com/homedetails/example/123_zpid/","status":"unverified","alternateEvidence":[fixture(RED,"redfin"),fixture(CB,"coldwell")]}
        old=dict(id="saved",url=a["url"],state="OR",mls=MLS,price=125000)
        r=self.run_decision(a,[old]);self.assertEqual(r["currentPrice"],110000)
        old["mls"]="999999"
        with self.assertRaises(ValueError):self.run_decision(a,[old])
    def test_lookup_only_safe_urls_and_two_families(self):
        payload={"date":"2026-12-17","targets":[dict(url=RED,region="OR",kind="discovery",urls=[RED,CB,"https://evil.example/home/123","http://localhost/"])]}
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"lookup.json";f.write_text(json.dumps(payload))
            mapping,leads=read_lookup(f,"2026-12-17")
            self.assertEqual(mapping[RED],[CB]);self.assertEqual({r["url"] for r in leads},{RED,CB})
            self.assertEqual(read_lookup(f,"2026-12-18"),({},[]))
