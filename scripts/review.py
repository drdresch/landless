"""Conservative, source-bound review and publication without a paid model service.

Only exact-subject structured offers plus corroborating visible property facts
can change public data. Unsupported/ambiguous pages remain private dispositions.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import time
from urllib.parse import urlsplit

from catalog import apply, keys
from collect import url_key
from discover import ROOT, PRIVATE, read, save, today, cutoff, inspect
from evidence import gather, persist
from publish import publish, git
from photo_review import check_photo

ALLOWED_STATES={'OR','WA','NM','NV','CO','AZ','VT','NY','MN','MI','WI','MA','NH','CT','RI','NJ','MD','DE','HI'}
DWELLINGS={'House','SingleFamilyResidence','Apartment','Residence','Accommodation'}


def nodes(value):
    if isinstance(value,list):
        for item in value:yield from nodes(item)
    elif isinstance(value,dict):
        yield value
        for key in ('@graph','mainEntity','about'):
            if key in value:yield from nodes(value[key])


def types(node):
    v=node.get('@type',[])
    return set(v if isinstance(v,list) else [v])


def same_subject(url,expected):
    return isinstance(url,str) and url_key(url.split('#')[0])==url_key(expected)


def primary_offer(evidence):
    """Never select a related property's offer just because it is on the page."""
    if not evidence.get('status','').startswith('opened'):
        raise ValueError('source not accessible')
    if not same_subject(evidence.get('final'),evidence['url']):
        raise ValueError('source redirected away from the exact advertisement')
    candidates=[]
    for node in nodes(evidence.get('structured',[])):
        offer=node.get('offers')
        if not isinstance(offer,dict):continue
        subject=node.get('url') or node.get('@id')
        if not same_subject(subject,evidence['url']):continue
        if offer.get('url') and not same_subject(offer['url'],evidence['url']):continue
        if not (types(node)&({'RealEstateListing','Product'}|DWELLINGS)):continue
        try:price=float(offer['price'])
        except (ValueError,KeyError,TypeError):continue
        if not 0<price<100000000:continue
        candidates.append((node,offer,price))
    if len(candidates)!=1:raise ValueError('missing or ambiguous exact-subject offer')
    return candidates[0]


def primary_text(evidence):
    text=evidence.get('text','')
    return re.split(r'\n(?:Similar Properties|More properties like this|Suggestions de biens similaires|Property For Sale by Type|Les autres biens de ce conseiller)\b',text,flags=re.I)[0]


def status_and_price(evidence,node,offer,price):
    text=primary_text(evidence)
    availability=offer.get('availability','').rsplit('/',1)[-1]
    # A provider's availability flag alone is insufficient, and pending alone
    # is never treated as a withdrawal. Require the source's primary status.
    if re.search(r'^\s*(?:Pending|Contingent|Under Contract|Sale Pending)\s*$',text,re.I|re.M):
        raise ValueError('pending acceptance of offers is unverified')
    if availability=='SoldOut' and re.search(r'^\s*(?:Sold|Withdrawn|Off Market)\s*$',text,re.I|re.M):
        return 'sold' if re.search(r'^\s*Sold\s*$',text,re.I|re.M) else 'withdrawn'
    if availability!='InStock':raise ValueError('active status not established')
    if not re.search(r'^\s*(?:Active|For Sale|House for sale|Land for sale|Villa for sale|Apartment for sale)\s*$',text,re.I|re.M):
        raise ValueError('primary visible active-for-sale status missing')
    currency=offer.get('priceCurrency')
    if currency!='USD':raise ValueError('this adapter does not yet verify foreign conversion changes')
    amount=f'{price:,.0f}'
    if not re.search(r'\$\s*'+re.escape(amount)+r'(?![\d,])',text):
        raise ValueError('structured asking price not corroborated in primary page text')
    return 'active'


def identity(evidence,node,row):
    address=node.get('address') or node.get('mainEntity',{}).get('address') or node.get('about',{}).get('address') or node.get('contentLocation',{}).get('address')
    address=address if isinstance(address,dict) else {}
    street=re.sub(r'[^a-z0-9]','',address.get('streetAddress','').lower())
    expected=re.sub(r'[^a-z0-9]','',(row.get('address') or row.get('location','').split(',')[0]).lower())
    mls=str(row.get('mls','')).strip()
    if street and street==expected:return
    if mls and re.search(r'\b'+re.escape(mls)+r'\b',primary_text(evidence),re.I):return
    raise ValueError('address or MLS identity needs review')


