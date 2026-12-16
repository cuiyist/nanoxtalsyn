"""Isolated registrar tests: synthetic bytes, no working files or release authorization."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import register_batch_assets as registrar

spec = importlib.util.spec_from_file_location('si_test_guard', HERE.parent / 'mattersyn-release/public_release_guard.py')
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

SID, RID = 'mock', 'product-two'
LABEL, SLUG = 'Figure S9', 'figure-s9'
PATH = f'assets/paper-reviews/{SID}/{SLUG}.png'
CITATION = dict(authors='A', year='2000', title='T', journal='J', doi='10.0000/test')
RAW = b'crop'
ASSET = registrar.digest(RAW)
MAIN = registrar.digest(b'primary')
PDF = registrar.digest(b'annex')
URL = 'https://doi.org/' + CITATION['doi']
CAPTION = ('Figure S9; cited Supporting Information, PDF page 7. '
           'Automatic caption-based category: structure. Paper-level evidence; no sample match is asserted.')


def encode(value):
    return json.dumps(value, sort_keys=True).encode()


class SIRegistration(unittest.TestCase):
    def setUp(self):
        source = dict(CITATION, id=SID, url=URL, year=2000, si_status='supporting information text included in local extraction')
        del source['journal']  # V1 must bind the complete Data citation.
        self.record = dict(record_id=RID, sources=[source], lineage=dict(source_group=SID),
                           quality=dict(review_status='source_extracted'))
        rh = registrar.digest(encode(self.record))
        spans = [dict(role='main', pages=10, offset=0), dict(role='si', pages=9, offset=10)]
        geometry = dict(asset_sha256=ASSET, source_pdf_sha256=PDF, render_dpi=360,
                        crop_box_pdf_points=[10, 20, 30, 40], page_size_pdf_points=[100, 140], pixel_size=[100, 100])
        data = dict(geometry, render_tool='PyMuPDF', page=17, figure=LABEL, caption=CAPTION,
                    file=SLUG + '.png', categories=['structure'])
        self.article = dict(CITATION, id='mock-id', page_count=10, pages_read=[1, 10, 11, 17],
                            document_spans=deepcopy(spans), figures=[data])
        prov = dict(deepcopy(geometry), pdf_page=7, render_tool='PyMuPDF automatic PDF figure-region crop',
                    resampled=False, source_pixels_redrawn=False, license_statement='permission_not_established')
        self.fig = dict(source_id=SID, id=SID + '-' + SLUG, title=LABEL, public_asset=PATH, record_links=[RID],
                        public_asset_sha256=ASSET, caption=CAPTION, public_caption='mock', categories=['structure'],
                        source_locator=dict(document_role='si', page=7, figure=LABEL), provenance=prov,
                        source=dict(data_path=f'data/records/{RID}.json', json_pointer='/products', input_sha256=rh),
                        copyright_permission_verified=False)
        self.fig['provenance']['crop_includes'] = 'synthetic-marker-excluded'
        self.proof = dict(source_id=SID, record_id=RID, record_sha256=rh, asset_sha256=ASSET, asset_bytes=len(RAW),
                          citation=dict(CITATION), locators=dict(document_role='si', id=SLUG, page=7, source_sha256=PDF),
                          combined_page=17, batch_file='synthetic.json', batch_sha256=registrar.digest(encode([self.article])),
                          primary=dict(id=SID, doi=CITATION['doi'], url=URL, source_sha256=MAIN),
                          original=dict(document_role='si', physical_page=7, combined_saved_pair_page=17,
                                        label=LABEL, source_sha256=PDF, asset_sha256=ASSET),
                          documents=[dict(spans[0], sha256=MAIN), dict(spans[1], sha256=PDF)])
        self.proofs = {PATH: self.proof}
        self.direction = registrar.DECEMBER_5_FIGURE_DIRECTION
        self.assets = []
        self.captured = []

    def invoke(self, api=guard):
        # Only fixture I/O is substituted. Use the actual combined guard, including
        # both history projections, and capture the dry run's encoded registry.
        root = HERE / 'nonexistent-fixture'
        registry = encode(dict(schema_version=guard.RIGHTS_SCHEMA, assets=self.assets, snapshots=[]))
        policy = dict(schema_version=guard.POLICY_SCHEMA, approval_status='approved', approved_by='Fixture',
                      asset_rights_registry_sha256=registrar.digest(registry), path_rules=[],
                      allowed_content_classes=['site_asset'], blob_approvals=[], exact_blob_approval_classes=[])
        files = {
            'publication/asset-rights-registry.json': registry,
            'publication/public-release-policy.json': encode(policy),
            'recipe-atlas/static/assets/chemical-registry/registry.json': encode(dict(entries=[])),
            'recipe-atlas/static/assets/chemical-registry/bindings.json': encode(dict(recordBindings={})),
            f'recipe-atlas/data/records/{RID}.json': encode(self.record),
            'recipe-atlas/static/' + PATH: RAW,
            'recipe-atlas/data/simple-pipeline-batches/synthetic.json': encode([self.article]),
        }
        side = dict(records={RID: dict(source_id=SID, figures=[self.fig])},
                    figures_by_source={SID: [deepcopy(self.fig)]})
        bib = {CITATION['doi']: [dict(CITATION)]}

        def read(path):
            return files[path.relative_to(root).as_posix()]

        with (patch.object(Path, 'read_bytes', read),
              patch.object(Path, 'read_text', lambda path, **kw: read(path).decode()),
              patch.object(Path, 'write_bytes', side_effect=AssertionError('unexpected write')),
              patch.object(registrar, 'load_reviewed_reader', return_value=side),
              patch.object(registrar, 'published_bibliography', return_value=bib),
              patch.object(registrar, 'serialized', wraps=registrar.serialized) as serialized):
            receipt = registrar.register(root, [RID], '2000-01-01T00:00:00Z', self.direction, 'Fixture',
                                         api, apply=False, si_proofs=self.proofs)
            self.assertFalse(receipt['applied'])
            self.assertEqual(receipt['assets_checked'], 1)
            self.assertEqual(receipt['source_refs_by_source_path'],
                             {'recipe-atlas/static/' + PATH: [{'url': URL}]})
            [registry_call, policy_call] = serialized.call_args_list
            self.assertEqual(registry_call.args[0], root / 'publication/asset-rights-registry.json')
            self.assertEqual(policy_call.args[1]['asset_rights_registry_sha256'],
                             receipt['asset_rights_registry_sha256'])
            self.captured.extend(deepcopy(registry_call.args[1]['assets']))
            return receipt

    def candidate(self):
        self.invoke()
        return self.captured[-1]

    def reject(self):
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertFalse(self.captured)

    def projection(self):
        # Test the precise SI contract separately from full policy replay below.
        # This empty synthetic registry stops as soon as the real predicate
        # accepts the new asset. It cannot allow a delivery or serialize a rule.
        class Projected(Exception):
            pass

        def check(asset, path):
            self.assertEqual(path, PATH)
            self.assertIs(guard._extracted_si_matches(asset, path), True)
            raise Projected(asset)

        def empty(registry):
            self.assertEqual(registry['assets'], [])
            return {}, {}

        probe = SimpleNamespace(decode_asset_rights_registry=json.loads,
                                _registry_assets=lambda r: r['assets'], _build_asset_indexes=empty,
                                _extracted_si_matches=check)
        with self.assertRaises(Projected) as result:
            self.invoke(probe)
        return result.exception.args[0]

    def test_integrated_origin_is_detached(self):
        asset = self.projection()
        before = deepcopy(asset['provenance_bindings'])
        self.proof['citation']['title'] = 'different'
        self.fig['provenance']['pixel_size'][0] += 1
        self.fig['source']['input_sha256'] = MAIN
        self.proof['documents'][0]['sha256'] = PDF
        self.assertEqual(asset['provenance_bindings'], before)
        self.assertNotIn('si_origin', asset['source_bindings'][0])
        self.assertNotIn('synthetic-marker-excluded', json.dumps(asset))
        self.assertNotIn(self.proof['batch_file'], json.dumps(asset))

    def test_integrated_origin_uses_ordered_si_hashes(self):
        self.insert_volume()
        asset = self.projection()
        origin = asset['provenance_bindings'][0]['si_origin']
        self.assertEqual([d['source_sha256'] for d in origin['documents']], [MAIN, 'a' * 64, PDF])
        self.assertEqual(origin['reader']['source_locator']['page'], 7)
        self.assertEqual(origin['original']['combined_saved_pair_page'], 25)
        origin['documents'][2]['offset'] = 10
        self.assertFalse(guard._extracted_si_matches(asset, PATH))

    def test_integrated_origin_rejects_tampering(self):
        initial = self.projection()
        for field, value in (('original.physical_page', 17), ('original.combined_saved_pair_page', 7),
                             ('primary.source_sha256', PDF), ('reader.source_locator.page', 7.0),
                             ('reader.source.input_sha256', ASSET), ('reader.provenance.resampled', True),
                             ('reader.caption', 'extra'), ('citation.authors', 'Other')):
            with self.subTest(field=field):
                asset = deepcopy(initial)
                node = asset['provenance_bindings'][0]['si_origin']
                *keys, last = field.split('.')
                for key in keys:
                    node = node[key]
                node[last] = value
                self.assertFalse(guard._extracted_si_matches(asset, PATH))

    def test_physical_si_and_minimal_public_origin(self):
        asset = self.candidate()
        [binding] = asset['source_bindings']
        self.assertEqual(binding['locators'], dict(document_role='si', page=7, id=SLUG, source_sha256=PDF))
        self.assertEqual(asset['rights']['attribution'], 'A (2000). T. J. https://doi.org/10.0000/test; Figure S9, SI PDF page 7.')
        self.assertEqual(asset['rights']['permission_status'], 'permission_not_established')
        self.assertIs(asset['rights']['copyright_permission_verified'], False)
        self.assertEqual([p['bytes'] for p in asset['delivery_paths']], [len(RAW)] * 2)
        self.assertEqual(asset['provenance_bindings'][0]['source_record_sha256'], self.proof['record_sha256'])
        self.assertNotIn(self.proof['batch_sha256'], json.dumps(asset))
        [provenance] = asset['provenance_bindings']
        origin = provenance['si_origin']
        self.assertEqual(set(origin), {'citation', 'documents', 'primary', 'original', 'reader'})
        self.assertEqual(origin['documents'], [dict(role='main', pages=10, offset=0, source_sha256=MAIN),
                                               dict(role='si', pages=9, offset=10, source_sha256=PDF)])
        self.assertEqual(origin['primary'], self.proof['primary'])
        self.assertEqual(origin['original'], self.proof['original'])
        self.assertEqual(origin['citation'], CITATION)
        self.assertNotIn('caption', origin['reader'])
        self.assertNotIn('public_caption', origin['reader'])
        self.assertNotIn('synthetic-marker-excluded', json.dumps(origin))
        self.assertTrue(guard._extracted_si_matches(asset, PATH))
        for d in asset['delivery_paths']:
            self.assertIsNone(guard.user_directed_display_error(asset, d['repo'], d['path']))

    def test_guard_rejects_changed_origin_on_both_deliveries(self):
        asset = self.candidate()
        del asset['provenance_bindings'][0]['si_origin']
        for d in asset['delivery_paths']:
            self.assertIsNotNone(guard.user_directed_display_error(asset, d['repo'], d['path']))

    def test_main_unchanged_with_and_without_v1(self):
        self.proofs = None
        self.fig['source_locator']['document_role'] = 'main'
        self.assertEqual(self.candidate()['rights']['attribution'],
                         'A (2000). T. J. https://doi.org/10.0000/test; Figure S9, main PDF page 7.')
        self.direction = 'mock-earlier'
        del self.fig['provenance']['source_pdf_sha256']
        main = self.candidate()
        self.assertEqual(main['source_bindings'][0]['locators'], dict(document_role='main', page=7, id=SLUG))
        self.assertEqual(main['rights']['attribution'], 'DOI 10.0000/test, Figure S9, main PDF page 7.')
        self.assertNotIn('si_origin', main['provenance_bindings'][0])

    def test_unproven_or_wrong_direction(self):
        self.proofs = None
        self.reject()
        self.proofs = {PATH: self.proof}
        self.direction = 'mock-earlier'
        self.reject()

    def test_proof_must_be_consumed_once(self):
        self.proofs['extra'] = self.proof
        self.reject()
        del self.proofs['extra']
        self.fig['source_locator']['document_role'] = 'main'
        self.reject()

    def insert_volume(self):
        earlier = dict(role='si', pages=8, offset=10)
        self.article['document_spans'][1]['offset'] = self.proof['documents'][1]['offset'] = 18
        self.article['document_spans'].insert(1, earlier)
        self.proof['documents'].insert(1, dict(earlier, sha256='a' * 64))
        self.article['pages_read'].append(25)
        self.article['figures'][0]['page'] = self.proof['combined_page'] = 25
        self.proof['original']['combined_saved_pair_page'] = 25
        self.proof['batch_sha256'] = registrar.digest(encode([self.article]))

    def test_other_si_volume_same_page(self):
        self.insert_volume()
        self.assertEqual(self.candidate()['source_bindings'][0]['locators']['page'], 7)
        self.captured.clear()
        self.proof['documents'][1]['sha256'], self.proof['documents'][2]['sha256'] = PDF, 'a' * 64
        self.reject()

    def test_stale_main_binding_cannot_be_reused(self):
        prior = self.projection()
        prior['source_bindings'][0]['locators']['document_role'] = 'main'
        self.assets = [prior]
        self.reject()

    def test_data_cannot_imply_the_wrong_page_or_citation(self):
        self.article['figures'][0]['page'] = 7
        self.proof['batch_sha256'] = registrar.digest(encode([self.article]))
        self.reject()
        self.article['figures'][0]['page'] = 17
        del self.article['journal']
        self.proof['batch_sha256'] = registrar.digest(encode([self.article]))
        self.reject()

    def test_no_competing_data_locator(self):
        self.article['figures'][0]['document_role'] = 'main'
        self.proof['batch_sha256'] = registrar.digest(encode([self.article]))
        self.reject()

    def test_explicit_si_reading_and_matching_primary(self):
        source = self.record['sources'][0]
        for field, value in (('si_status', 'supporting information not read'), ('authors', 'Other')):
            with patch.dict(source, {field: value}):
                sha = registrar.digest(encode(self.record))
                self.proof['record_sha256'] = self.fig['source']['input_sha256'] = sha
                self.reject()

    def test_independent_primary_and_original_required(self):
        for key in ('primary', 'original'):
            with patch.dict(self.proof):
                del self.proof[key]
                self.reject()
        with patch.dict(self.proof, si_origin={}):
            self.reject()
        for name, key, wrong in (
            ('primary', 'source_sha256', 'd' * 64), ('primary', 'id', 'other'),
            ('primary', 'url', 'https://doi.org/10.0000/other'), ('primary', 'doi', '10.0000/other'),
            ('original', 'source_sha256', MAIN), ('original', 'physical_page', 17),
            ('original', 'physical_page', 7.0), ('original', 'combined_saved_pair_page', 17.0),
            ('original', 'asset_sha256', MAIN), ('original', 'label', 'Figure S1'),
            ('original', 'document_role', 'main'), ('original', 'extra', True),
        ):
            with self.subTest(name=name, key=key), patch.dict(self.proof[name], {key: wrong}):
                self.reject()

    def test_physical_page_must_be_read(self):
        self.article['pages_read'].remove(17)
        self.proof['batch_sha256'] = registrar.digest(encode([self.article]))
        self.reject()

    def test_typed_geometry_must_match_data(self):
        self.article['figures'][0]['pixel_size'] = [100.0, 100]
        self.proof['batch_sha256'] = registrar.digest(encode([self.article]))
        self.reject()

    def test_bad_bindings(self):
        for obj, field, value in (
            (self.proof, 'record_id', 'another'), (self.proof, 'source_id', 'other'),
            (self.proof, 'record_sha256', 'f' * 64), (self.proof, 'asset_bytes', 999),
            (self.proof, 'batch_file', '../synthetic.json'), (self.proof, 'batch_sha256', '0' * 64),
            (self.proof['citation'], 'doi', '10.0000/other'), (self.proof['citation'], 'authors', ''),
            (self.proof['documents'][0], 'sha256', PDF), (self.proof['documents'][1], 'role', 'main'),
            (self.proof['locators'], 'source_sha256', '0' * 64), (self.proof, 'combined_page', 7),
            (self.fig, 'record_links', ['another']), (self.fig['source'], 'input_sha256', '0' * 64),
            (self.fig['source_locator'], 'document_role', 'other'), (self.fig['source_locator'], 'page', True),
            (self.fig['source_locator'], 'page', 17), (self.fig['provenance'], 'pdf_page', 17),
            (self.fig['provenance'], 'source_pdf_sha256', '0' * 64), (self.fig['provenance'], 'resampled', True),
            (self.fig['provenance'], 'crop_box_pdf_points', [10, 20, 130, 40]),
        ):
            with self.subTest(field=field), patch.dict(obj, {field: value}):
                self.reject()


if __name__ == '__main__':
    unittest.main()
