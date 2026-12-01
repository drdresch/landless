"""Free regional inventory and historical-use discovery. Results are research leads."""
import concurrent.futures
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET

from discover import PRIVATE, ROOT, fetch, read, save, today

TERMS = {
    "US": ["former scout church summer camp fishing resort campground motel motor court RV park for sale",
           "closed hot springs bathhouse hatchery mill greenhouse nursery drive-in zoo miniature golf former attraction for sale",
           "historic ghost town settlement village island school ski lodge fishing club auction surplus real estate",
           "older active 20 100 acres river runs through property island swimming hole river frontage for sale",
           "reduced price burned homesite well septic cultivation compound waterfront homestead"],
    "FR": ["ancien moulin école gare hameau troglodyte maison éclusière à vendre",
           "ancien camping fermé avec logement vente notariale baisse de prix"],
    "ES": ["aldea molino casa rural balneario antiguo con vivienda en venta",
           "rebajado casa costa playa río aldea subasta con vivienda"],
    "MX": ["cabañas hostería antiguo balneario casa playa se vende USD escritura",
           "precio reducido rancho con río vivienda costa USD"],
    "PR": ["antiguo parador campamento finca turística con casa venta",
           "casa cerca playa terreno con vivienda precio reducido venta"]
}
AREAS = {"OR": ["Oregon coast", "Wallowa Rogue Umpqua Oregon"], "WA": ["Olympic Peninsula Washington", "Columbia gorge eastern Washington"],
         "CA": ["Humboldt Trinity Mendocino northern California", "Shasta Siskiyou northern California"],
         "West": ["Colorado New Mexico Arizona Nevada"], "US": ["Maine New York Vermont Great Lakes", "warm inland southern USA"],
         "FR": ["Bretagne Normandie Limousin France","Centre Val de Loire Occitanie France"],
         "ES": ["Galicia Asturias España","Andalucía costa España"], "MX": ["Yucatán Campeche México","costa Jalisco Nayarit México"],
         "PR": ["Puerto Rico oeste sur","Puerto Rico norte este"]}
GROUPS = {"Spain":"ES","France":"FR","Mexico":"MX","PR":"PR"}


def plan(day, scope):
    areas = list(AREAS) if scope == "all" else ["OR","WA","CA"]
    # Separate categories and locations: search engines interpret long keyword chains as conjunctions.
    categories = ["former campground for sale", "former fishing resort for sale", "former motel for sale", "RV park for sale", "former summer camp for sale", "riverfront cabin for sale", "creekfront acreage cabin for sale", "former school for sale", "historic mill for sale", "former hot springs resort for sale", "surplus real estate auction", "former roadside attraction for sale", "waterfront homestead price reduced"]
    for area in areas:
        terms = TERMS.get(area, categories)
        for where in AREAS[area]:
            for term in terms:
                yield area, where + " " + term
        yield area, AREAS[area][0] + " former closed resort historical closure property sale"
    sources = read(ROOT / "research/source-coverage/2026-11-30-manual.json")["sources"]
    extra = read(PRIVATE/"sources.json",[])
    sources = [*sources,*extra]
    seen = set()
    for i,row in enumerate(sources):
        domain = row["domain"]
        if domain in seen:
            continue
        seen.add(domain)
        region = GROUPS.get(row["region"],row["region"] if row["region"] in AREAS else None)
        if region is None:
            region = {"casalerta.com":"PR","remax-realrealtypr.com":"PR","grupocountryhomes.com":"ES"}.get(domain)
        area = region or ["OR","WA","CA"][(day.toordinal()+i)%3]
        if area in areas:
            terms = TERMS.get(area, categories)
            for where in AREAS[area]:
                yield area, f'site:{domain} {where} {terms[i%len(terms)]}'


def search(job):
    area, q = job
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"format":"rss","q":q})
    for i in range(2):
        try:
            _,_,body = fetch(url)
            feed = ET.fromstring(body)
            if feed.tag != "rss":
                raise ValueError("non-RSS search response")
            rows = [{"region":area,"url":el.findtext("link"),"title":el.findtext("title")}
                    for el in feed.findall(".//item") if el.findtext("link","").startswith("https://")]
            domain = q.split()[0][5:] if q.startswith("site:") else None
            def relevant(row):
                host = urllib.parse.urlsplit(row["url"]).hostname or ""
                if domain and host != domain and not host.endswith("." + domain):
                    return False
                return bool(re.search(r"real estate|propert|for sale|land for|campground|camp |resort|RV park|motel|auction|surplus|acre|waterfront|riverfront|molino|venta|cabaña|inmobili|maison|moulin|à vendre|immobili|hameau|finca|casa ",row["title"]+" "+row["url"],re.I))
            rows = [row for row in rows if relevant(row)]
            return {"area":area,"results":rows,"attempts":i+1,"coverage":"leads" if rows else "needs alternate search"}
        except (OSError,ValueError,ET.ParseError) as error:
            msg = str(error)
            if i == 0:
                time.sleep(1)
    return {"area":area,"results":[],"error":msg,"attempts":2}


def discover(scope):
    day = today()
    path = PRIVATE / f"{day}-{scope}-queries.json"
    state = read(path, {})
    jobs = [j for j in plan(day,scope) if j[1] not in state or state[j[1]].get("error") or not state[j[1]].get("results")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(search,j):j for j in jobs}
        for future in concurrent.futures.as_completed(futures):
            area,q = futures[future]
            state[q] = future.result()
            save(path,state)
    leads = [r for s in state.values() for r in s["results"]]
    return leads
