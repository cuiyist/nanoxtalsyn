from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compact_pages_dependencies import collect, exact_mirror_job


class DependencyReceiptTest(unittest.TestCase):
    def setUp(self):
        self.commit='a'*40
        self.source='b'*40
        self.run=13
        self.attempt=2
        self.base='/actions/runs/13'
        self._calls=[]
        self.jobs=[{'name':'deploy','id':5,'run_id':self.run,'run_attempt':self.attempt,'head_sha':self.commit,
                  'status':'completed','conclusion':'success','steps':[{'name':'Deploy the validated Pages artifact',
                    'status':'completed','conclusion':'success','started_at':'2026-12-08T00:00:00Z',
                    'completed_at':'2026-12-08T00:03:12Z'}]}]
        self.expected={
            '/branches/main':{'commit':{'sha':self.commit}},
            self.base:{'id':self.run,'run_attempt':self.attempt,'head_sha':self.commit,'head_branch':'main',
                       'status':'completed','conclusion':'success','path':'.github/workflows/pages.yml'},
            self.base+'/attempts/2/jobs?per_page=100':{'jobs':self.jobs,'total_count':1}
        }
        spec={'bytes':7,'sha256':'c'*64,'url':'immutable Gated GitHub Release ZIP'}
        self.index={'source_commit':self.source,'outside_pages_bundle':True,'assets':{'shape.zip':spec|{'members':{}}}}
        self.stage={'source_commit':self.source,'archive_source':self.source,'publication_credit':0,
                    'verified_public_or_released':False,'download_assets':{'shape.zip':spec},
                    'mirror_inventory':{'index.html':{'bytes':7,'sha256':'d'*64}}}

    def get(self,key):
        self._calls.append(key)
        return self.expected[key]

    def archives(self,index):
        self.assertEqual(index,self.index)
        return {'passed':True,'anonymous':True,'assets':self.stage['download_assets']}

    def mirror(self,rows,site_commit,source_commit):
        self.assertEqual(rows,self.stage['mirror_inventory'])
        self.assertEqual((site_commit,source_commit),(self.commit,self.source))
        return {'passed':True,'anonymous':True,'checked_files':len(rows)}

    def test_current_exact_attempt_and_both_public_hosts_are_independent(self):
        with TemporaryDirectory() as t:
            receipt=Path(t)/'done'
            out=collect(self.stage,self.index,self.commit,self.run,self.attempt,receipt,
                        get=self.get,verify_archives=self.archives,verify_mirror=self.mirror)
            self.assertEqual(out['mirror_attempt'],2)
            self.assertTrue((receipt/'compact-public-dependencies.json').is_file())
            self.assertEqual(self._calls.count('/branches/main'),2)

    def test_wrong_site_or_execution_fails_closed(self):
        self.expected['/branches/main']['commit']['sha']='e'*40
        with self.assertRaisesRegex(ValueError,'no longer names'):
            exact_mirror_job(self.get,self.run,self.attempt,self.commit)
        self.expected['/branches/main']['commit']['sha']=self.commit
        self.expected[self.base]['path']='.github/workflows/testing.yml'
        with self.assertRaisesRegex(ValueError,'actual mirror Pages workflow'):
            exact_mirror_job(self.get,self.run,self.attempt,self.commit)

    def test_detached_experiment_never_contacts_a_public_host(self):
        with TemporaryDirectory() as t:
            self.stage['independent_local_runtime_experiment_not_stock_final']=True
            with self.assertRaisesRegex(ValueError,'detached runtime prototype'):
                collect(self.stage,self.index,self.commit,self.run,self.attempt,Path(t)/'blocked',get=self.get)
            self.assertEqual(self._calls,[])


if __name__=='__main__':
    unittest.main()
