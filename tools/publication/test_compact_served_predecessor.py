from copy import deepcopy
from hashlib import sha256
import unittest

from compact_served_predecessor import SCHEMA, checked_recovery_scope, merge_pending_records


class FailedTipRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.old='a'*40;self.tip='b'*40; self.snapshot=b'{"source_commit":"'+b'c'*40+b'"}'
        self.scope={'schema':SCHEMA,'site_base':self.tip,'served_site':self.old,'served_source':'c'*40,
                    'failed_pages_run':7,'served_snapshot_sha256':sha256(self.snapshot).hexdigest(),
                    'never_served_record_paths':['data/records/never-served.json']}
        self.run={'id':7,'head_sha':self.tip,'head_branch':'main','status':'completed','conclusion':'failure',
                  'path':'.github/workflows/pages.yml'}

    def recover(self):
        return checked_recovery_scope(self.scope,self.tip,self.old,self.snapshot,self.run,
                                      ['data/records/never-served.json','not-a-record.txt'])

    def test_keeps_failed_tip_records_in_normal_new_paper_and_pin_checks(self):
        ids=self.recover();self.assertEqual(ids,{'never-served'})
        current={'next-paper':['another']}
        final={'on-site':['old'],'recover-paper':['never-served'],**current}
        pins={'files':[{'kind':'canonical_record','path':'data/records/'+x+'.json'} for x in ('never-served','another')],
              'canonical_records':2}
        self.assertEqual(merge_pending_records(ids,current,final,pins),{'next-paper':['another'],'recover-paper':['never-served']})
        self.assertEqual(current,{'next-paper':['another']})
        incomplete=deepcopy(pins);incomplete['files'].pop(0);incomplete['canonical_records']=1
        with self.assertRaisesRegex(ValueError,'ordinary intake'):merge_pending_records(ids,current,final,incomplete)

    def test_current_successful_or_unrelated_workflow_cannot_be_claimed_as_failed(self):
        self.run['conclusion']='success'
        with self.assertRaisesRegex(ValueError,'exact failed workflow'):self.recover()
        self.run['conclusion']='failure';self.run['path']='.github/workflows/unrelated.yml'
        with self.assertRaisesRegex(ValueError,'exact failed workflow'):self.recover()

    def test_changed_public_snapshot_moved_git_parent_and_extra_record_do_not_pass(self):
        old=self.snapshot; self.snapshot=b'{"source_commit":"'+b'd'*40+b'"}'
        with self.assertRaisesRegex(ValueError,'anonymous Source snapshot'):self.recover()
        self.snapshot=old; self.scope['served_site']='f'*40
        with self.assertRaisesRegex(ValueError,'actual failed Git tip parent'):self.recover()
        self.scope['served_site']=self.old;self.scope['never_served_record_paths'].append('data/records/already-live.json')
        with self.assertRaisesRegex(ValueError,'failed-tip record'):self.recover()


if __name__=='__main__':unittest.main()
