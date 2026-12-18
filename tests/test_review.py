"""Guard against cross-property, date, status and image evidence mistakes."""
import copy
import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import review
from catalog import apply


URL='https://broker.example/property/6128085/'


def evidence(price=70000):
    return dict(url=URL,final=URL,status='opened; evidence review required',sha256='abc',
                text='4103 Munger Shaw Rd\nMLS 6128085\nActive\n$70,000\nOld schoolhouse.',
                structured=[dict(**{'@type':['Product','SingleFamilyResidence'],'@id':URL+'#property'},
                                 name='Old schoolhouse',address=dict(streetAddress='4103 Munger Shaw Rd',addressLocality='Cloquet',addressRegion='MN'),
                                 offers=dict(price=price,priceCurrency='USD',url=URL,availability='https://schema.org/InStock'))])


def row():
    return dict(id='school',url=URL,name='Old schoolhouse',location='4103 Munger Shaw Rd, Cloquet, Minnesota',
                state='MN',mls='6128085',price=72500,acres=.5,categories=['getaway'],features=['buildings'],
                added='2026-11-01',image='https://images.example/school.jpg',privateLegacyField='keep')


class ReviewSafety(unittest.TestCase):
    def test_exact_property_price_change_preserves_id_added_and_other_fields(self):
        old=row()
        obs=review.decide(evidence(),[old],[])
        rows,_,result=apply([old],[],[obs],dt.date(2026,12,6))
        self.assertEqual(result['prices'],['school'])
        self.assertEqual(rows[0]['price'],70000)
        for key in ('id','added','image','privateLegacyField'):
            self.assertEqual(rows[0][key],old[key])

    def test_related_property_offer_cannot_change_subject(self):
        item=evidence()
        item['structured'][0]['@id']='https://broker.example/property/other/'
        with self.assertRaisesRegex(ValueError,'exact-subject'):
            review.decide(item,[row()],[])

    def test_conflicting_same_subject_offers_are_not_guessed(self):
        item=evidence()
        item['structured'].append(copy.deepcopy(item['structured'][0]))
        item['structured'][1]['offers']['price']=90000
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            review.decide(item,[row()],[])

    def test_pending_is_not_removed_despite_instock_schema(self):
        item=evidence()
        item['text']='MLS 6128085\nPending\n$70,000'
        with self.assertRaisesRegex(ValueError,'acceptance'):
            review.decide(item,[row()],[])

    def test_dead_link_cannot_establish_withdrawal(self):
        with self.assertRaisesRegex(ValueError,'accessible'):
            review.decide(dict(url=URL,status='unverified',error='404'),[row()],[])

    def test_visible_and_structured_price_must_agree(self):
        with self.assertRaisesRegex(ValueError,'corroborated'):
            review.decide(evidence(60000),[row()],[])

    def test_source_identity_must_match_existing_record(self):
        old=row()
        old.update(mls='other',location='Different Street, Cloquet, MN')
        with self.assertRaisesRegex(ValueError,'identity'):
            review.decide(evidence(),[old],[])

    def test_posted_and_modified_dates_are_not_original_dates(self):
        self.assertIsNone(review.original_date(dict(datePosted='2026-12-06',datePublished='2026-12-06',dateModified='2026-12-06'),'Added today'))

    def test_future_dates_rejected_but_old_active_listings_qualify(self):
        with patch.object(review,'today',return_value=dt.date(2026,12,6)):
            with self.assertRaises(ValueError):
                review.original_date(dict(originalListDate='2026-12-07'),'')
            self.assertEqual(review.original_date(dict(originalListDate='2026-08-05'),''),'2026-08-05')

    def test_new_listing_requires_ownership_and_photo_not_age(self):
        item=evidence()
        node=item['structured'][0]
        node.update(originalListDate='2026-11-01',identifier='6128085',description='An old schoolhouse converted into a home.',
                    image='https://cdn.listingphotos.sierrastatic.com/large/6128085_01.jpg',
                    lotSize=dict(value=.5,unitCode='ACR'),additionalProperty=[dict(name='Ownership',value='Fee Simple')])
        with patch.object(review,'today',return_value=dt.date(2026,12,6)):
            result=review.decide(item,[],[],photo_check=lambda _:dict(status='decoded',pixels=[1200,800],photoType='photograph'))
            self.assertTrue(result['photoChecked'])
            self.assertEqual(result['record']['price'],70000)
            with self.assertRaisesRegex(ValueError,'photo failed'):
                review.decide(item,[],[],photo_check=lambda _:dict(status='unverified',error='403'))
            with self.assertRaisesRegex(ValueError,'photo failed'):
                review.decide(item,[],[],photo_check=lambda _:dict(status='decoded',pixels=[1200,800],photoType='unverified'))
            del node['originalListDate']
            unknown=review.decide(item,[],[],photo_check=lambda _:dict(status='decoded',pixels=[1200,800],photoType='photograph'))
            self.assertIsNone(unknown['originalListed'])
            rows,_,_=apply([],[],[unknown],dt.date(2026,12,6))
            self.assertEqual(len(rows),1)
            self.assertNotIn('originalListed',rows[0])

    def test_verified_age_only_restore_keeps_identity_and_added_date(self):
        old=dict(row(),archived='2026-12-01',removalReason='Original listing exceeds four calendar months.',originalListed='2025-01-01')
        obs=dict(id='school',record=row(),source=URL,evidence='Verified active listing',identityChecked=True,photoChecked=True,status='active',restoreArchived=True,originalListed='2025-01-01')
        rows,history,result=apply([],[old],[obs],dt.date(2026,12,18))
        self.assertEqual(history,[])
        self.assertEqual(result['restored'],['school'])
        self.assertEqual(rows[0]['added'],old['added'])
        self.assertEqual(rows[0]['restored'],'2026-12-18')

    def test_same_property_in_archive_cannot_be_reintroduced(self):
        item=evidence()
        node=item['structured'][0]
        node.update(originalListDate='2026-11-01',identifier='6128085',description='An old schoolhouse converted into a home.',
                    image='https://cdn.listingphotos.sierrastatic.com/large/6128085_01.jpg',
                    lotSize=dict(value=.5,unitCode='ACR'),additionalProperty=[dict(name='Ownership',value='Fee Simple')])
        with patch.object(review,'today',return_value=dt.date(2026,12,6)),self.assertRaisesRegex(ValueError,'duplicate'):
            review.decide(item,[],[row()],photo_check=lambda _:dict(status='decoded',pixels=[1200,800],photoType='photograph'))


if __name__=='__main__':unittest.main()
