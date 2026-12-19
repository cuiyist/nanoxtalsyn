from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compact_pages_attachment import bind_attachment, inventory, stock_tree_digest
from compact_pages_cutover_checks import DOWNLOAD_NAMES, PAGE_TYPES, RELEASES, validate_cutover_prerequisites
from pages_mirror_verification import MIRROR, MIRRORS, inventory_digest, verify_mirror_inventory


def pin(raw):
    return {'bytes':len(raw),'sha256':sha256(raw).hexdigest()}


def boundary(rows,repo,source,*,export=False):
    files=[{'path':k,**v,'content_class':'public_release_asset','source_refs':[]} for k,v in sorted(rows.items())]
    digest=sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    manifest={'schema_version':'mattersyn-public-release-manifest/1','repo':repo,'source_commit':source,
              'file_count':len(files),'files':files,'snapshot_sha256':digest}
    if export:
        manifest.update(status='passed',files=[{**r,'source_sha256':r['sha256'],'projection_reason':'unchanged'} for r in files])
    return (manifest,{'schema_version':'mattersyn-public-boundary-report/1','repo':repo,'status':'passed',
                      'checked_files':len(files),'passed_files':len(files),'failure_count':0,'failures':[]})


class CutoverPrerequisitesTest(unittest.TestCase):
    def setUp(self):
        source,site='a'*40,'b'*40
        slots={k:k+'.html' for k in PAGE_TYPES}|{'home':'index.html','record':'records/demo.html'}
        slots['legacy-protocol']='old-method.html'
        main={path:pin(path.encode()) for path in slots.values()}
        mirror_files={'.nojekyll':b'','index.html':b'figures',
                      'assets/paper-reviews/demo/figure-1.webp':b'figure fixture'}
        mirror={path:pin(raw) for path,raw in mirror_files.items()}
        def open_(request,timeout):
            return BytesIO(mirror_files[request.full_url.removeprefix(MIRROR).split('?')[0]])
        anonymous=verify_mirror_inventory(mirror,site_commit=site,source_commit=source,opener=open_)
        assets={name:{**pin(name.encode()),'url':RELEASES+'data-'+source+'/'+name} for name in DOWNLOAD_NAMES}
        self.stage={'source_commit':source,'archive_source':source,'publication_credit':0,'verified_public_or_released':False,
                    'main_inventory':main,'main_candidate_bytes':sum(x['bytes'] for x in main.values()),
                    'main_candidate_files':len(main),'mirror_inventory':mirror,
                    'mirror_candidate_bytes':sum(x['bytes'] for x in mirror.values()),'mirror_candidate_files':len(mirror),
                    'download_assets':assets}
        browser={'source_commit':source,'passed':True,'anonymous':False,'byte_verification_is_separate':True,
            'primary_inventory_sha256':inventory_digest(main),
            'route_checks':[{'device':device,'kind':kind,'route':route,'passed':True,'figure':kind in {'material','paper-review'}}
                            for device in ('desktop','phone') for kind,route in slots.items()]}
        jobs=[{'name':'deploy','run_id':10,'run_attempt':1,'head_sha':site,'id':11,'status':'completed','conclusion':'success',
              'steps':[{'name':'Deploy the validated Pages artifact','status':'completed','conclusion':'success',
                        'started_at':'2026-12-08T18:00:00Z','completed_at':'2026-12-08T18:01:40Z'}]}]
        self.proofs={'main_boundary':boundary(main,'mattersyn-site',source),'mirror_boundary':boundary(mirror,'mattersyn2',source),
                     'browser':browser,'downloads':{'schema':'nanoxtalsyn-pages-download-verification/1','source_commit':source,
                         'passed':True,'anonymous':True,'tag':'data-'+source,'assets':deepcopy(assets)},
                     'mirror_verification':anonymous,'mirror_jobs':jobs,'mirror_run':10,'mirror_attempt':1}

    def test_success_is_not_a_new_publication_receipt(self):
        self.assertNotIn('status',self.proofs['main_boundary'][0])
        proof=validate_cutover_prerequisites(self.stage,**self.proofs)
        self.assertEqual(proof['mirror_timing']['deployment_seconds'],100)
        self.assertTrue(proof['required_normal_primary_publisher_checks_still_apply'])
        self.assertEqual(proof['publication_credit'],0)

    def test_exact_native_manifest_does_not_replace_the_report_verdict(self):
        for change in ('missing_verdict','failed_verdict','hidden_failures','contradictory_manifest'):
            with self.subTest(change=change):
                changed=deepcopy(self.proofs)
                manifest,report=changed['main_boundary']
                if change=='missing_verdict': del report['status']
                elif change=='failed_verdict': report['status']='failed'
                elif change=='hidden_failures': report['failures']=[{'reason_code':'staged_sha256_mismatch'}]
                else: manifest['status']='failed'
                with self.assertRaisesRegex(ValueError,'independent complete boundary'):
                    validate_cutover_prerequisites(self.stage,**changed)

    def test_native_export_snapshot_covers_revalidated_fields_and_exact_bytes(self):
        stage=deepcopy(self.proofs)
        expected=self.stage['main_inventory']; source=self.stage['source_commit']
        stage['main_boundary']=boundary(expected,'mattersyn-site',source,export=True)
        self.assertTrue(validate_cutover_prerequisites(self.stage,**stage)['preview_and_dependencies_passed'])
        for corruption in ('changed_source_hash','changed_revalidated_metadata','changed_payload_bytes'):
            with self.subTest(corruption=corruption):
                broken=deepcopy(stage); manifest,_=broken['main_boundary']; row=manifest['files'][0]
                if corruption=='changed_source_hash': row['source_sha256']='c'*64
                elif corruption=='changed_revalidated_metadata': row['content_class']='not_the_reviewed_class'
                else: row['bytes']+=1
                with self.assertRaisesRegex(ValueError,'Boundary rows|Boundary file hashes'):
                    validate_cutover_prerequisites(self.stage,**broken)

    def test_wrong_boundary_missing_page_and_draft_download_do_not_pass(self):
        for key,error in [('main_boundary','Boundary file hashes'),('browser','Incomplete'),('downloads','exact public downloads')]:
            with self.subTest(key=key):
                changed=deepcopy(self.proofs)
                if key=='main_boundary':
                    changed[key][0]['files'][0]['sha256']='c'*64
                elif key=='browser':
                    changed[key]['route_checks'].pop()
                else:
                    changed[key]['anonymous']=False
                with self.assertRaisesRegex(ValueError,error):
                    validate_cutover_prerequisites(self.stage,**changed)

    def test_a_previous_preview_on_the_same_source_is_not_reused(self):
        changed=deepcopy(self.proofs)
        changed['browser']['primary_inventory_sha256']='c'*64
        with self.assertRaisesRegex(ValueError,'full preview browser check'):
            validate_cutover_prerequisites(self.stage,**changed)

    def test_detached_local_preview_cannot_inherit_matching_release_checks(self):
        changed={**self.stage,'independent_local_runtime_experiment_not_stock_final':True}
        with self.assertRaisesRegex(ValueError,'detached local runtime experiment'):
            validate_cutover_prerequisites(changed,**self.proofs)

    def test_stale_mirror_or_slow_deployment_fails(self):
        changed=deepcopy(self.proofs)
        changed['mirror_verification']['inventory_sha256']='c'*64
        with self.assertRaisesRegex(ValueError,'anonymous byte comparison'):
            validate_cutover_prerequisites(self.stage,**changed)
        changed=deepcopy(self.proofs)
        changed['mirror_jobs'][0]['steps'][0]['completed_at']='2026-12-08T18:05:01Z'
        validate_cutover_prerequisites(self.stage,**changed)
        changed['mirror_jobs'][0]['steps'][0]['completed_at']='2026-12-08T18:10:01Z'
        with self.assertRaisesRegex(ValueError,'took 601 seconds'):
            validate_cutover_prerequisites(self.stage,**changed)

    def test_third_host_requires_own_boundary_bytes_browser_and_timing(self):
        source='a'*40; commit='c'*40
        path='assets/paper-reviews/demo/figure-3.avif'
        files={'.nojekyll':b'','index.html':b'figure mirror',path:b'fixture'}
        rows={k:pin(v) for k,v in files.items()}; host=MIRRORS['mattersyn3']
        stage={**self.stage,'mirror3_inventory':rows,'mirror3_candidate_files':len(rows),
               'mirror3_candidate_bytes':sum(v['bytes'] for v in rows.values())}
        proof=deepcopy(self.proofs)
        with self.assertRaisesRegex(ValueError,'proof for every'):
            validate_cutover_prerequisites(stage,**proof)
        verified=verify_mirror_inventory(rows,site_commit=commit,source_commit=source,mirror_repo='mattersyn3',
            opener=lambda req,timeout: BytesIO(files[req.full_url.removeprefix(host).split('?')[0]]))
        jobs=deepcopy(proof['mirror_jobs']); jobs[0].update(head_sha=commit,run_id=20)
        proof['mirror3']={'boundary':boundary(rows,'mattersyn3',source),'verification':verified,
                          'jobs':jobs,'run':20,'attempt':1}
        browser=proof['browser']; browser['mirror3_inventory_sha256']=inventory_digest(rows)
        with self.assertRaisesRegex(ValueError,'verified mattersyn2 figure'):
            validate_cutover_prerequisites(stage,**proof)
        for row in browser['route_checks']:
            if row['kind']=='material': row['figure_asset']=host+path+'?sha='+rows[path]['sha256']
            if row['kind']=='paper-review':row['figure_asset']=MIRROR+'assets/paper-reviews/demo/figure-1.webp'
        bound=validate_cutover_prerequisites(stage,**proof)
        self.assertEqual(bound['mirror3_commit'],commit)
        self.assertEqual(bound['publication_credit'],0)
        jobs[0]['steps'][0]['completed_at']='2026-12-08T18:05:00Z'
        validate_cutover_prerequisites(stage,**proof)
        jobs[0]['steps'][0]['completed_at']='2026-12-08T18:10:00Z'
        with self.assertRaisesRegex(ValueError,'took 600 seconds'):
            validate_cutover_prerequisites(stage,**proof)

    def stock_attachment(self, temp, extra_stock=None):
        # A Windows runner may give us a drive/temporary-directory alias.
        # Build the fixture under its real path; the publisher must still
        # reject aliased paths rather than resolving an untrusted input.
        root = Path(temp).resolve(strict=True)
        stock, primary = root/'stock', root/'primary'
        final = stock/'project/recipe-atlas/dist'
        for path in self.stage['main_inventory']:
            for root in (final,primary):
                file=root/path
                file.parent.mkdir(parents=True,exist_ok=True)
                file.write_bytes(path.encode())
        for path, raw in (extra_stock or {}).items():
            file = final/path
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes(raw)
        source = self.stage['source_commit']
        rows = inventory(final)
        manifest, report = boundary(rows,'mattersyn-site',source)
        raw = json.dumps(manifest).encode()
        (stock/'boundary-manifest.json').write_bytes(raw)
        (stock/'boundary-report.json').write_bytes(json.dumps(report).encode())
        (stock/'release-manifest.json').write_bytes(json.dumps({**manifest,
            'schema':'mattersyn-reproducible-release/1',
            'status':'BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL','published':False,
            'boundary_manifest_sha256':sha256(raw).hexdigest()}).encode())
        build={'schema':'mattersyn-ci-site-build/1','source_commit':source,'release_id':'demo',
               'candidate_tree_sha256':stock_tree_digest(rows),'final_tree_sha256':stock_tree_digest(rows)}
        return dict(build=build,stock=stock,primary=primary,previous_site='c'*40,
                    stage=self.stage,proofs=self.proofs)

    def test_attachment_binds_checked_local_stock_and_actual_primary_bytes(self):
        with TemporaryDirectory() as d:
            args=self.stock_attachment(d)
            attachment=bind_attachment(**args)
            self.assertEqual(attachment['previous_site_commit'],'c'*40)
            self.assertEqual(attachment['publication_credit'],0)
            self.assertEqual(attachment['stock_build_tree_sha256'],args['build']['final_tree_sha256'])
            (args['primary']/'index.html').write_bytes(b'candidate changed')
            with self.assertRaisesRegex(ValueError,'Pinned primary bytes differ'):
                bind_attachment(**args)

    def test_attachment_rejects_different_stock_even_with_same_source(self):
        with TemporaryDirectory() as d:
            args=self.stock_attachment(d)
            (args['stock']/'project/recipe-atlas/dist/index.html').write_bytes(b'different stock')
            with self.assertRaisesRegex(ValueError,'recorded final tree'):
                bind_attachment(**args)

    def test_attachment_inventory_rejects_noncanonical_directory(self):
        with TemporaryDirectory() as d:
            root = Path(d).resolve(strict=True)
            child = root/'publication'
            child.mkdir()
            (child/'index.html').write_bytes(b'fixture')
            self.assertEqual(set(inventory(child)), {'index.html'})
            # Simulate a resolver returning a different underlying path, even
            # on hosts where creating a real junction requires extra rights.
            with patch.object(Path, 'resolve', return_value=root/'elsewhere'):
                with self.assertRaisesRegex(ValueError, 'real directory'):
                    inventory(child)

    def test_attachment_rejects_missing_html_or_canonical_record(self):
        for path,reason in [('old-page.html','HTML address'),('data/records/demo.json','canonical record')]:
            with self.subTest(path=path), TemporaryDirectory() as d:
                with self.assertRaisesRegex(ValueError,reason):
                    bind_attachment(**self.stock_attachment(d,{path:b'approved stock asset'}))
