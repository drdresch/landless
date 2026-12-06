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
    text+=['## Source coverage','```json',json.dumps(coverage.get('counts',{'error':'coverage receipt missing'}),indent=2),'```',
           'Unverified dates, identity, ownership, currency, status, or photographs keep a candidate private. Raw leads are not validated properties.']
    result='\n\n'.join(text)+'\n'
    summary=os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as out:out.write(result)
    print(result)


if __name__=='__main__':report()
