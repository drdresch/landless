"""Measure actual attempts separately from configured sources and search hits."""
import hashlib
from datetime import datetime, timezone
from collections import Counter

from discover import read
from regions import is_excluded_query, plan


STATES = ("searched", "blocked", "notReached", "unverified")


def counts(items):
    tally = Counter(item["status"] for item in items)
    return {status: tally[status] for status in STATES}


def summarize(private, day, scope, configured, planner=None, job_scope=None):
    root = private / "jobs" / str(day) / (job_scope or scope)
    queries = {
        (area, query): root / area / (hashlib.sha256(query.encode()).hexdigest()[:20] + ".json")
        for area, query in (planner or plan)(day, scope) if not is_excluded_query(area, query)
    }
    # Include prior-day retries that aren't in this morning's query plan.
    query_state = {}
    for path in sorted(root.glob("*/*.json")):
        row = read(path)
        key = (row["area"], row["query"])
        if is_excluded_query(*key):
            continue
        query_state.setdefault(key, []).append(row)
        queries.setdefault(key, path)
    per_region = {}
    for (area, query), path in queries.items():
        states = query_state.get((area, query), [])
        pages = [page for row in states for page in row.get("pages", [])
                 if page.get("date", str(day)) == str(day)]
        attempts = [attempt for page in pages for attempt in page["attempts"]]
        if not attempts:
            state = "notReached"
        elif any(attempt.get("matches", 0) or attempt.get("confirmedEmpty") for attempt in attempts):
            state = "searched"
        elif all("error" in attempt for attempt in attempts):
            state = "blocked"
        else:
            # An empty or unparsable results page isn't proof of zero matches.
            state = "unverified"
        per_region.setdefault(area, {"queries": [], "sources": []})["queries"].append(
            {"query": query, "status": state, "pages": pages,
             "verifiedEmptyPages":sum(any(a.get("confirmedEmpty") for a in p["attempts"]) for p in pages),
             "pageLimitReached": any(row.get("pageLimitReached") for row in states),
             "unfinishedPagination": any(not row.get("done") for row in states)}
        )

    inventory = read(private / (str(day) + "-" + scope + "-inventory.json"), {})
    for domain, source in configured.items():
        row = inventory.get(domain, {})
        visits = row.get("visits", [])
        gaps = sum(bool(visit.get("error") or visit.get("redirect")) for visit in visits)
        if not visits:
            state = "notReached"
        elif row.get("results"):
            state = "searched"
        elif gaps:
            state = "blocked"
        else:
            # Opening a homepage or directory alone doesn't verify inventory.
            state = "unverified"
        per_region.setdefault(source["region"], {"queries": [], "sources": []})["sources"].append(
            {"domain": domain, "status": state, "visits": visits, "unresolvedVisits": gaps,
             "pendingPages": len(row.get("remaining", [])),
             "candidateLinks": len(row.get("results", []))}
        )

    combined = {kind: counts(item for region in per_region.values() for item in region[kind])
                for kind in ("queries", "sources")}
    for region in per_region.values():
        region["counts"] = {kind: counts(region[kind]) for kind in ("queries", "sources")}
    # Partial access is useful but must not be confused with full coverage.
    full = bool(queries and configured) and all(
        not (totals["blocked"] or totals["notReached"] or totals["unverified"])
        for totals in combined.values()
    ) and not any((item["unresolvedVisits"] or item["pendingPages"]) for region in per_region.values() for item in region["sources"]
    ) and not any((item["unfinishedPagination"] or item["pageLimitReached"]) for region in per_region.values() for item in region["queries"])
    return {"date": str(day), "generatedAt": datetime.now(timezone.utc).isoformat(),
            "scope": scope, "coverageComplete": full,
            "counts": combined, "regions": per_region,
            "queriesAtPageLimit": sum(q["pageLimitReached"] for r in per_region.values() for q in r["queries"])}
