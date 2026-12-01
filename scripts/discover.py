import json, datetime, urllib.request, urllib.parse, urllib.robotparser, xml.etree.ElementTree as ET, concurrent.futures, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCES=['martinoutdoorproperties.com','landwatch.com','landandfarm.com','land.com','landflip.com','unitedcountry.com','rvparkstore.com','mobilehomeparkstore.com','campgroundconnection.com','parkbrokerage.com','parkmarketplace.com','hotspringsforsale.com','circaoldhouses.com','oldhousedreams.com','historicproperties.com','govdeals.com','publicsurplus.com','bid4assets.com','auction.com','crexi.com','loopnet.com','bizbuysell.com','bizquest.com','landsearch.com','realtor.com','redfin.com','zillow.com']
AGENT='LandlessResearch/1.0'
def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':AGENT}),timeout=12) as r:
        return r.read(2000000)
def scan(domain):
    result={'domain':domain,'urls':[],'errors':[]}
    try:
        base='https://'+domain
        robots=fetch(base+'/robots.txt').decode(errors='replace')
        rp=urllib.robotparser.RobotFileParser();rp.parse(robots.splitlines())
        maps=[l.split(':',1)[1].strip() for l in robots.splitlines() if l.lower().startswith('sitemap:')]
        for url in maps[:2]:
            if not rp.can_fetch(AGENT,url): continue
            try:
                root=ET.fromstring(fetch(url))
                for loc in root.findall('.//{*}loc'):
                    u=loc.text or ''
                    if any(k in u.lower() for k in ['campground','resort','cabin','riverfront','waterfront','retreat','school','church','motel','rv-park','hot-spring']):
                        result['urls'].append(u)
            except Exception as e: result['errors'].append(str(e))
        result['status']='leads' if result['urls'] else 'no_leads_or_unsupported_sitemap'
    except Exception as e:
        result['status']='blocked_or_failed';result['errors'].append(str(e))
    return result
def main():
    start=time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(scan,SOURCES))
    out={'date':datetime.date.today().isoformat(),'seconds':round(time.monotonic()-start,2),'status':'incomplete_unverified_leads','sources':results,'lead_count':sum(len(r['urls']) for r in results)}
    p=ROOT/'research'/'pipeline';p.mkdir(parents=True,exist_ok=True)
    (p/(out['date']+'.json')).write_text(json.dumps(out,indent=2))
    print(json.dumps(out))
if __name__=='__main__': main()
