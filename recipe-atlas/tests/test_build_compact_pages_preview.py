from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_compact_pages_preview import checked_stock_release, scoped_derivatives
from compact_pages_stage import compact_figure_citations, compact_paper_details
from compact_reader_json_transport import decode


class CheckedPreviewTests(unittest.TestCase):
    def fixture(self,root):
        manifest={'schema_version':'mattersyn-public-release-manifest/1','repo':'mattersyn-site','source_commit':'a'*40,
                  'files':[{'path':'index.html','bytes':1,'sha256':'b'*64}],'file_count':1}
        payload=json.dumps(manifest).encode()
        proof={'schema':'mattersyn-reproducible-release/1','status':'BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL',
               'published':False,'files':manifest['files'],'source_commit':manifest['source_commit'],
               'boundary_manifest_sha256':sha256(payload).hexdigest()}
        result={'schema_version':'mattersyn-public-boundary-report/1','status':'passed','repo':'mattersyn-site','failure_count':0,
                'passed_files':1,'checked_files':1}
        for name,body in [('boundary-manifest',payload),('release-manifest',json.dumps(proof).encode()),
                          ('boundary-report',json.dumps(result).encode())]:
            (root/f'{name}.json').write_bytes(body)
        return proof,result

    def test_requires_real_boundary_receipt_files_and_exact_coverage(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            proof,report=self.fixture(root)
            self.assertEqual(checked_stock_release(root),proof)
            forged={**proof,'files':[{'path':'index.html','bytes':1,'sha256':'c'*64}]}
            (root/'release-manifest.json').write_text(json.dumps(forged),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'boundary does not cover'):
                checked_stock_release(root)
            (root/'boundary-report.json').write_text(json.dumps({**report,'status':'failed'}),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'actual stock boundary'):
                checked_stock_release(root)

    def test_derivatives_resolve_only_within_an_existing_private_staging_root(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            (root/'review').mkdir()
            plan={'families':['paper-reviews'],'derivative_folders':{'paper-reviews':'review'}}
            self.assertEqual(scoped_derivatives(plan,root),{'paper-reviews':root/'review'})
            plan['derivative_folders']['paper-reviews']='../review'
            with self.assertRaisesRegex(ValueError,'Unscoped'):
                scoped_derivatives(plan,root)

    def test_only_exact_runtime_citations_can_be_reversibly_packed(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            route='data/reader/figure-citations/a-.json'
            payload=json.dumps({'schema':'nanoxtalsyn-reader-figure-citations/1',
                                'records':{'a-example':{'title':'Portable attribution '*90}}}).encode()
            (root/route).parent.mkdir(parents=True)
            (root/route).write_bytes(payload)
            measured={'bytes':len(payload),'sha256':sha256(payload).hexdigest()}
            files={route:measured,'data/records/a-example.json':measured}
            changed=compact_figure_citations(root,files)
            self.assertEqual(set(changed),{route})
            self.assertEqual((root/route).read_bytes(),payload)
            self.assertEqual(decode(route,changed[route]),payload)
            with self.assertRaisesRegex(ValueError,'Overlapping'):
                compact_figure_citations(root,files,{route})
            with self.assertRaisesRegex(ValueError,'exact checked runtime citation'):
                compact_figure_citations(root,{route:{**measured,'sha256':'0'*64}})

    def test_exact_paper_detail_keeps_identity_and_excludes_public_downloads(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            target='data/papers/paper-a0.json'
            file=root/target
            file.parent.mkdir(parents=True)
            original=json.dumps({'id':'paper-a0','coverage':{'note':'Fixture coverage. '*90}}).encode()
            file.write_bytes(original)
            meta={'bytes':len(original),'sha256':sha256(original).hexdigest()}
            collection={target:meta,'data/paper-reviews/paper-a0.json':meta}
            result=compact_paper_details(root,collection)
            self.assertEqual(set(result),{target})
            self.assertEqual(decode(target,result[target]),original)
            self.assertEqual(file.read_bytes(),original)
            bad=original.replace(b"paper-a0",b"paper-b0")
            file.write_bytes(bad)
            with self.assertRaisesRegex(ValueError,'source identity'):
                compact_paper_details(root,{target:{'bytes':len(bad),'sha256':sha256(bad).hexdigest()}})
