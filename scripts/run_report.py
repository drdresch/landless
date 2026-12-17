"""Write an honest daily Actions summary from actual saved receipts."""
import json
import os
from discover import PRIVATE,read,today


def report():
    batch=f"{os.environ.get('GITHUB_RUN_ID','manual')}-{os.environ.get('GITHUB_RUN_ATTEMPT','1')}"
    review=read(PRIVATE/f'{today()}-all-review-{batch}.json',{})
    profile=os.environ.get("LANDLESS_SEARCH_PROFILE","daily")
    coverage=read(PRIVATE/f'{today()}-all-{profile}-coverage.json',{})
    audit=read(PRIVATE/f'{today()}-all-hosted-audit.json',{})
    decisions=review.get('dispositions',[])
    publication=review.get('publication') or {}
    live=audit.get('live') or publication.get('live') or {}
    checks=audit.get('checks',[])
    unresolved=sum(r['result']=='unverified' for r in decisions)
    complete=coverage.get('coverageComplete') is True and bool(review) and not unresolved and bool(live)
    text=[f'# Landless {profile} report — {today()}',
          'COMPLETE SEARCH' if complete else '**INCOMPLETE SEARCH**',
          f"Source pages assessed: {len(decisions)}; unverified: {unresolved}.",
          f"Validated observations: {review.get('observations','not reached')}.",
          f"New properties published: {len(publication.get('added',[]))}; price changes: {len(publication.get('prices',[]))}; removed/expired: {len(publication.get('unavailable',[]))+len(publication.get('expired',[]))}."]
    if publication.get('error'):text.append('**Publication failed:** '+publication['error'])
    if live:
        text.append(f"Production verified: {live['properties']} total, {live['today']} Today, {live['week']} This Week. Release: `{live['commit']}`.")
    else:text.append('**Production verification was not completed.**')
    photos=[r for r in checks if r.get('kind')=='photo']
    text+=['## Photo health',f"Photos decoded: {sum(r.get('status')=='decoded' for r in photos)} of {len(photos)} tested. Decoding alone does not prove identity or browser embedding."]
    for row in photos:
        if row.get('status')!='decoded':text.append(f"- `{row['id']}`: {row.get('error',row.get('status','unverified'))}")
    reach=coverage.get('agentReach') or {}
    if reach:
        text+=['## Agent Reach supplement',
               f"Status: {reach.get('status','unknown')}; attempted {reach.get('attempts',0)} searches; "
               f"{reach.get('candidateLeads',0)} unverified review candidates; {reach.get('privateLeads',0)} retained leads.",
               'Search hits do not establish sale status, value, ownership, or publication eligibility.']
    text+=['## Alternate-source verification',
           f"Subjects with alternate pages: {sum(bool(r.get('alternatePages')) for r in decisions)}; "
           f"alternate pages checked: {sum(r.get('alternatePages',0) for r in decisions)}; "
           f"validated cross-source changes: {sum(r.get('engine')=='cross-source-v1' for r in decisions)}.",
           'Independent listings may syndicate the same MLS feed; corroboration is not title verification.']
    text+=['## Source coverage','```json',json.dumps(coverage.get('counts',{'error':'coverage receipt missing'}),indent=2),'```',
           'Unverified dates, identity, ownership, currency, status, or photographs keep a candidate private. Raw leads are not validated properties.']
    result='\n\n'.join(text)+'\n'
    summary=os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as out:out.write(result)
    print(result)


if __name__=='__main__':report()

