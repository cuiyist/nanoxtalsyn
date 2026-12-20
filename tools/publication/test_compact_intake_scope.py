"""Offline compact publisher regression: real path/byte gates, synthetic inventory."""
import copy
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ci_site_publish as ci
import brand_name_scan as scan

RECORD='data/records/synthetic-1.json'
UNCHANGED='assets/chemical-registry/preserved.svg'
PNG='assets/paper-reviews/synthetic/one.png'
PNG3='assets/paper-reviews/synthetic/two.png'
SCOPE='compact_intake_partition_sha256'


class SplitDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name).resolve()
        self.manifest={'files':[{'path':k} for k in ('index.html',RECORD,UNCHANGED,'other.html')]}
        self.stage={'files_added':[RECORD],'files_changed':['index.html'],
            'compact_transport':{'intake_delivery':{'intake_files':4,'sha256':'c'*64,
                                'verified_by_mirror':{PNG:'mirror',PNG3:'mirror3'}}},
            'compact_intake_verification_paths':[RECORD,UNCHANGED]}
        self.paths=sorted(['index.html',RECORD,UNCHANGED])
        self.live={'checked_changed_files':self.paths,
                   SCOPE:scan.compact_intake_scope(self.stage,[r['path'] for r in self.manifest['files']])[1]}

    def dump(self,name,data):
        path=self.work/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(data),encoding='utf8')
        return path

    def scope(self,stage,live,manifest):
        args=SimpleNamespace(phase='published',stage_receipt=self.dump('fixture-stage',stage),
             live_receipt=self.dump('fixture-live',live),recovery_receipt=None)
        return scan.release_paths(args,manifest)

    def test_all_primary_files_including_unchanged(self):
        self.assertEqual(self.scope(self.stage,self.live,self.manifest),self.paths)
        for path in self.paths:
            with self.subTest(missing=path), self.assertRaises(ValueError):
                self.scope(self.stage,{'checked_changed_files':[v for v in self.paths if v!=path],
                                       SCOPE:self.live[SCOPE]},self.manifest)
        with self.assertRaises(ValueError):
            self.scope(self.stage,{**self.live,'checked_changed_files':self.paths+[PNG]},self.manifest)

    def test_invalid_mirror_partition_at_stage(self):
        for keys in ({},None,[],{PNG:'mirror2',PNG3:'mirror3'},{PNG:'mirror',PNG3:'main'},
                     {RECORD:'mirror',PNG3:'mirror3'},{PNG:'mirror',PNG.upper():'mirror'},
                     {PNG:'mirror',PNG.replace('one','One'):'mirror3'},
                     {PNG:'mirror',PNG3.replace('two.png','../two.png'):'mirror3'},
                     {PNG:'mirror',PNG3.replace('.png','.svg'):'mirror3'}):
            data=copy.deepcopy(self.stage)
            data['compact_transport']['intake_delivery']['verified_by_mirror']=keys
            with self.subTest(keys=keys),self.assertRaises(ValueError):
                scan.compact_intake_scope(data,self.paths)
        for bad in (True,2,3,4.0,5):
            data=copy.deepcopy(self.stage)
            data['compact_transport']['intake_delivery']['intake_files']=bad
            with self.subTest(count=bad),self.assertRaises(ValueError):
                scan.compact_intake_scope(data,self.paths)
        with self.assertRaises(ValueError):
            scan.compact_intake_scope(self.stage,self.paths+[PNG.upper()])
        for bad in ([],[RECORD,RECORD],[RECORD],[RECORD,'missing.html']):
            with self.subTest(paths=bad),self.assertRaises(ValueError):
                scan.compact_intake_scope({**self.stage,'compact_intake_verification_paths':bad},self.paths)

    def test_same_size_substitution_or_lost_handoff(self):
        for change in ({'verified_by_mirror':{PNG:'mirror3',PNG3:'mirror'}},
                       {'verified_by_mirror':{PNG:'mirror',PNG3.replace('two','extra'):'mirror3'}},
                       {'sha256':'d'*64}):
            s=copy.deepcopy(self.stage)
            s['compact_transport']['intake_delivery'].update(change)
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'partition'):
                self.scope(s,self.live,self.manifest)
        for paths in ([UNCHANGED,RECORD],[RECORD,'other.html']):
            s={**self.stage,'compact_intake_verification_paths':paths}
            with self.assertRaisesRegex(ValueError,'partition'):
                self.scope(s,self.live,self.manifest)
        for value in (None,'a'*64):
            with self.assertRaisesRegex(ValueError,'partition'):
                self.scope(self.stage,{**self.live,SCOPE:value},self.manifest)
        with self.assertRaisesRegex(ValueError,'partition'):
            self.scope(self.stage,{'checked_changed_files':self.paths},self.manifest)

    def test_real_verifier_reopens_partition_before_brand_scan(self):
        # No server, network request, deployment, credentials or actual receipts.
        work=self.work
        (work/'receipts').mkdir()
        source='1'*40
        build={'source_commit':source,'release_id':'fixture','candidate_tree_sha256':'2'*64,
               'final_tree_sha256':'2'*64,'allowlist_sha256':'3'*64}
        self.dump('build.json',build)
        for k in ci.compact.NEEDED|{RECORD,UNCHANGED}:
            self.dump(ci.compact.PAYLOAD/k,{'fixture':k})
        table=ci.compact.inventory(work/ci.compact.PAYLOAD)
        self.assertTrue(set(self.paths)<=table.keys())
        stage={**self.stage,'new_papers':{'fixture':['synthetic-1']},'paper_routes':{},'material_routes':{},
               'site_base_commit':'4'*40,'source_commit':source,'release_id':'fixture',
               'pages_budget':ci.stage_budget(work/ci.compact.PAYLOAD)}
        batch={'main_inventory':table,'protected_intake_originals':[PNG,PNG3],'exact_mirror_routes':{}}
        pins=[dict(path=k,kind='canonical_record' if k==RECORD else 'registered_asset',**table[k])
              for k in (RECORD,UNCHANGED)]
        for host,k,h in [('mirror',PNG,'5'),('mirror3',PNG3,'6')]:
            row={'bytes':100,'sha256':h*64}
            batch[host+'_inventory']={k:row}
            batch['exact_mirror_routes'][k]=[host,k,h*64]
            pins.append(dict(path=k,kind='registered_asset',**row))
        control={'schema':'nanoxtalsyn-compact-intake-delivery-scope/1','source_commit':source,
                 'files':pins,'payload_bytes':sum(r['bytes'] for r in pins),'canonical_records':1,'registered_assets':3}
        self.dump(ci.compact.ASSEMBLY,batch)
        self.dump(ci.compact.INTAKE_PINS,control)
        def fixture_hash(name):
            return hashlib.sha256(self.dump('publication/'+name,{}).read_bytes()).hexdigest()
        manifest={'schema_version':'mattersyn-public-release-allowlist/1','repo':'mattersyn-site',
            'source_commit':source,'release_id':'fixture','policy_sha256':fixture_hash('public-release-policy.json'),
            'asset_rights_registry_sha256':fixture_hash('asset-rights-registry.json'),
            'files':[dict(path=k,decision='allow',review_status='approved',**v) for k,v in table.items()]}
        self.dump(ci.compact.ALLOWLIST,manifest)
        compact=dict(schema=ci.compact.SCHEMA,source_commit=source,release_id='fixture',
            site_base_commit=stage['site_base_commit'],stock_tree_sha256=build['final_tree_sha256'],
            complete_candidate_brand_sha256='a'*64,independent_attachment_sha256='b'*64,
            stock_allowlist_sha256=build['allowlist_sha256'],allowlist=ci.compact.checked_allowlist(work,work,build,table),
            intake_delivery=ci.compact.intake_binding(work,build,batch,['synthetic-1']),
            **ci.compact.validate_payload(table,ci.rb.SITE_CONTROL,[]))
        stage['compact_transport']=compact
        self.dump('stage.json',stage)
        self.dump('push.json',dict(pushed=True,site_commit='7'*40,compact_inventory_sha256=compact['inventory_sha256'],
            source_commit=source,site_base_commit=stage['site_base_commit']))
        args=SimpleNamespace(work=work,source=work,site_repo='fixture',site_url='https://invalid.example/',pages_minutes=1)
        responses={'passed':True,'source_commit':source,'site_url':scan.NEW_BASE,'anonymous':True,
                   'checked_changed_files':self.paths,'checked_files':len(self.paths),
                   'checked_paper_routes':[],'checked_material_routes':[]}
        with patch.object(ci,'wait_for_pages',return_value=(True,[[1,'success']])) as wait, \
             patch.object(ci.rb,'verify_live',return_value=responses) as live, \
             patch.object(ci,'measured_pages_deployment',return_value={'deployment_seconds':1}), \
             patch.object(ci,'scan_published_brand') as scan_call, patch.object(ci,'log'):
            self.assertEqual(ci.cmd_verify(args),0)
            self.assertEqual(live.call_args.kwargs['changed_paths'],self.paths)
            scan_call.assert_called_once()
            proof=json.loads((work/'receipts/live-verification.json').read_bytes())
            inputs=SimpleNamespace(manifest=work/ci.compact.ALLOWLIST,source_commit=source,site_commit='7'*40,
                 build_receipt=work/'build.json',stage_receipt=work/'stage.json',
                 push_receipt=work/'push.json',live_receipt=work/'receipts/live-verification.json')
            self.assertEqual(len(scan.published_binding(inputs,manifest)),4)
            self.assertEqual(self.scope(stage,proof,manifest),self.paths)
            # A different host, missing original, or changed digest cannot reach HTTP.
            for bad in ('host','missing','bytes','copy_on_2','copy_on_3','missing_on_3','hash_on_3'):
                changed=copy.deepcopy(batch)
                if bad=='host':changed['exact_mirror_routes'][PNG][0]='mirror3'
                elif bad=='missing':changed['protected_intake_originals'].remove(PNG)
                elif bad=='copy_on_2':changed['mirror_inventory'][PNG3]=changed['mirror3_inventory'][PNG3]
                elif bad=='copy_on_3':changed['mirror3_inventory'][PNG]=changed['mirror_inventory'][PNG]
                elif bad=='missing_on_3':del changed['mirror3_inventory'][PNG3]
                elif bad=='hash_on_3':changed['mirror3_inventory'][PNG3]['sha256']='9'*64
                else:changed['mirror_inventory'][PNG]['sha256']='8'*64
                self.dump(ci.compact.ASSEMBLY,changed)
                with self.subTest(case=bad),redirect_stdout(io.StringIO()) as messages,self.assertRaises(SystemExit):
                    ci.cmd_verify(args)
                self.assertIn('Compact anonymous verification input changed',messages.getvalue())
            self.assertEqual((wait.call_count,live.call_count,scan_call.call_count),(1,1,1))


