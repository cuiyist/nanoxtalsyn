from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pages_figure_routes import (ROUTE_GROUP_BODY, ROUTE_GROUP_HEADER, ROUTE_INDEX, ROUTE_STRIPE_HEADER,
                                 ROUTE_AVIF_STRIPE_HEADER, route_index, route_plan)
from compact_pages_stage import version_figure_consumers

spec=importlib.util.spec_from_file_location('native_figure_index_brand_test',Path(__file__).resolve().parents[2]/'tools/ci/brand_name_scan.py')
n6=importlib.util.module_from_spec(spec)
spec.loader.exec_module(n6)


class PagesFigureRoutesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stage = Path(self.tmp.name)
        self.key = 'assets/paper-reviews/paper/figure-2.png'
        self.target = self.key[:-4]+'.webp'
        data = bytes.fromhex('524946461a000000574542505650384c0e0000002f000000000710fd8ffe07000000')
        p = self.stage/self.target
        p.parent.mkdir(parents=True)
        p.write_bytes(data)
        self.original = {'path':self.key,'sha256':'2'*64,'bytes':1850}
        self.checked = {'files':[self.original,{'path':ROUTE_INDEX,'bytes':20,'sha256':'1'*64},
                                 {'path':'data/records/exact.json','bytes':111,'sha256':'3'*64}]}
        self.rows = [{'current_site_path':self.key,'derivative_path':self.target,'host':'mirror',
                      'private_original_sha256':self.original['sha256'],'old_bytes':self.original['bytes'],
                      'derivative_bytes':len(data),'derivative_sha256':sha256(data).hexdigest()}]

    def run_plan(self,checked=None,rows=None,**overrides):
        options = {'routed_families':{'paper-reviews'},'main_bytes':2000,'mirror_overhead':10}
        return route_plan(self.checked if checked is None else checked,self.rows if rows is None else rows,
                          self.stage,**(options|overrides))

    def test_intake_original_route_preserves_digest_and_one_host(self):
        exact={self.key:{'bytes':1850,'sha256':'2'*64}}
        options=dict(compact_index=True,protected_intake_originals=exact,
                     mirror_originals={self.key:'mirror'})
        plan=self.run_plan(rows=[],**options)
        self.assertEqual(plan['origins']['mirror'],exact)
        self.assertNotIn(self.key,plan['origins']['main'])
        decoded=json.loads(n6.figure_route_stripe(ROUTE_INDEX,plan['index']))
        self.assertEqual(decoded,{self.key:['mirror',self.key,'2'*64]})
        with self.assertRaises(ValueError):
            self.run_plan(**options)
        with self.assertRaises(ValueError):
            self.run_plan(rows=[],**(options|{'mirror_originals':{self.key:'main'}}))
        with self.assertRaises(ValueError):
            self.run_plan(rows=[],**(options|{'protected_intake_originals':{}}))

    def test_exact_payload_budget_and_routes(self):
        p = self.run_plan()
        self.assertIn(self.rows[0]['derivative_sha256'].encode(),p['index'])
        self.assertNotIn(self.original['sha256'].encode(),p['index'])
        self.assertEqual(p['removed_originals'],[self.key])
        self.assertEqual(p['mirror_planned_bytes'],10+self.rows[0]['derivative_bytes'])
        self.assertEqual(p['main_planned_bytes'],2000-20-self.original['bytes']+len(p['index']))
        self.assertEqual(p['publication_credit'],0)

    def test_grouped_index_preserves_checked_hashes_and_rejects_alternative_targets(self):
        vector = 'assets/paper-reviews/paper/illustration.svg'
        cross_directory = 'assets/source-figures/other/Compound.v2.JPEG'
        rows = {self.key:['mirror',self.target,'a'*64],vector:['main',vector,'b'*64],
                cross_directory:['main',cross_directory[:-5]+'.webp','c'*64]}
        data = route_index(rows)
        self.assertTrue(data.startswith(ROUTE_GROUP_HEADER) and data.endswith(ROUTE_GROUP_BODY))
        self.assertEqual(data,route_index(dict(reversed(list(rows.items())))))
        self.assertEqual(json.loads(data[len(ROUTE_GROUP_HEADER):-len(ROUTE_GROUP_BODY)]),[
            ['assets/paper-reviews/paper/',[['figure-2.png',1,'a'*64],['illustration.svg',0,'b'*64]]],
            ['assets/source-figures/other/',[['Compound.v2.JPEG',0,'c'*64]]],
        ])
        with self.assertRaisesRegex(ValueError,'nonstandard checked figure route'):
            route_index({self.key:['mirror',vector,'a'*64]})
        with self.assertRaisesRegex(ValueError,'nonstandard checked figure route'):
            route_index({'assets/paper-reviews/../unsafe.png':['mirror','assets/paper-reviews/../unsafe.webp','a'*64]})

    def test_refuses_missing_changed_and_oversized_payload(self):
        with self.assertRaisesRegex(ValueError,'cover every'):
            self.run_plan(rows=[])
        row = self.rows[0]|{'private_original_sha256':'a'*64}
        with self.assertRaisesRegex(ValueError,'checked original'):
            self.run_plan(rows=[row])
        with self.assertRaisesRegex(ValueError,'exceeds capacity'):
            self.run_plan(mirror_limit=11)
        with self.assertRaisesRegex(ValueError,'exceeds capacity'):
            self.run_plan(master_limit=100)

    def test_compact_route_stripe_keeps_exact_hosts_targets_and_hashes(self):
        other='assets/figures/a/Sample.SVG'
        vector={other:['main',other,'b'*64],self.key:['mirror',self.target,'a'*64]}
        payload=route_index(vector,stripe=True)
        self.assertTrue(payload.startswith(ROUTE_STRIPE_HEADER))
        self.assertEqual(json.loads(n6.figure_route_stripe(ROUTE_INDEX,payload)),vector)
        self.assertEqual(payload,route_index(dict(reversed(list(vector.items()))),stripe=True))
        self.assertIsNone(n6.figure_route_stripe(ROUTE_INDEX,route_index(vector)))
        for path,body in (('other.mjs',payload),(ROUTE_INDEX,payload[:-1]),
                          (ROUTE_INDEX,payload.replace(b'figure-2.png',b'../figure-2.png')),
                          (ROUTE_INDEX,payload.replace(b'charCodeAt(i++)',b'charCodeAt(i+1)'))):
            with self.subTest(path=path,digest=sha256(body).hexdigest()):
                with self.assertRaises(ValueError): n6.figure_route_stripe(path,body)
        checked=self.run_plan(compact_index=True)
        self.assertTrue(checked['index'].startswith(ROUTE_STRIPE_HEADER))
        self.assertEqual(checked['main_planned_bytes'],2000-20-self.original['bytes']+len(checked['index']))

    def test_mixed_codec_route_preserves_old_url_sha_and_size_gate(self):
        out=self.key[:-4]+'.avif'
        header=b'\x00\x00\x00\x18ftypavif\x00\x00\x00\x00avifmif1'
        (self.stage/out).write_bytes(header)
        row=self.rows[0]|{'derivative_path':out,'derivative_sha256':sha256(header).hexdigest(),
                          'derivative_bytes':len(header)}
        plan=self.run_plan(rows=[row],compact_index=True)
        self.assertTrue(plan['index'].startswith(ROUTE_AVIF_STRIPE_HEADER))
        self.assertEqual(json.loads(n6.figure_route_stripe(ROUTE_INDEX,plan['index'])),
                         {self.key:['mirror',out,row['derivative_sha256']]})
        self.assertEqual(plan['mirror_planned_bytes'],10+len(header))
        with self.assertRaisesRegex(ValueError,'invalid delivery destination'):
            n6.figure_route_stripe(ROUTE_INDEX,plan['index'].replace(b'["figure-2.png",3]',b'["figure-2.png",7]'))
        with self.assertRaisesRegex(ValueError,'exceeds capacity'):
            self.run_plan(rows=[row],mirror_limit=11)
        wrong=header.replace(b'ftypavif',b'ftypmif1')
        (self.stage/out).write_bytes(wrong)
        with self.assertRaisesRegex(ValueError,'signature'):
            self.run_plan(rows=[row|{'derivative_sha256':sha256(wrong).hexdigest()}])

    def test_compact_figure_cache_versions_indexes_and_transitive_consumers(self):
        files={ROUTE_INDEX:b'export default {};',
               'figure-delivery.mjs':b'import router from "./figure-delivery-index.mjs?v=old";',
               'legacy-delivery.mjs':b'import assets from "./figure-delivery-index.mjs?v=old";',
               'reader-app.mjs':b'import {delivery} from "./figure-delivery.mjs?v=old";',
               'records/test.html':b'<script type="module" src="../reader-app.mjs?v=old"></script>',
               'untouched.mjs':b'export default "unrelated.mjs?v=old";',
               '404.html':b'<script type="module" src="/nanoxtalsyn-site/legacy-delivery.mjs?v=old"></script>'}
        for name,body in files.items():
            dest=self.stage/name; dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(body)
        inventory={k:{'bytes':len(v),'sha256':sha256(v).hexdigest()} for k,v in files.items()}
        fresh,names=version_figure_consumers(self.stage.resolve(),inventory,{},b'pages-figures-ver')
        self.assertEqual(names,{ROUTE_INDEX,'figure-delivery.mjs','legacy-delivery.mjs','reader-app.mjs'})
        self.assertEqual(set(fresh),set(files)-{ROUTE_INDEX,'untouched.mjs'})
        self.assertTrue(all(v.replace(b'?v=pages-figures-ver',b'?v=old')==files[k] for k,v in fresh.items()))

    def test_ambiguous_and_unsafe_routes_fail(self):
        with self.assertRaisesRegex(ValueError,'duplicate figure'):
            self.run_plan(rows=self.rows*2)
        with self.assertRaisesRegex(ValueError,'target or delivery'):
            self.run_plan(rows=[self.rows[0]|{'derivative_path':'../elsewhere.webp'}])
        checked = deepcopy(self.checked)
        checked['files'].append(self.original|{'path':self.key.replace('.png','.jpeg')})
        with self.assertRaisesRegex(ValueError,'collision'):
            self.run_plan(checked=checked,rows=self.rows+[self.rows[0]|{'current_site_path':checked['files'][-1]['path']}])

    def test_protected_intake_bytes_cannot_be_reencoded_or_mirrored(self):
        proof={self.key:{'sha256':self.original['sha256'],'bytes':self.original['bytes']}}
        plan=self.run_plan(rows=[],protected_intake_originals=proof)
        self.assertEqual(plan['protected_intake_originals'],[self.key])
        self.assertIn(self.key,plan['kept_originals'])
        self.assertFalse(plan['removed_originals'])
        self.assertFalse(plan['origins']['mirror'])
        self.assertEqual(plan['main_planned_bytes'],2000-20+len(plan['index']))
        with self.assertRaisesRegex(ValueError,'Unapproved or duplicate'):
            self.run_plan(protected_intake_originals=proof)
        with self.assertRaisesRegex(ValueError,'checked primary originals'):
            self.run_plan(rows=[],protected_intake_originals={self.key:proof[self.key]|{'bytes':1}})
        with self.assertRaisesRegex(ValueError,'non-mirror'):
            self.run_plan(rows=[],keep_originals=[self.key])

    def test_u2_legacy_exact_fallback_counts_every_byte_and_keeps_legacy_primary_url(self):
        witness={'sha256':self.original['sha256'],'bytes':self.original['bytes'],
                 'visual_receipt_sha256':'4'*64}
        plan=self.run_plan(rows=[],exact_legacy_originals={self.key:witness})
        self.assertEqual(plan['exact_legacy_originals'],[self.key])
        self.assertEqual(plan['kept_originals'],[self.key])
        self.assertEqual(plan['protected_intake_originals'],[])
        self.assertEqual(plan['removed_originals'],[])
        self.assertEqual(plan['origins'],{'main':{},'mirror':{}})
        self.assertEqual(plan['mirror_planned_bytes'],10)
        self.assertEqual(plan['main_planned_bytes'],2000-20+len(plan['index']))
        with self.assertRaisesRegex(ValueError,'exceeds capacity'):
            self.run_plan(rows=[],exact_legacy_originals={self.key:witness},master_limit=100)

    def test_u2_legacy_fallback_rejects_changed_bytes_unknown_comparison_and_duplicate_route(self):
        witness={'sha256':self.original['sha256'],'bytes':self.original['bytes'],
                 'visual_receipt_sha256':'4'*64}
        for changed in ({'bytes':witness['bytes']+1},{'sha256':'6'*64},{'visual_receipt_sha256':'0'*64}):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError,'checked original'):
                self.run_plan(rows=[],exact_legacy_originals={self.key:witness|changed})
        with self.assertRaisesRegex(ValueError,'duplicate figure'):
            self.run_plan(exact_legacy_originals={self.key:witness})
        with self.assertRaisesRegex(ValueError,'checked original'):
            self.run_plan(rows=[],exact_legacy_originals={self.key:witness},
                          protected_intake_originals={self.key:{k:witness[k] for k in ('bytes','sha256')}})