def original_date(node,text):
    # datePosted/datePublished, crawl dates, and updated dates are deliberately
    # NOT accepted as original dates: some providers set datePosted to today.
    property_node=node.get('mainEntity') if isinstance(node.get('mainEntity'),dict) else node
    values=[]
    for obj in (node,property_node):
        for key in ('originalListDate','originalListingDate'):
            if obj.get(key):values.append(str(obj[key])[:10])
        for prop in obj.get('additionalProperty',[]):
            if isinstance(prop,dict) and prop.get('name') in ('Original List Date','Original Listing Date'):
                values.append(str(prop.get('value',''))[:10])
    values+=re.findall(r'Original List(?:ing)? Date\s*:?\s*\n?\s*(\d{4}-\d{2}-\d{2})',text,re.I)
    if len(set(values))!=1:raise ValueError('verified original listing date missing or conflicting')
    value=dt.date.fromisoformat(values[0])
    if not cutoff(today())<=value<=today():raise ValueError('original listing date outside four-calendar-month window')
    return str(value)


def new_record(evidence,node,offer,price,known,photo_check=check_photo):
    """Admit only complete source-native facts; unknowns do not become defaults."""
    entity=node.get('mainEntity') or node.get('about') or node
    if not isinstance(entity,dict):raise ValueError('property entity missing')
    address=entity.get('address') or node.get('address') or {}
    if not isinstance(address,dict):raise ValueError('address missing')
    state=address.get('addressRegion')
    if state not in ALLOWED_STATES:raise ValueError('geographic suitability needs individual review')
    if not all(address.get(k) for k in ('streetAddress','addressLocality')):raise ValueError('specific address missing')
    original=original_date(node,primary_text(evidence))
    properties={p.get('name'):p for p in entity.get('additionalProperty',[]) if isinstance(p,dict)}
    ownership=properties.get('Ownership',{}).get('value')
    if ownership not in ('Fee Simple','Freehold','Full Ownership'):raise ValueError('advertised land ownership not explicit')
    lot=entity.get('lotSize') or properties.get('lotSize') or properties.get('Lot Size')
    if not isinstance(lot,dict):raise ValueError('supported land area missing')
    unit=lot.get('unitCode') or lot.get('unitText')
    factor={'ACR':1,'acres':1,'MTK':1/4046.8564224,'m2':1/4046.8564224,'HAR':2.4710538147}.get(unit)
    if not factor:raise ValueError('land area units unsupported')
    acres=float(lot['value'])*factor
    if acres<=0:raise ValueError('land area invalid')
    description=entity.get('description') or node.get('description','')
    if re.search(r'leasehold|lease only|business only|opening bid|auction|viager|ejido|communal|Rancho Sequoia|Murder Mountain',description,re.I):
        raise ValueError('ownership, auction or safety exception needs individual review')
    if not re.search(r'(?:former|converted|historic|old)\s+(?:school(?:house)?|church|chapel|grange(?: hall)?|fire station|post office|barn|camp|motel|mill|resort|nursery)|ghost town|riverfront|creek frontage|waterfront|private island',description,re.I):
        raise ValueError('distinctive suitability not established')
    identifier=entity.get('identifier') or node.get('identifier')
    if isinstance(identifier,dict):identifier=identifier.get('value')
    if not identifier:raise ValueError('stable listing identifier missing')
    images=entity.get('image') or node.get('image')
    images=images if isinstance(images,list) else [images]
    photo=next((i for i in images if isinstance(i,str) and str(identifier) in i and re.search(r'listingphotos\.sierrastatic\.com/|media\.unitedcountry\.com/uc-media/listings/pictures/',i)),None)
    if not photo:raise ValueError('supported property-specific photographic gallery missing')
    try:checked=photo_check(dict(kind='photo',url=photo))
    except Exception as exc:raise ValueError('property photo screening unavailable: '+str(exc)) from exc
    if checked.get('status')!='decoded' or min(checked.get('pixels',[0]))<200 or checked.get('photoType')!='photograph':
        raise ValueError('property photo failed retrieval and decode')
    location=', '.join([address['streetAddress'],address['addressLocality'],state])
    slug=state.lower()+'-'+re.sub(r'[^a-z0-9]+','-',str(identifier).lower()).strip('-')
    record=dict(id=slug,name=node.get('name') or location,location=location,address=address['streetAddress'],
                mls=str(identifier),state=state,price=price,acres=round(acres,4),
                water='Water access, water temperature and swimming suitability are unverified.',
                waterfront=False,waterType='unknown',buildings='Existing dwelling advertised.' if types(entity)&DWELLINGS else 'Condition and permitted use require verification.',
                utilities='Utilities are unverified.',why='Source advertises a distinctive property; details require independent buyer verification.',
                risks='Ownership is advertised, not independently title-verified. Verify access, condition, permits, flood/fire exposure and local suitability. Original listing date is explicitly identified by the source.',
                categories=['getaway'],features=['buildings'] if types(entity)&DWELLINGS else [],url=evidence['url'],score=7.5,image=photo,
                source=urlsplit(evidence['url']).hostname)
    if set().union(*(keys(r) for r in known)) & keys(record):raise ValueError('catalog/archive duplicate')
    return record,original


