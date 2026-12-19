from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
from brand_name_scan import published_binding
from compact_pages_transport import NEEDED, SCHEMA, intake_binding, validate_payload
from pages_mirror_verification import inventory_digest


class CompactTransportChecks(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.source='a'*40
        self.site='b'*40
        self.base='c'*40
        self.allow_sha='d'*64
        self.stock_sha='e'*64
        self.build={'source_commit':self.source,'release_id':'site-exact',
                    'candidate_tree_sha256':self.stock_sha,'final_tree_sha256':self.stock_sha,
                    'allowlist_sha256':self.allow_sha}
        self.record='data/records/abc-1.json'
        self.asset='assets/paper-reviews/paper/figure.png'
        self.rows={k:{'bytes':30,'sha256':'f'*64} for k in (set(NEEDED)|{self.record,self.asset})}
        self.stage={'source_commit':self.source,'site_base_commit':self.base,'release_id':'site-exact'}

    def save(self, rel, obj):
        p=self.root/rel
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(obj),encoding='utf-8')
        return p

    def test_unsafe_or_carried_recovery_path_fails(self):
        passed=validate_payload(self.rows,{'.release-control'},[self.record])
        self.assertEqual(passed['bytes'],sum(r['bytes'] for r in self.rows.values()))
        self.assertEqual(passed['inventory_sha256'],inventory_digest(self.rows))
        for paths,recovery in ((self.rows,['data/needs-recovery.json']),(
                self.rows|{'.release-control/not-public':self.rows[self.asset]},[]),(
                self.rows|{self.asset.upper():self.rows[self.asset]},[])):
            with self.assertRaises(ValueError):
                validate_payload(paths,{'.release-control'},recovery)

    def test_only_the_exact_intake_original_can_move_to_one_bound_host(self):
        key=self.asset
        self.save('compact/control/intake-pins.json',{
            'schema':'nanoxtalsyn-compact-intake-delivery-scope/1','source_commit':self.source,
            'files':[{'path':self.record,'kind':'canonical_record',**self.rows[self.record]},
                     {'path':key,'kind':'registered_asset',**self.rows[key]}],
            'payload_bytes':60,'canonical_records':1,'registered_assets':1})
        stage={'main_inventory':self.rows.copy(),'protected_intake_originals':[key],
               'exact_mirror_routes':{key:['mirror',key,'f'*64]},
               'mirror_inventory':{key:self.rows[key]}}
        def bind():
            return intake_binding(self.root,self.build,stage,['abc-1'])
        with self.assertRaises(ValueError):bind()
        del stage['main_inventory'][key]
        self.assertEqual(bind()['verified_by_mirror'],{key:'mirror'})
        stage['mirror3_inventory']=stage['mirror_inventory']
        with self.assertRaises(ValueError):bind()
        del stage['mirror3_inventory']
        stage['mirror_inventory'][key]={'bytes':30,'sha256':'a'*64}
        with self.assertRaises(ValueError):bind()

    def test_intake_guard_requires_exact_originals_and_real_record_scope(self):
        assembly={'main_inventory':self.rows,'protected_intake_originals':[self.asset]}
        with self.assertRaises(ValueError):
            intake_binding(self.root,self.build,assembly,['abc-1'])
        scope={'schema':'nanoxtalsyn-compact-intake-delivery-scope/1','source_commit':self.source,
               'files':[{'path':self.record,'kind':'canonical_record',**self.rows[self.record]},
                        {'path':self.asset,'kind':'registered_asset',**self.rows[self.asset]}],
               'payload_bytes':60,'canonical_records':1,'registered_assets':1}
        self.save('compact/control/intake-pins.json',scope)
        self.assertEqual(intake_binding(self.root,self.build,assembly,['abc-1'])['intake_verification_payload_bytes'],60)
        with self.assertRaises(ValueError):
            intake_binding(self.root,self.build,assembly,['another-1'])
        self.rows[self.asset]['sha256']='1'*64
        with self.assertRaisesRegex(ValueError,'changed, moved'):
            intake_binding(self.root,self.build,assembly,['abc-1'])

    def test_native_branding_binding_needs_all_the_compact_receipts(self):
        manifest={'source_commit':self.source,'release_id':'site-exact',
                  'files':[{'path':k,**v} for k,v in self.rows.items()]}
        allow=self.save('allow.json',manifest)
        sha=inventory_digest(self.rows)
        self.stage['compact_transport']={
            'schema':SCHEMA,'source_commit':self.source,'site_base_commit':self.base,'release_id':'site-exact',
            'stock_tree_sha256':self.stock_sha,'stock_allowlist_sha256':self.allow_sha,
            'allowlist':{'bytes':allow.stat().st_size,'sha256':sha256(allow.read_bytes()).hexdigest()},
            'inventory_sha256':sha,'independent_attachment_sha256':'2'*64,'complete_candidate_brand_sha256':'3'*64,
            'files':len(self.rows),'bytes':sum(r['bytes'] for r in self.rows.values())}
        push={'source_commit':self.source,'site_commit':self.site,'pushed':True,
              'site_base_commit':self.base,'compact_inventory_sha256':sha}
        live={'source_commit':self.source,'compact_inventory_sha256':sha,'passed':True,'anonymous':True,
              'site_url':'https://cuiyist.github.io/nanoxtalsyn-site/','pages_runs':[[42,'success']]}
        def check():
            return published_binding(SimpleNamespace(source_commit=self.source,site_commit=self.site,manifest=allow,
                build_receipt=self.save('build.json',self.build),stage_receipt=self.save('stage.json',self.stage),
                push_receipt=self.save('push.json',push),live_receipt=self.save('live.json',live)),manifest)
        self.assertEqual(len(check()),4)
        with self.assertRaisesRegex(ValueError,'staged, pushed or anonymously verified'):
            live['compact_inventory_sha256']='4'*64
            check()
        live['compact_inventory_sha256']=sha
        with self.assertRaisesRegex(ValueError,'branding check is required'):
            del self.stage['compact_transport']['complete_candidate_brand_sha256']
            check()


if __name__=='__main__':
    unittest.main()
