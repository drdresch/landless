"""Daily source, listing and photo checks. Run again to resume a dated checkpoint."""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "research" / "pipeline"
REGIONS = {"OR": "Oregon", "WA": "Washington", "CA": "Northern California",
           "West": "New Mexico Nevada Colorado Arizona", "US": "Maine and other welcoming areas",
           "PR": "Puerto Rico", "MX": "México", "ES": "España", "FR": "France"}


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(f.name, path)


def today():
    return dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()


def cutoff(day):
    import calendar
    year, month = divmod(day.year * 12 + day.month - 5, 12)
    return day.replace(year=year, month=month + 1,
                       day=min(day.day, calendar.monthrange(year, month + 1)[1]))


def fetch(url, image=False):
    if urllib.parse.urlsplit(url).scheme not in {"https", "http"}:
        raise ValueError("missing or unsupported URL")
    headers = {"User-Agent": "LandlessResearch/2.0"}
    if image:
        headers["Referer"] = "https://landless.netlify.app/"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=12) as r:
        return r.geturl(), r.headers.get_content_type(), r.read(4000000)


def inspect(task, cache=None):
    url = task["url"]
    final, mime, body = fetch(url, task["kind"] == "photo")
    result = {"final": final, "mime": mime}
    if task["kind"] == "photo":
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(body)) as im:
            im.load()
            result["pixels"] = list(im.size)
        result["status"] = "decoded" if min(result["pixels"]) > 10 else "small image"
        return result
    if mime not in {"text/html", "application/xhtml+xml", "application/pdf"}:
        raise ValueError("unexpected response " + mime)
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / hashlib.sha256(url.encode()).hexdigest()).write_bytes(body)
    from html.parser import HTMLParser
    class Text(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts = []
            self.skip = False
        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip = True
        def handle_endtag(self, tag):
            if tag in ("script", "style"):
                self.skip = False
        def handle_data(self, data):
            if not self.skip:
                self.parts.append(data)
    if mime == "application/pdf":
        return dict(result, status="PDF needs review")
    parser = Text()
    parser.feed(body.decode(errors="replace"))
    plain = " ".join(" ".join(parser.parts).split())
    if len(plain) < 180 or re.search(r"verify you are human|checking your browser|access denied|captcha challenge", plain[:1000], re.I):
        raise ValueError("blocked or insufficient page content")
    result["status"] = "page opened; requires evidence review"
    pattern = r"(?:Originally listed|Listing date|Original list date|New listing|Listed for sale|Price reduced|Off market|Sale pending|Sold on|Property status)"
    result["evidenceHints"] = list(dict.fromkeys(m.group() for m in re.finditer(r".{0,40}"+pattern+r".{0,65}", plain, re.I)))[:12]
    return result


def run(args):
    day = today().isoformat()
    path = PRIVATE / (day + "-" + args.scope + "-checks.json")
    state = read(path, {"date": day, "elapsedSeconds": 0, "checks": {}})
    checks = state["checks"]
    tasks = []
    for row in read(ROOT / "listings.json"):
        for kind, key in [("listing", "url"), ("photo", "image")]:
            tasks.append({"kind": kind, "id": row["id"], "url": row[key]})
    if args.leads:
        leads = read(args.leads)
    else:
        from regions import discover
        leads = discover(args.scope)
    earlier = sorted(PRIVATE.glob("*-"+args.scope+"-checks.json"))
    for prior in [p for p in earlier if p.name < path.name][-1:]:
        for check in read(prior,{}).get("checks",{}).values():
            if check["kind"]=="discovery" and check["status"]=="unverified":
                leads.append({"url":check["url"],"region":check.get("region")})
    for watch in read(PRIVATE/"watchlist.json",[]):
        tasks.append({"kind":"watch","id":watch["id"],"url":watch["url"]})
    for row in leads:
        tasks.append({"kind": "discovery", "url": row["url"], "region": row.get("region")})
    def key(t):
        return t["kind"] + ":" + t["url"]
    queue = {key(t): t for t in tasks}
    def work(t):
        for attempt in range(2):
            try:
                return dict(inspect(t, args.cache), attempts=attempt+1)
            except (ValueError, OSError, SyntaxError) as exc:
                error = str(exc)
                if isinstance(exc, urllib.error.HTTPError) and exc.code in (401,403,404,410):
                    break
                if attempt == 0:
                    time.sleep(1)
        return {"status": "unverified", "error": error, "attempts": attempt+1}
    start = time.monotonic()
    previous = state["elapsedSeconds"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(work,t): (k,t) for k,t in queue.items()
                if k not in checks or checks[k]["status"] == "unverified"}
        for future in concurrent.futures.as_completed(jobs):
            k,t = jobs[future]
            checks[k] = dict(t, **future.result())
            state["elapsedSeconds"] = previous + round(time.monotonic()-start,2)
            save(path,state)
    register=PRIVATE/"sources.json"
    sources={r["domain"]:r for r in read(register,[])}
    for check in checks.values():
        if check["kind"]=="discovery" and check["status"].startswith("page opened") and check.get("evidenceHints"):
            host=urllib.parse.urlsplit(check["final"]).hostname
            if host:
                domain=host.lower().removeprefix("www.")
                sources.setdefault(domain,{"domain":domain,"region":check.get("region") or "US","firstSeen":day})
    save(register,list(sources.values()))
    print(path, len(checks), "checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("all","resorts"), default="all")
    parser.add_argument("--leads", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    run(parser.parse_args())