def decide(evidence,catalog,archive,photo_check=check_photo):
    node,offer,price=primary_offer(evidence)
    existing=next((r for r in catalog if url_key(r['url'])==url_key(evidence['url'])),None)
    status=status_and_price(evidence,node,offer,price)
    observation=dict(source=evidence['url'],status=status,
                     evidence='Exact-subject structured offer corroborated by primary visible page status and price; evidence SHA256 '+evidence['sha256'],
                     identityChecked=True,reviewEngine='source-native-v1',evidenceSHA256=evidence['sha256'])
    if existing:
        identity(evidence,node,existing)
        observation['id']=existing['id']
        if status=='active' and price!=existing['price']:
            if price>250000:raise ValueError('above-budget change requires private watchlist disposition')
            observation.update(previousPrice=existing['price'],currentPrice=price)
        elif status=='active':return None
        return observation
    if status!='active':raise ValueError('new candidate is not active')
    if not 0<price<=250000:raise ValueError('asking price exceeds budget')
    record,original=new_record(evidence,node,offer,price,[*catalog,*archive],photo_check)
    observation.update(id=record['id'],record=record,originalListed=original,photoChecked=True)
    return observation


def run(do_publish=False,existing_only=False):
    batch=f"{os.environ.get('GITHUB_RUN_ID','manual')}-{os.environ.get('GITHUB_RUN_ATTEMPT','1')}"
    folder=PRIVATE/'evidence'/str(today())/batch
    if not (folder/'index.json').exists():gather()
    # Decisions always compare against the latest shared catalog, never the
    # workflow trigger's older checkout. The publisher replays again on main.
    git(ROOT,'fetch','origin','main')
    catalog=json.loads(git(ROOT,'show','origin/main:listings.json'))
    archive=json.loads(git(ROOT,'show','origin/main:archived-listings.json'))
    observations=[]
    dispositions=[]
    for item in read(folder/'index.json')['properties']:
        evidence=read(ROOT/item['path'])
        if existing_only and evidence['kind']!='existing':continue
        try:
            stamp=dt.datetime.fromisoformat(evidence['checkedAt'])
            if (dt.datetime.now(dt.timezone.utc)-stamp).total_seconds()>3600:
                raise ValueError('source evidence is stale; refetch required')
            try:
                observation=decide(evidence,catalog,archive)
            except (ValueError,KeyError,TypeError) as original:
                if not evidence.get("alternateEvidence"):raise
                fresh=[]
                for alternate in evidence["alternateEvidence"]:
                    try:
                        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(alternate["checkedAt"])).total_seconds()
                        if 0<=age<=3600:fresh.append(alternate)
                    except (ValueError,KeyError,TypeError):continue
                evidence=dict(evidence,alternateEvidence=fresh)
                from crosscheck import decide as alternate_decide
                try:observation=alternate_decide(evidence,catalog,archive,check_photo)
                except (ValueError,KeyError,TypeError) as second:
                    raise ValueError(str(original)+"; alternate review: "+str(second)) from second
            if observation:
                # Exercise the same budget, date, identity and archival gates
                # before adding this observation to a publishable batch.
                catalog,archive,_=apply(catalog,archive,[observation],today())
                observations.append(observation)
            dispositions.append(dict(url=evidence['url'],result='validated change' if observation else 'active; no material change',engine=observation.get('reviewEngine') if observation else None,alternatePages=len(evidence.get('alternateEvidence',[]))))
        except (ValueError,KeyError,TypeError) as exc:
            dispositions.append(dict(url=evidence['url'],result='unverified',reason=str(exc),alternatePages=len(evidence.get('alternateEvidence',[]))))
    path=PRIVATE/f'{today()}-all-reviewed-{batch}.json'
    save(path,observations)
    receipt=PRIVATE/f'{today()}-all-review-{batch}.json'
    result=dict(date=str(today()),engine='source-native-and-cross-source-v1',observations=len(observations),dispositions=dispositions,
                sourceCoverageComplete=False,publication=None)
    # Expiration is applied by the established publisher even if no new source
    # observation qualifies. Unknown-age records are retained.
    publication_error=None
    if do_publish:
        try:result['publication']=publish(path)
        except Exception as exc:
            publication_error=str(exc)
            result['publication']=dict(error=publication_error,verifiedLive=False)
    save(receipt,result)
    persist([path,receipt])
    print(json.dumps(dict(receipt=str(receipt.relative_to(ROOT)),observations=len(observations),publication=result['publication'],
                         reviewed=len(dispositions),unverified=sum(r['result']=='unverified' for r in dispositions))))
    if publication_error:raise RuntimeError('Publication or production verification failed: '+publication_error)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish',action='store_true')
    parser.add_argument('--existing-only',action='store_true')
    args=parser.parse_args()
    run(args.publish,args.existing_only)

