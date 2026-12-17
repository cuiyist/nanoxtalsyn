from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pages_release_downloads import TASKS, prepare_downloads, release_download_redirect, verify_anonymous_downloads
from catalog_view import record_download_html, release_download_urls
from record_export import write_export
from build_reader_shards import CHEMICAL_SCHEMA, encoded, shards
from compact_pages_data import compact_content
from compact_pages_stage import links_for_page, stage_projection


class ReleaseDownloadsTest(unittest.TestCase):
    def fixture(self, root):
        dist = root/'dist'
        data = dist/'data'
        data.mkdir(parents=True)
        write_export(data,[{'record_id':'a'},{'record_id':'b'}],max_part_bytes=30)
        reader = {'records':{'a':{'figures':[], 'scopeLabel':'one','method_label':'Heat-up'},'b':{}},
                  'materials':{'mat':{'record_ids':['a']}},'figures_by_source':{'source':[]}}
        (data/'reader-presentation.json').write_text(json.dumps(reader),encoding='utf-8')
        for name,raw in shards(reader).items():
            target = data/'reader'/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(raw)
        (data/'exports').mkdir()
        for name in TASKS:
            (data/'exports'/f'{name}.jsonl').write_bytes(b'')
        (data/'reader-collection.json').write_bytes(b'{"pairs":[{"record_id":"a"}]}')
        (data/'synthesis-structure-pairs.json').write_bytes(b'{}')
        (data/'dataset-manifest.json').write_bytes(b'{"record_count":2}')
        (data/'validation-report.json').write_bytes(b'{"records":2}')
        (data/'records').mkdir()
        (data/'records/a.json').write_bytes(b'{"record_id":"a","canonical_value":5}')
        (dist/'dataset.html').write_bytes(b'<p>Data</p>')
        (dist/'legacy-download-index.mjs').write_bytes(b'export default Object.freeze({});\n')
        registry = dist/'assets/chemical-registry/registry.json'
        registry.parent.mkdir(parents=True)
        shared_entry = {'id':'solvent','caption':'A source-linked entry with a long detailed label. '*20}
        registry.write_bytes(encoded({'entries':[shared_entry]}))
        chemical = data/'reader/chemicals/a.json'
        chemical.parent.mkdir()
        chemical.write_bytes(encoded({'schema':CHEMICAL_SCHEMA,'registry':{'entries':[shared_entry]}}))
        (dist/'index.html').write_bytes(b'<p>Reader</p>')
        rows = [{'path':p.relative_to(dist).as_posix(),'bytes':p.stat().st_size,
                 'sha256':sha256(p.read_bytes()).hexdigest()} for p in dist.rglob('*') if p.is_file()]
        proof = {'schema':'mattersyn-reproducible-release/1',
                 'status':'BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL','published':False,
                 'source_commit':'a'*40,'boundary_manifest_sha256':'b'*64,'files':rows}
        return dist,proof

    def test_exact_round_trip_no_extra_pages_and_deterministic_zip(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist,proof = self.fixture(root)
            with patch('zipfile.sys.platform','win32'):
                a = prepare_downloads(dist,proof,root/'one')
            with patch('zipfile.sys.platform','linux'):
                b = prepare_downloads(dist,proof,root/'two')
            self.assertEqual(a,b)
            self.assertEqual(a['record_count'],2)
            self.assertEqual(a['reader_counts']['records'],2)
            self.assertFalse(a['upload_performed'])
            view = {'pages_downloads':a}
            self.assertIn(a['assets']['synthesis-records.zip']['url'],record_download_html(view))
            self.assertNotIn('data/records.jsonl',record_download_html(view))
            for name,row in a['assets'].items():
                self.assertIn('/releases/download/data-'+'a'*40+'/',row['url'])
                with ZipFile(root/'one'/name) as archive:
                    self.assertEqual(set(archive.namelist()),set(row['members']))
                    self.assertNotIn('index.html',archive.namelist())
                    for member in archive.namelist():
                        self.assertEqual(archive.getinfo(member).create_system,3)
                        self.assertEqual(archive.getinfo(member).compress_type,ZIP_STORED)
                        self.assertEqual(archive.read(member),(dist/member).read_bytes())
            a['assets']['synthesis-records.zip']['url']='https://example.invalid/outside.zip'
            with self.assertRaisesRegex(ValueError,'Unbound NanoXtalSyn download attachment'):
                release_download_urls(view)

    def test_tampering_and_candidate_rejected(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist,proof = self.fixture(root)
            with self.assertRaisesRegex(ValueError,'checked final'):
                prepare_downloads(dist,{**proof,'status':'UNAPPROVED'},root/'candidate')
            (dist/'data/reader-collection.json').write_bytes(b'{"unbound":true}')
            with self.assertRaisesRegex(ValueError,'not in the exact checked build'):
                prepare_downloads(dist,proof,root/'modified')

    def test_public_download_comparison_requires_exact_bytes_on_the_expected_host(self):
        class Attachment(BytesIO):
            status=200
            def geturl(self):
                return 'https://release-assets.githubusercontent.com/example'
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist,proof = self.fixture(root)
            archive = root/'archives'
            index = prepare_downloads(dist,proof,archive)
            def open_good(request,timeout):
                self.assertIsNone(request.get_header('Authorization'))
                self.assertIsNone(request.get_header('Cookie'))
                self.assertEqual(timeout,90)
                return Attachment((archive/request.full_url.split('/')[-1]).read_bytes())
            receipt = verify_anonymous_downloads(index,open_good)
            self.assertEqual(set(receipt['assets']),set(index['assets']))
            self.assertTrue(receipt['anonymous'])
            with self.assertRaisesRegex(ValueError,'bytes differ'):
                verify_anonymous_downloads(index,lambda *_args,**_kw:Attachment(b'truncated'))
            self.assertFalse(release_download_redirect('https://attacker.invalid/x'))
            self.assertFalse(release_download_redirect('http://release-assets.githubusercontent.com/x'))
            self.assertFalse(release_download_redirect('https://user@release-assets.githubusercontent.com/x'))

    def test_alternate_pages_projection_retains_exact_scoped_and_canonical_data(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist,proof = self.fixture(root)
            downloads = prepare_downloads(dist,proof,root/'archives')
            def render(report, manifest, pairs):
                self.assertEqual(manifest['record_count'],2)
                self.assertEqual(pairs,[{'record_id':'a'}])
                return '<main>'+' '.join(release_download_urls(report).values())+'</main>'
            updates, omit, report = compact_content(dist,proof,downloads,render)
            self.assertIn('data/reader-collection.json',omit)
            self.assertIn(b'data/reader-collection.json',updates['legacy-download-index.mjs'])
            self.assertNotIn(b'data/reader-presentation.json',updates['legacy-download-index.mjs'])
            self.assertNotIn('data/records/a.json',omit|updates.keys())
            self.assertNotIn('data/reader/records/a.json',omit|updates.keys())
            self.assertEqual(json.loads(updates['data/reader-presentation.json'])['materials'],{'mat':{'record_ids':['a']}})
            self.assertEqual(json.loads(updates['data/reader/chemicals/a.json'])['entry_refs']['shared'],['solvent'])
            self.assertEqual((dist/'data/records/a.json').read_bytes(),b'{"record_id":"a","canonical_value":5}')
            self.assertTrue(report['requires_fresh_compact_boundary_and_browser_check'])

    def test_two_origin_stage_retains_pages_records_citation_labels_and_active_links(self):
        self.check_stage_preserves_routes('mirror','.webp',
            bytes.fromhex('524946461a000000574542505650384c0e0000002f000000000710fd8ffe07000000'))

    def test_third_origin_stage_materializes_checked_avif_bytes(self):
        self.check_stage_preserves_routes('mirror3','.avif',b'\x00\x00\x00\x18ftypavif\x00\x00\x00\x00avifmif1')

    def test_recovery_requires_the_actual_generated_reader_bucket_on_primary(self):
        self.check_stage_preserves_routes('mirror3','.avif',
            b'\x00\x00\x00\x18ftypavif\x00\x00\x00\x00avifmif1', recover=True)

    def check_stage_preserves_routes(self, host, extension, new, *, recover=False):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist,proof = self.fixture(root)
            original = 'assets/paper-reviews/paper/figure-2.png'
            target = original.removesuffix('.png')+extension
            canonical = (dist/'data/records/a.json').read_bytes()
            body = b'<figure><img src="../'+original.encode()+b'?sha=old#panel"><figcaption>Exactly this authorship and DOI</figcaption></figure>'
            snapshot = {'source_commit':proof['source_commit'],
                        'manifest_sha256':sha256((dist/'data/dataset-manifest.json').read_bytes()).hexdigest()}
            updates = {original:b'original image marker','figure-delivery-index.mjs':b'export default Object.freeze({});\n',
                       'records/a.html':body,'data/release-snapshot.json':json.dumps(snapshot).encode()}
            if recover:
                from compact_reader_record_blocks import ref
                from compact_internal_indexes import ENTRY, LOADER
                static = Path(__file__).resolve().parents[1]/'static'
                updates.update({k:(static/k).read_bytes() for k in sorted(ENTRY | {LOADER})})
                block = [{'large':'repeatable background ' * 200}]
                for i in range(5):
                    updates[f'data/reader/records/paper-{i}.json'] = encoded(
                        {'source_id':str(i),'general_background':block})
                bucket = 'data/reader/records/_shared-blocks-' + ref(encoded(block))[0] + '.json'
                self.assertFalse((dist/bucket).exists())
            for key,raw in updates.items():
                p = dist/key
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(raw)
                proof['files'].append({'path':key,'bytes':len(raw),'sha256':sha256(raw).hexdigest()})
            derivative = root/'derivatives'/target
            derivative.parent.mkdir(parents=True)
            derivative.write_bytes(new)
            row = {'current_site_path':original,'derivative_path':target,'host':host,
                   'private_original_sha256':sha256(updates[original]).hexdigest(),'old_bytes':len(updates[original]),
                   'derivative_bytes':len(new),'derivative_sha256':sha256(new).hexdigest()}
            downloads = prepare_downloads(dist,proof,root/'archives')
            def render(report,*_):
                return '<main>'+' '.join(release_download_urls(report).values())+'</main>'
            spec = {'assets':[row],'families':{'paper-reviews'}}
            if recover:
                spec['required_reverification_paths'] = ['records/a.html',bucket]
            result = stage_projection(dist,proof,spec,
                       {'paper-reviews':root/'derivatives'},downloads,render,root/'candidate')
            main,mirror = root/'candidate/main',root/'candidate'/host
            if recover:
                raw = (main/bucket).read_bytes()
                from compact_reader_record_blocks import BUCKET_TRANSPORT
                self.assertEqual(json.loads(raw)['schema'],BUCKET_TRANSPORT)
                self.assertEqual(result['main_inventory'][bucket],
                                 {'bytes':len(raw),'sha256':sha256(raw).hexdigest()})
                self.assertNotIn(bucket,result['mirror_inventory'])
                self.assertNotIn(bucket,result['mirror3_inventory'])
                absent = bucket[:-6] + ('1' if bucket[-6]=='0' else '0') + '.json'
                for i, (missing,reason) in enumerate([
                        (absent,'Unknown mandatory recovery path'),
                        (original,'Complete normal anonymous reverification')]):
                    bad = dict(spec,required_reverification_paths=[bucket,missing])
                    out = root/f'bad-{i}'
                    with self.assertRaisesRegex(ValueError,reason):
                        stage_projection(dist,proof,bad,{'paper-reviews':root/'derivatives'},
                                         downloads,render,out)
                    self.assertFalse(out.exists())
            after = (main/'records/a.html').read_bytes()
            self.assertEqual(result['links_relocated_in_html'],[original])
            suffix=b'3' if host=='mirror3' else b'2'
            self.assertIn(b'https://cuiyist.github.io/nanoxtalsyn'+suffix+b'/'+target.encode()+b'?sha=',after)
            self.assertIn(b'#panel"><figcaption>Exactly this authorship and DOI',after)
            self.assertEqual((mirror/target).read_bytes(),new)
            self.assertEqual(result[host+'_inventory'][target],
                             {'bytes':len(new),'sha256':sha256(new).hexdigest()})
            self.assertEqual((main/'data/records/a.json').read_bytes(),canonical)
            self.assertEqual((dist/'records/a.html').read_bytes(),body)
            self.assertFalse((main/original).exists())
            self.assertFalse(result['verified_public_or_released'])
            with self.assertRaisesRegex(ValueError,'Complete normal anonymous reverification'):
                stage_projection(dist,proof,{'assets':[row],'families':{'paper-reviews'},
                    'required_reverification_paths':['data/reader-collection.json']},
                    {'paper-reviews':root/'derivatives'},downloads,render,root/'unsafe-candidate')
            self.assertFalse((root/'unsafe-candidate').exists())

    def test_html_does_not_remap_unlisted_or_external_links(self):
        data = b'<a href="https://example.org/assets/paper-reviews/paper/figure.png">source</a><img src="../assets/unknown.png">'
        actual,links = links_for_page(data,'records/a.html',{
            'assets/paper-reviews/paper/figure.png':('mirror','assets/paper-reviews/paper/figure.webp','a'*64)})
        self.assertEqual((actual,links),(data,[]))


if __name__=='__main__':
    unittest.main()