class RouteScopeTests(unittest.TestCase):
    def test_per_invocation_inventory_groups(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dist=Path(temp.name)
        data=dist/'data'
        (data/'records').mkdir(parents=True)
        (dist/'records').mkdir()
        index=data/'inventory-summary.json'
        (data/'paper-review-index.json').write_text('{"papers":[]}',encoding='utf-8')
        papers={}
        rows=[]
        for sid in ('one','two'):
            rid=sid+'-1'
            papers[sid]=[rid]
            doi='10.0000/'+sid
            rec=dict(record_id=rid,lineage=dict(source_group=sid),quality=dict(review_status='source_extracted'),
                     sources=[dict(id=sid,doi=doi)])
            (data/'records'/(rid+'.json')).write_text(json.dumps(rec),encoding='utf-8')
            (dist/'records'/(rid+'.html')).touch()
            rows.append(dict(paper_id=sid,source_group=sid,doi=doi,record_ids=[rid],review_scope='selected',
                  main_status='extracted_not_expert_reviewed',review_status='source_extracted',
                  documents=[dict(role='main',page_count=1,pages_read=[1],all_text_read=True,all_visually_reviewed=False)],
                  evidence_locator='data/records/'+rid+'.json',record_urls={rid:'records/'+rid+'.html'}))
        index.write_text(json.dumps(dict(per_paper=rows)),encoding='utf-8')
        reader=Path.read_text
        seen=[]
        def observed(path,*args,**kwargs):
            if path==index:seen.append(path)
            return reader(path,*args,**kwargs)
        with patch.object(Path,'read_text',observed):
            self.assertEqual(set(ci.rb.new_paper_routes(dist,papers)),set(papers))
        self.assertEqual(seen,[index])
        for cases in (rows[:1], rows+[rows[0]]):
            index.write_text(json.dumps(dict(per_paper=cases)),encoding='utf-8')
            with self.assertRaisesRegex(SystemExit,'expected one scoped inventory row'):
                ci.rb.new_paper_routes(dist,papers)


if __name__=='__main__':unittest.main()
