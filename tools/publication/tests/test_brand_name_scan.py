"""Small offline fixtures only; no canonical corpus, browser, or network."""
import argparse
from base64 import b64encode
from gzip import compress
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
import urllib.parse

MODULE = Path(__file__).resolve().parents[2] / 'ci/brand_name_scan.py'
spec = importlib.util.spec_from_file_location('brand_name_scan', MODULE)
n = importlib.util.module_from_spec(spec); spec.loader.exec_module(n)
SOURCE = 'a' * 40
SITE = 'b' * 40


def identifiers():
    return {'schema': 'NanoXtalSyn-N4-exact-identifier-pins/1', 'as_of': n.AS_OF,
            'schema_tokens': ['mattersyn-silver/0.1/reader-catalog'],
            'env_tokens': ['MATTERSYN_SOURCE_ROOT'], 'global_tokens': ['__mattersynChemicalRegistry'],
            'technical_folder_tokens': ['tools/mattersyn-release', 'mattersyn-paper-to-site'],
            'schema_URIs': ['https://mattersyn-recipe-atlas.cuiy781513.chatgpt.site/data/record.schema.json'],
            'artifact_prefixes': ['mattersyn-protocol-scenes-'],
            'repo_labels': ['mattersyn', 'mattersyn-site', 'mattersyn2'], 'dated_history_sections': []}


def row(path, raw):
    return {'path': path, 'bytes': len(raw), 'sha256': n.digest(raw), 'decision': 'allow', 'review_status': 'approved'}


class BrandScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ids = identifiers()
        self.blueprint = {'schema': 'mattersyn-build-input-blueprint/1', 'input_files': []}

    def put(self, path, raw):
        file = self.root / path; file.parent.mkdir(parents=True, exist_ok=True); file.write_bytes(raw)
        return row(path, raw)

    def manifest(self, rows, phase='candidate'):
        return {'schema': 'mattersyn-unapproved-build-candidate/1',
                'schema_version': 'mattersyn-public-release-allowlist/1', 'repo': 'mattersyn-site',
                'source_commit': SOURCE, 'release_id': 'site-' + SOURCE[:12], 'files': rows}

    def classify(self, text, path='index.html', records=None):
        return n.classify(path, text.encode(), records or {}, self.ids, n.technical_tokens(self.ids, set()))

    def packed(self, body, record='fixture-a'):
        value=b64encode(compress(body,mtime=0))
        return (b'<html><script type="application/octet-stream" id="record-sections-data" data-record="' +
                record.encode('ascii') + b'" data-sha256="' + n.digest(body).encode('ascii') +
                b'" data-length="' + str(len(body)).encode('ascii') + b'">' + value + b'</script>' +
                b'<script type="module" src="../record-section-pilot.mjs"></script></html>')

    def test_record_section_transport_scans_the_actual_restored_markup(self):
        key='records/fixture-a.html'
        body=b'<section id="precursors">NanoXtalSyn</section>'
        raw=self.packed(body)
        self.assertEqual(n.packed_record_markup(key,raw),body)
        report=n.scan(self.root,self.manifest([self.put(key,raw)]),self.blueprint,self.ids,'candidate',SOURCE)
        self.assertTrue(report['passed'])
        self.assertEqual(report['expanded_record_sections_scanned'],1)
        old=b'<section id="precursors">MatterSyn</section>'
        wrapped=self.packed(old)
        self.assertNotIn(b'MatterSyn',wrapped)
        report=n.scan(self.root,self.manifest([self.put(key,wrapped)]),self.blueprint,self.ids,'candidate',SOURCE)
        self.assertFalse(report['passed'])
        self.assertEqual(report['occurrences']['anything_else'],1)
        sample=report['evidence_samples_no_source_text']['anything_else'][0]
        self.assertEqual(sample['representation'],'expanded_record_sections')

    def test_other_path_missing_loader_and_wrong_length_fail_closed(self):
        body=b'<section id="precursors">NanoXtalSyn</section>'
        raw=self.packed(body)
        for key,data,message in [
            ('records/another.html',raw,'path or size'),
            ('records/fixture-a.html',raw.replace(b'record-section-pilot.mjs',b'other.mjs'),'exact authored loader'),
            ('records/fixture-a.html',raw.replace(f'data-length="{len(body)}"'.encode(),
                                                  f'data-length="{len(body)-1}"'.encode()),'one gzip payload'),
        ]:
            with self.subTest(reason=message),self.assertRaisesRegex(ValueError,message):
                n.packed_record_markup(key,data)

    def test_scoped_reader_transport_scans_restored_json_in_both_modes(self):
        key='data/reader/records/a.json'
        body=json.dumps({'label':'MatterSyn','unrelated':['keeps identity']*30}).encode()
        wrapper={'schema':n.PACKED_READER_SCHEMA,'path':key,'length':len(body),'sha256':n.digest(body),
                 'gzip':b64encode(compress(body,mtime=0)).decode('ascii')}
        raw=json.dumps(wrapper).encode()
        self.assertEqual(n.packed_reader_json(key,raw),body)
        self.assertNotIn(b'MatterSyn',raw)
        candidate=self.manifest([self.put(key,raw)])
        for mode in ('candidate','published'):
            result=n.scan(self.root,candidate,self.blueprint,self.ids,mode,SOURCE,
                          fetch=lambda _url,_size:raw)
            self.assertFalse(result['passed'])
            self.assertEqual(result['expanded_reader_json_scanned'],1)
            self.assertEqual(result['occurrences']['anything_else'],1)
            self.assertEqual(result['evidence_samples_no_source_text']['anything_else'][0]['representation'],
                             'expanded_reader_json')
        for overrides in ({'sha256':'0'*64},{'length':len(body)-1},{'path':'data/reader/records/b.json'},
                          {'gzip':b64encode(compress(body,mtime=0)+compress(b'{}',mtime=0)).decode('ascii')}):
            with self.subTest(overrides=overrides),self.assertRaises(ValueError):
                n.packed_reader_json(key,json.dumps({**wrapper,**overrides}).encode())
        with self.assertRaises(ValueError):
            n.packed_reader_json('data/records/a.json',raw)

    def test_scoped_published_only_fetches_exact_text_in_scope_and_full_modes_still_scan(self):
        raw = b'<p>NanoXtalSyn</p>'
        collection = self.manifest([self.put('changed.html',raw),self.put('recovery.html',raw),
                                    self.put('unrelated.html',b'<h1>MatterSyn</h1>'),
                                    self.put('image.png',b'not a text file')])
        seen = []
        def fetch(url, expected):
            name=urllib.parse.urlsplit(url).path.rsplit('/',1)[-1]
            seen.append(name)
            return (self.root/name).read_bytes()
        scope=['changed.html','image.png','recovery.html']
        scoped=n.scan(self.root,collection,self.blueprint,self.ids,'published',SOURCE,fetch=fetch,
                      workers=1,changed_paths=scope)
        self.assertTrue(scoped['passed'])
        self.assertEqual(scoped['scope'],'changed_plus_recovery')
        self.assertEqual(scoped['requested_paths'],scope)
        self.assertEqual(seen,['changed.html','recovery.html'])
        self.assertEqual(scoped['excluded_binary_or_nontext_files_by_suffix'],{'.png':1})
        self.assertFalse(n.scan(self.root,collection,self.blueprint,self.ids,'published',SOURCE,fetch=fetch)['passed'])
        self.assertFalse(n.scan(self.root,collection,self.blueprint,self.ids,'candidate',SOURCE)['passed'])
        with self.assertRaisesRegex(ValueError,'Candidate inventory must remain complete'):
            n.scan(self.root,collection,self.blueprint,self.ids,'candidate',SOURCE,changed_paths=scope)

    def test_changed_and_recovery_scope_requires_native_byte_proof_and_exact_binding(self):
        def write(name,doc):
            path=self.root/name;path.write_bytes(n.encoded(doc));return path
        recovered=write('carried.json',{'required_paths':['old.html']})
        binding=n.pin(recovered)
        s={'files_added':['new.html','.release-control/site-allowlist.json'],'files_changed':['new.png'],
           'live_reverification_scope':binding}
        stage=write('stage.json',s)
        l={'checked_changed_files':['new.html','new.png','old.html'],
           'reverification_scope':{'receipt_sha256':binding['sha256'],'failed_required_paths':[],
                                    'required_files':1,'checked_required_files':1}}
        live=write('live.json',l)
        args=argparse.Namespace(phase='published',stage_receipt=stage,live_receipt=live,recovery_receipt=recovered)
        manifest={'files':[{'path':p} for p in ('old.html','new.html','new.png','other.html')]}
        self.assertEqual(n.release_paths(args,manifest),['new.html','new.png','old.html'])
        write('live.json',{**l,'checked_changed_files':['new.html','new.png']})
        with self.assertRaisesRegex(ValueError,'ordinary exact-byte scope'):n.release_paths(args,manifest)
        write('live.json',l)
        write('stage.json',{**s,'files_changed':['no-manifest.html']})
        with self.assertRaisesRegex(ValueError,'missing from the published allowlist'):n.release_paths(args,manifest)
        write('stage.json',s)
        recovered.write_bytes(recovered.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'Recovery scope binding mismatch'):n.release_paths(args,manifest)

    def test_exact_identifiers_policy_labels_and_visible_prose_are_separate(self):
        text = '__mattersynChemicalRegistry MATTERSYN_SOURCE_ROOT "mattersyn-silver/0.1/reader-catalog" --repo mattersyn-site <title>MatterSyn</title> MatterSyn-authored'
        counts, _ = self.classify(text)
        self.assertEqual(counts, {'N4_identifiers': 4, 'anything_else': 2})
        self.assertEqual(self.classify('mattersyn-silver/0.1/reader-catalog/unknown')[0], {'anything_else': 1})

    def test_exact_internal_html_markers_preserved_but_visible_brand_still_fails(self):
        self.ids['internal_marker_tokens'] = ['mattersyn-generated-references:start', 'mattersyn-generated-references:end']
        text = '<!-- mattersyn-generated-references:start -->\n<!-- mattersyn-generated-references:end -->\n<h1>MatterSyn</h1>'
        self.assertEqual(self.classify(text)[0], {'N4_identifiers': 2, 'anything_else': 1})
        self.assertEqual(self.classify('mattersyn-generated-references:start:unknown')[0], {'anything_else': 1})

    def test_old_current_urls_fail_even_when_filename_matches(self):
        text = 'https://cuiyist.github.io/mattersyn-site/index.html https://github.com/cuiyist/mattersyn2'
        counts, evidence = self.classify(text)
        self.assertEqual(counts, {'anything_else': 2})
        self.assertTrue(all(x['proof'] == 'current_old_repository_or_Pages_URL' for x in evidence))

    def test_allowed_schema_uri_but_descriptive_title_is_not_identifier(self):
        text = self.ids['schema_URIs'][0] + ' MatterSyn source-linked synthesis record'
        self.assertEqual(self.classify(text)[0], {'N4_identifiers': 1, 'anything_else': 1})

    def test_record_requires_exact_source_bytes_and_hash(self):
        raw = b'{"record_id":"r","review_scope":"MatterSyn original"}\n'
        records = {'data/records/r.json': row('ignored', raw)}
        self.assertEqual(n.classify('data/records/r.json', raw, records, self.ids, ())[0], {'record_bytes': 1})
        self.assertEqual(n.classify('data/records/r.json', raw + b' ', records, self.ids, ())[0], {'anything_else': 1})

    def test_dated_history_requires_unchanged_exact_section_and_pre_owner_date(self):
        text = '# Log\n## 2026-11-08\nMatterSyn historical title\n## 2026-11-09\nMatterSyn current\n'
        section = '## 2026-11-08\nMatterSyn historical title\n'
        self.ids['dated_history_sections'] = [{'path': 'README.md', 'date': '2026-11-08', 'section_LF_sha256': n.digest(section.encode())}]
        self.assertEqual(self.classify(text, 'README.md')[0], {'dated_history': 1, 'anything_else': 1})
        self.assertEqual(self.classify(text.replace('historical title', 'modified'), 'README.md')[0], {'anything_else': 2})

    def test_record_jsonl_and_training_field_proof(self):
        original = {'record_id': 'r', 'materials': [{'note': 'MatterSyn old record field'}]}
        raw = n.encoded(original); record = self.put('data/records/r.json', raw)
        self.blueprint['input_files'] = [{**record, 'path': 'recipe-atlas/data/records/r.json'}]
        load = n.record_loader(self.root, n.record_pins(self.blueprint), {record['path']: record})
        aggregate = json.dumps(original).encode()
        counts, proof = n.classify('data/records.jsonl', aggregate, {}, self.ids, (), load)
        self.assertEqual(counts, {'record_bytes': 1}); self.assertEqual(proof[0]['proof']['basis'], 'exact_record_object_in_JSONL')
        self.assertEqual(n.classify('data/records.part0001.jsonl', aggregate, {}, self.ids, (), load)[0], {'record_bytes': 1})
        self.assertEqual(n.classify('data/records.part-any.jsonl', aggregate, {}, self.ids, (), load)[0], {'anything_else': 1})
        with self.assertRaisesRegex(ValueError, 'differs from pinned'):
            n.classify('data/records.part0001.jsonl', json.dumps({**original, 'new': 'field'}).encode(), {}, self.ids, (), load)
        export = {'record_id': 'r', 'task': 'partial_protocol', 'record_sha256': n.semantic_digest(original), 'input': {}, 'output': {'materials': original['materials']}, 'provenance': []}
        counts, proof = n.classify('data/exports/partial_protocol.jsonl', json.dumps(export).encode(), {}, self.ids, (), load)
        self.assertEqual(counts, {'record_bytes': 1}); self.assertEqual(proof[0]['proof']['Source_field'], '/materials/0/note')
        export['output']['materials'] = [{'note': 'MatterSyn newly invented field'}]
        self.assertEqual(n.classify('data/exports/partial_protocol.jsonl', json.dumps(export).encode(), {}, self.ids, (), load)[0], {'anything_else': 1})
        export['record_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'digest shape'): n.classify('data/exports/partial_protocol.jsonl', json.dumps(export).encode(), {}, self.ids, (), load)

    def test_export_never_uses_record_id_without_exact_source_and_site_pins(self):
        raw = n.encoded({'record_id': 'r', 'note': 'MatterSyn'})
        record = self.put('data/records/r.json', raw)
        records = {'data/records/r.json': {**record, 'sha256': '0' * 64}}
        load = n.record_loader(self.root, records, {record['path']: record})
        with self.assertRaisesRegex(ValueError, 'Source/Site pin'): n.classify('data/records.jsonl', json.dumps(json.loads(raw)).encode(), {}, self.ids, (), load)
        self.assertEqual(n.classify('data/arbitrary.json', raw, {}, self.ids, (), load)[0], {'anything_else': 1})

    def test_every_served_text_type_is_selected_but_unlisted_controls_are_not(self):
        rows = [self.put('data/x.' + ext, b'neutral') for ext in ('jsonl', 'csv', 'xyz', 'sdf', 'cif')]
        rows += [self.put('index.html', b'NanoXtalSyn'), self.put('logo.png', b'\x89PNG\0')]
        self.put('.release-control/private.json', b'MatterSyn unlisted')
        result = n.scan(self.root, self.manifest(rows), self.blueprint, self.ids, 'candidate', SOURCE)
        self.assertTrue(result['passed']); self.assertEqual(result['selected_text_file_count'], 6)
        self.assertEqual(result['selected_files_by_kind'], {'data': 5, 'page': 1})
        self.assertEqual(result['excluded_binary_or_nontext_files_by_suffix'], {'.png': 1})
        rows.append(row('.release-control/private.json', b'MatterSyn unlisted'))
        self.assertFalse(n.scan(self.root, self.manifest(rows), self.blueprint, self.ids, 'candidate', SOURCE)['passed'])

    def test_candidate_source_duplicate_and_hash_tamper_fail(self):
        rows = [self.put('index.html', b'NanoXtalSyn')]
        wrong = self.manifest(rows); wrong['source_commit'] = SITE
        with self.assertRaisesRegex(ValueError, 'Manifest Source'): n.scan(self.root, wrong, self.blueprint, self.ids, 'candidate', SOURCE)
        with self.assertRaisesRegex(ValueError, 'Duplicate'): n.inventory(self.root, self.manifest(rows * 2), 'candidate')
        (self.root / 'index.html').write_bytes(b'changed')
        result = n.scan(self.root, self.manifest(rows), self.blueprint, self.ids, 'candidate', SOURCE)
        self.assertEqual(result['failure_count'], 1); self.assertFalse(result['passed'])

    def test_published_fetches_each_selected_url_anonymously_and_keeps_recovery(self):
        bodies = {'index.html': b'NanoXtalSyn', 'data/a.csv': b'neutral'}
        rows = [self.put(path, raw) for path, raw in bodies.items()]; calls = []; sleeps = []
        def fetch(url, expected):
            calls.append(url)
            self.assertTrue(url.startswith(n.NEW_BASE)); self.assertIn('?n_source=' + SOURCE, url)
            if len(calls) == 1: raise urllib.error.HTTPError(url, 503, 'unavailable', {}, None)
            path = url.split(n.NEW_BASE, 1)[1].split('?', 1)[0]
            return bodies[path]
        result = n.scan(self.root, self.manifest(rows), self.blueprint, self.ids, 'published', SOURCE, fetch, sleeps.append, workers=1)
        self.assertTrue(result['passed']); self.assertTrue(result['all_selected_HTTP_verified'])
        self.assertEqual(result['anonymous_HTTP_verified_files'], 2); self.assertEqual(len(calls), 3)
        self.assertEqual(result['transport_attempt_records'][0]['attempt_failures'][0]['http_status'], 503)

    def test_404_and_successful_wrong_hash_never_retry(self):
        item = row('x.json', b'exact')
        for mode in ('404', 'hash'):
            calls = []
            def fetch(url, expected):
                calls.append(url)
                if mode == '404': raise urllib.error.HTTPError(url, 404, 'not found', {}, None)
                return b'wrong'
            raw, receipt = n.read_live(item, SOURCE, fetch, lambda _: self.fail('No sleep/retry'))
            self.assertIsNone(raw); self.assertEqual(len(calls), 1); self.assertFalse(receipt['attempt_failures'][0]['retryable'])

    def test_transient_bound_and_failures_are_preserved(self):
        calls = []; sleeps = []
        def fetch(url, expected): calls.append(url); raise TimeoutError()
        raw, receipt = n.read_live(row('a.json', b'a'), SOURCE, fetch, sleeps.append)
        self.assertIsNone(raw); self.assertEqual(len(calls), 3); self.assertEqual(sleeps, [1, 2])
        self.assertEqual(len(receipt['attempt_failures']), 3)

    def test_published_binding_requires_actual_matching_receipts(self):
        manifest = self.manifest([])
        files = {
            'build_receipt': {'source_commit': SOURCE, 'release_id': manifest['release_id'], 'candidate_tree_sha256': 'c' * 64, 'final_tree_sha256': 'c' * 64},
            'stage_receipt': {'source_commit': SOURCE, 'release_id': manifest['release_id'], 'site_base_commit': 'd' * 40, 'preview_tree_sha256': 'e' * 64},
            'push_receipt': {'source_commit': SOURCE, 'site_base_commit': 'd' * 40, 'site_commit': SITE, 'pushed': True},
            'live_receipt': {'source_commit': SOURCE, 'passed': True, 'anonymous': True, 'site_url': n.NEW_BASE, 'pages_runs': [[123, 'success']]}}
        manifest_path = self.root / 'manifest.json'; manifest_path.write_bytes(n.encoded(manifest))
        files['build_receipt']['allowlist_sha256'] = n.pin(manifest_path)['sha256']
        args = argparse.Namespace(source_commit=SOURCE, site_commit=SITE, manifest=manifest_path)
        for key, value in files.items():
            path = self.root / (key + '.json'); path.write_bytes(n.encoded(value)); setattr(args, key, path)
        self.assertEqual(len(n.published_binding(args, manifest)), 4)
        files['live_receipt']['mismatched_files'] = ['x']; args.live_receipt.write_bytes(n.encoded(files['live_receipt']))
        with self.assertRaisesRegex(ValueError, 'anonymous'): n.published_binding(args, manifest)

    def test_default_inert_and_full_scan_only_in_ci(self):
        result = subprocess.run([sys.executable, '-B', str(MODULE)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0); self.assertEqual(result.stdout.strip(), 'DEFAULT_INERT_NO_SCAN_NETWORK_OR_FILES')
        import os
        environment = {**os.environ, 'GITHUB_ACTIONS': 'false'}
        result = subprocess.run([sys.executable, '-B', str(MODULE), '--scan'], env=environment, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0); self.assertIn('GitHub CI/publisher only', result.stderr)



    def test_mixed_export_record_identifier_url_and_prose_priority(self):
        original = {'record_id': 'r', 'note': 'MatterSyn exact field', 'source_schema': 'mattersyn-reader-chemicals/1'}
        canonical = n.encoded(original); record = self.put('data/records/r.json', canonical)
        self.blueprint['input_files'] = [{**record, 'path': 'recipe-atlas/data/records/r.json'}]
        load = n.record_loader(self.root, n.record_pins(self.blueprint), {record['path']: record})
        export = {'record_id': 'r', 'task': 'partial_protocol', 'record_sha256': n.semantic_digest(original),
                  'input': {}, 'output': {'note': original['note'], 'schema': original['source_schema'],
                      'global': '__mattersynChemicalRegistry', 'caption': 'MatterSyn current',
                      'link': 'https://cuiyist.github.io/mattersyn-site/'}, 'provenance': []}
        text = '{"note":"neutral \u03bc"}\r\n' + json.dumps(export, ensure_ascii=False) + '\n'
        counts, evidence = n.classify('data/exports/partial_protocol.jsonl', text.encode(), {}, self.ids,
                                     n.technical_tokens(self.ids, set()), load)
        self.assertEqual(counts, {'record_bytes': 2, 'N4_identifiers': 1, 'anything_else': 2})
        self.assertEqual([x['category'] for x in evidence], ['record_bytes', 'record_bytes', 'N4_identifiers', 'anything_else', 'anything_else'])
        self.assertEqual(evidence[0]['proof']['Source_field'], '/note')
        self.assertEqual(evidence[-1]['proof'], 'current_old_repository_or_Pages_URL')
        self.assertTrue(all(x['line'] == 2 for x in evidence))

    def test_all_record_export_proofs_skip_body_tokens_but_keep_validation(self):
        original = {'record_id': 'r', 'note': 'MatterSyn', 'url': 'https://cuiyist.github.io/mattersyn-site/',
                    'schema': 'mattersyn-reader-chemicals/1'}
        raw = json.dumps(original).encode(); source = {'bytes': len(raw), 'sha256': n.digest(raw)}
        load = lambda rid: (original, source)
        native = n.token_spans; bodies = []
        def observed(relative, text, identifiers, exact):
            bodies.append(text); return native(relative, text, identifiers, exact)
        with unittest.mock.patch.object(n, 'token_spans', side_effect=observed):
            counts, evidence = n.classify('data/records.jsonl', raw, {}, self.ids, n.technical_tokens(self.ids, set()), load)
        self.assertEqual(counts, {'record_bytes': 3}); self.assertTrue(all(x['category'] == 'record_bytes' for x in evidence))
        self.assertEqual(bodies, [''])
        with self.assertRaisesRegex(ValueError, 'No bare-brand N4 exemption'):
            n.classify('data/records.jsonl', raw, {}, self.ids, ('mattersyn',), load)

    def test_proof_priorities_and_exact_CRLF_unicode_positions(self):
        raw = '{"record_id":"r",\r\n "note":"\u03bc MatterSyn",\r\n"schema":"mattersyn-reader-chemicals/1"}\r\n'.encode()
        records = {'data/records/r.json': {'bytes': len(raw), 'sha256': n.digest(raw)}}
        counts, evidence = n.classify('data/records/r.json', raw, records, self.ids, ())
        self.assertEqual(counts, {'record_bytes': 2})
        self.assertEqual([(x['line'], x['column']) for x in evidence], [(2, len(' "note":"\u03bc ') + 1), (3, len('"schema":"') + 1)])
        section = '## 2026-11-08\r\n\u03bc MatterSyn https://cuiyist.github.io/mattersyn-site/\r\n'
        self.ids['dated_history_sections'] = [{'path': 'README.md', 'date': '2026-11-08',
            'section_LF_sha256': n.digest(section.replace('\r\n', '\n').encode())}]
        counts, evidence = self.classify(section, 'README.md')
        self.assertEqual(counts, {'dated_history': 2})
        self.assertEqual(evidence[0]['line'], 2); self.assertEqual(evidence[0]['column'], 3)

    def test_invalid_export_digest_still_fails_before_token_shortcut(self):
        original = {'record_id': 'r', 'note': 'MatterSyn'}
        export = {'record_id': 'r', 'task': 'partial_protocol', 'record_sha256': '0' * 64,
                  'input': {}, 'output': {'note': 'MatterSyn'}, 'provenance': []}
        load = lambda rid: (original, {'bytes': 1, 'sha256': '0' * 64})
        with self.assertRaisesRegex(ValueError, 'digest shape differs'):
            n.classify('data/exports/partial_protocol.jsonl', json.dumps(export).encode(), {}, self.ids, ('mattersyn',), load)



    def test_complete_unclassified_file_index_keeps_twenty_sample_cap(self):
        rows = [self.put('assets/diagnostic-' + str(i) + '.svg', b'MatterSyn authored') for i in range(22)]
        rows.append(self.put('index.html', b'NanoXtalSyn'))
        events = []
        result = n.scan(self.root, self.manifest(rows), self.blueprint, self.ids, 'candidate', SOURCE, event=events.append)
        self.assertFalse(result['passed']); self.assertEqual(result['failure_count'], 0)
        self.assertEqual(result['occurrences']['anything_else'], 22)
        self.assertEqual(result['files_with_category']['anything_else'], 22)
        self.assertEqual(len(result['evidence_samples_no_source_text']['anything_else']), 20)
        index = result['anything_else_files']
        self.assertEqual(len(index), 22)
        self.assertEqual([x['path'] for x in index], [x['path'] for x in rows[:-1]])
        self.assertTrue(all(set(x) == {'path', 'sha256', 'kind', 'occurrences'} and x['occurrences'] == 1 for x in index))
        self.assertEqual(sum(x['occurrences'] for x in index), result['occurrences']['anything_else'])
        self.assertEqual(len([e for e in events if e['kind'] == 'anything_else']), 22)

    def test_exact_candidate_event_journal_filename_is_artifact_retained(self):
        report = Path('n-brand-candidate-scan.json')
        journal = report.with_suffix(report.suffix + '.events.jsonl')
        self.assertEqual(journal.name, 'n-brand-candidate-scan.json.events.jsonl')
        workflow = (MODULE.parents[2] / '.github/workflows/validate-project.yml').read_text(encoding='utf8')
        self.assertIn('${{ runner.temp }}/' + journal.name, workflow)


if __name__ == '__main__': unittest.main()
