from base64 import b64encode
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


ATLAS=Path(__file__).resolve().parents[1]
ROOT=ATLAS.parent
sys.path.insert(0,str(ATLAS/'scripts'))
from compact_internal_indexes import (ENTRY,LEAF_VERSION,LOADER,LIMITS,MOLECULE_READER,OVERLAY,OVERLAY_SCHEMA,VERSION,
                                      CRYSTAL_REGISTRY,FINITE_PBSE,PRODUCT_CONTEXT,project)

spec=importlib.util.spec_from_file_location('individual_index_brand_test',ROOT/'tools/ci/brand_name_scan.py')
n6=importlib.util.module_from_spec(spec)
spec.loader.exec_module(n6)


REGISTRY='assets/chemical-registry/registry.json'
LIBRARY='data/library-index.json'


def encoded(value):
    return json.dumps(value,separators=(',',':')).encode('ascii')


def pin(raw):
    return {'bytes':len(raw),'sha256':sha256(raw).hexdigest()}


class InternalIndexTransportTest(unittest.TestCase):
    def specimen(self,where,extra=None):
        finite=encoded({'id':'sashchiuk-2004-pbse-ideal-reference-finite','formula':'PbSe',
                        'representation':'finite_illustrative_particle','evidence_type':'illustrative',
                        'periodic':False,'training_eligible':False,'measured_sample_structure':False,
                        'atoms':[{'example':str(i)*240} for i in range(20)]})
        crystal_entry={'finiteModelPath':FINITE_PBSE.removeprefix('assets/crystal-references/'),
                       'finiteModelSha256':pin(finite)['sha256'],'scope':'support'*800}
        body={
            REGISTRY:encoded({'entries':[{'id':str(i),'label':'example'*120} for i in range(20)]}),
            LIBRARY:json.dumps({'papers':[{'id':i,'methods':['reference'*77]*2} for i in range(12)]},indent=2).encode(),
            'assets/chemical-registry/bindings.json':encoded({'recordBindings':{'p':'example'*1000}}),
            'assets/chemical-registry/solution-components.json':encoded({'contexts':['example'*1000]}),
            'data/reader-morphology-interpretations.json':encoded({'entries':{'scope':'example'*1000}}),
            OVERLAY:encoded({'schema':OVERLAY_SCHEMA,'entries':{'reference':'example'*1000},
                             'originalRegistrySha256':'a'*64,'originalBindingsSha256':'b'*64}),
            FINITE_PBSE:finite,
            PRODUCT_CONTEXT:encoded({'schema':'mattersyn-source-product-contexts/1',
                                     'recordContexts':{'one':'context'*800},'sourceNotices':{}}),
            CRYSTAL_REGISTRY:encoded({'schema_version':'mattersyn-reference-registry/1',
                                      'entries':[crystal_entry],'excluded_materials':[]}),
            'data/records/sample.json':b'{"source":"constant canonical raw"}',
            'record-section-pilot.mjs':b"import('./illustrated-record.mjs');",
            'illustrated-record.mjs':b"import './reader-app.mjs?v=old';",
            'records/example.html':b'<script type="module" src="../record-section-pilot.mjs"></script>'
                                   b'<a href="../data/records/sample.json">Download JSON</a>',
            'ignore.mjs':b"import './ordinary-static.mjs?v=old';",
            LOADER:(ATLAS/'static'/LOADER).read_bytes(),
        }
        for name in ENTRY:
            body[name]=f"import './{LOADER}?v={VERSION.decode()}';".encode('ascii')
        body.update(extra or {})
        for k,raw in body.items():
            f=where/k;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(raw)
        return body,{k:pin(v) for k,v in body.items()}

    def test_exact_runtime_paths_and_unchanged_download(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            original,files=self.specimen(root)
            library=encoded(json.loads(original[LIBRARY]))
            changes,desc=project(root,files,{LIBRARY:library},set())
            self.assertEqual(set(desc['packed']),set(LIMITS))
            self.assertNotIn('data/records/sample.json',changes)
            self.assertNotIn('ignore.mjs',changes)
            self.assertIn(b'src="../record-section-pilot.mjs?v='+VERSION+b'"',changes['records/example.html'])
            self.assertIn(b'<a href="../data/records/sample.json">',changes['records/example.html'])
            self.assertTrue(set(ENTRY)<=set(desc['cache_entries']))
            for rel,pin_ in desc['packed'].items():
                raw=n6.packed_reader_json(rel,changes[rel])
                self.assertEqual(raw,library if rel==LIBRARY else original[rel])
                self.assertEqual(pin(raw),pin_['expanded'])
                self.assertLess(pin_['transport']['bytes'],pin_['expanded']['bytes'])
                self.assertEqual((root/rel).read_bytes(), original[rel])

    def test_fail_closed_on_raw_download_overlap_and_wrong_pins(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            _,files=self.specimen(root,{'link.html':b'<a href="data/library-index.json?exact=1" download>json</a>'})
            with self.assertRaisesRegex(ValueError,'linked raw JSON'):
                project(root,files,{},set())
            with self.assertRaisesRegex(ValueError,'archived download'):
                project(root,files,{},{REGISTRY})
            files[REGISTRY]['sha256']='0'*64
            with self.assertRaisesRegex(ValueError,'differs from original'):
                project(root,files,{},set())

    def test_refuses_a_noncanonical_input_root(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            _,files=self.specimen(root)
            alias=root/'..'/root.name
            self.assertEqual(alias.resolve(strict=True),root)
            with self.assertRaisesRegex(ValueError,'Out-of-tree fetched index or caller'):
                project(alias,files,{},set())

    def test_n6_rejects_corrupted_index_and_scans_complete_expansion(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            original,files=self.specimen(root)
            updates,_=project(root,files,{},set())
        a=json.loads(updates[REGISTRY])
        for variation in (
            {**a,'sha256':'1'*64},
            {**a,'length':a['length']-7},
            {**a,'unknown_extra':False},
            {**a,'gzip':b64encode(gzip.compress(original[REGISTRY])+gzip.compress(b'')).decode()},
        ):
            with self.assertRaises(ValueError):
                n6.packed_reader_json(REGISTRY,encoded(variation))
        with self.assertRaises(ValueError):
            n6.packed_reader_json('data/records/sample.json',updates[REGISTRY])

    def test_never_replace_a_raw_chemical_overlay_link(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            _,files=self.specimen(root,{'links.html':('<a href="/nanoxtalsyn-site/'+OVERLAY+
                '?download=1">Raw reference overlay</a>').encode()})
            with self.assertRaisesRegex(ValueError,'linked raw JSON'):
                project(root,files,{},set())

    def test_never_pack_build_overlay_if_new_browser_code_fetches_its_raw_url(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            _,files=self.specimen(root,{'worker/nested.js':b"fetch('../assets/chemical-registry/reader-3d-reference-overrides.json')"})
            with self.assertRaisesRegex(ValueError,'browser script references'):
                project(root,files,{},set())

    def test_overlay_requires_its_typed_schema_and_two_input_pins(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve(strict=True)
            malformed=encoded({'schema':OVERLAY_SCHEMA,'entries':{'reference':'example'*1000},
                               'originalRegistrySha256':'A'*64,'originalBindingsSha256':'b'*64})
            _,files=self.specimen(root,{OVERLAY:malformed})
            with self.assertRaisesRegex(ValueError,'checked registry edition'):
                project(root,files,{},set())
            wrapper=encoded({'schema':n6.PACKED_INTERNAL_SCHEMA,'path':OVERLAY,'length':len(malformed),
                'sha256':pin(malformed)['sha256'],'gzip':b64encode(gzip.compress(malformed)).decode()})
            with self.assertRaisesRegex(ValueError,'overlay schema'):
                n6.packed_reader_json(OVERLAY,wrapper)

    def test_guard_finite_illustration_and_no_dynamic_raw_download_rewrite(self):
        for mode in ('new_raw_link','different_digest','misstated_source'):
            with self.subTest(mode=mode), TemporaryDirectory() as where:
                root=Path(where).resolve(strict=True)
                original,files=self.specimen(root)
                registry=json.loads(original[CRYSTAL_REGISTRY])
                finite=json.loads(original[FINITE_PBSE])
                if mode=='new_raw_link':
                    registry['entries'][0]['additionalDownloads']=[{'path':registry['entries'][0]['finiteModelPath']}]
                if mode=='different_digest':
                    registry['entries'][0]['finiteModelSha256']='c'*64
                if mode=='misstated_source':
                    finite['measured_sample_structure']=True
                for path,value in ((CRYSTAL_REGISTRY,registry),(FINITE_PBSE,finite)):
                    body=encoded(value);(root/path).write_bytes(body);files[path]=pin(body)
                with self.assertRaisesRegex(ValueError,'viewer reference|illustration'):
                    project(root,files,{},set())

    def test_typed_model_and_source_bound_proof_keep_raw_and_protected_paths(self):
        model='assets/chemical-registry/models/shared.json'
        linked='assets/chemical-registry/models/raw-download.json'
        protected='assets/chemical-registry/models/protected.json'
        protocol='data/protocol-art-bindings/sample.json'
        record=b'{"source":"constant canonical raw"}'
        values=encoded({'id':'assigned','atoms':[{'x':1,'y':2,'z':3}]*200,
                        'bonds':[],'has3D':True,'allowRotation':True,'coordinateUnits':'angstrom'})
        binding=encoded({'record_id':'sample','source_record_sha256':pin(record)['sha256'],'bindings':[{'scope':'drawn'}]*180})
        with TemporaryDirectory() as where:
            root=Path(where).resolve(strict=True)
            _,files=self.specimen(root,{model:values,linked:values,protected:values,protocol:binding,
                MOLECULE_READER:f"import './{LOADER}';".encode(),
                'external.html':b'<a href="/nanoxtalsyn-site/assets/chemical-registry/models/raw%2Ddownload.json?raw=yes">Raw</a>'})
            changes,table=project(root,files,{},set(),protected={protected})
            self.assertEqual(n6.packed_reader_json(model,changes[model]),values)
            self.assertEqual(n6.packed_reader_json(protocol,changes[protocol]),binding)
            self.assertNotIn(linked,changes); self.assertNotIn(protected,changes)
            self.assertEqual(table['raw_leaf_downloads_preserved'],[linked])
            self.assertEqual(table['checked_query_version'],LEAF_VERSION.decode())
            self.assertEqual((root/linked).read_bytes(),values)
            with self.assertRaises(ValueError):n6.packed_reader_json(linked,changes[model])
            with self.assertRaises(ValueError):n6.packed_reader_json('data/records/sample.json',changes[protocol])
            dirty={**files,'data/records/sample.json':pin(b'changed')}
            changed,_=project(root,dirty,{},set(),protected={protected})
            self.assertNotIn(protocol,changed)

    def test_keep_raw_on_unhandled_dynamic_reader(self):
        with TemporaryDirectory() as where:
            root=Path(where).resolve(strict=True)
            model='assets/chemical-registry/models/raw-only.json'
            protocol='data/protocol-art-bindings/sample.json'
            val=encoded({'id':'unknown','atoms':[{'x':0}]*400,'bonds':[],'has3D':True,
                         'allowRotation':True,'coordinateUnits':'angstrom'})
            _,files=self.specimen(root,{model:val,protocol:encoded({'record_id':'sample',
              'source_record_sha256':pin(b'{"source":"constant canonical raw"}')['sha256'],'bindings':['art']*300}),
              'nested/raw-new-client.mjs':b"fetch(row.model3dPath); fetch('data/protocol-art-bindings/'+rid+'.json');"})
            changes,_=project(root,files,{},set())
            self.assertNotIn(model,changes)
            self.assertNotIn(protocol,changes)


if __name__=='__main__':
    unittest.main()
