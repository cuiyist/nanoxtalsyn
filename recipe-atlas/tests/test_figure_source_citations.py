from pathlib import Path
from hashlib import sha256
import json
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from figure_source_citations import attach_figure_citations, bind_citation, exact_crop_citation, exact_origin_citation, legacy_figure_citations, reader_figure_citation_parts


class FigureCitationTests(unittest.TestCase):
    def setUp(self):
        self.base = {'id':'paper', 'doi':'10.1234/test', 'title':'An Example Paper', 'year':2026}
        self.entry = {'doi':'10.1234/test', 'title':'An Example Paper.', 'authors':'A. Author',
                      'journal':'Example Journal', 'year':'2026'}
        self.index = {self.base['doi']:[self.entry]}

    def test_uses_only_matching_source_metadata(self):
        self.assertEqual(bind_citation(self.base,self.index),self.entry)
        for patch in ({'doi':'10.1234/another'},{'year':2025},{'title':'Another Paper'}):
            self.assertIsNone(bind_citation({**self.base,**patch},self.index))
        self.assertIsNone(bind_citation(self.base,{self.base['doi']:[
            self.entry,{**self.entry,'journal':'Conflicting Journal'}]}))

    def test_does_not_attribute_explicitly_unbound_figure_to_primary(self):
        source = {'sources':[self.base], 'lineage':{'source_group':'paper'}}
        right = {'source_id':'paper','public_asset':'assets/known.png'}
        other = {'source_id':'missing','public_asset':'assets/foreign.png'}
        shape = {'records':{'record':{'figures':[right,other]}}}
        r = attach_figure_citations(shape,{'record':source},self.index)
        self.assertEqual(r['records']['record']['figure_citations'],{'paper':self.entry})
        self.assertEqual(r['records']['record']['figures'],[right,other])
        self.assertNotIn('figure_citations',shape['records']['record'])

    def test_doi_only_fallback_needs_exact_asset_and_nonconflicting_doi_year(self):
        source = {**self.base,'title':'Local title spelling differs'}
        fig = {'public_asset':'a.png','public_asset_sha256':'abc'}
        key = self.base['doi']
        self.assertEqual(exact_crop_citation(source,fig,{('a.png','abc'):{key}},self.index_single()),self.entry)
        self.assertIsNone(exact_crop_citation(source,fig,{('a.png','abc'):{key,'10.1234/other'}},self.index_single()))
        self.assertIsNone(exact_crop_citation(source,fig,{('a.png','wrong'):{key}},self.index_single()))
        self.assertIsNone(exact_crop_citation({**source,'year':2025},fig,{('a.png','abc'):{key}},self.index_single()))
        self.assertEqual(exact_crop_citation({**source,'year':2025},fig,{('a.png','abc'):{key}},
                         {},{key:({'2025'},self.entry)}),self.entry)
        self.assertIsNone(exact_crop_citation({**source,'year':2024},fig,{('a.png','abc'):{key}},
                          {},{key:({'2025'},self.entry)}))

    def index_single(self):
        return {self.base['doi']:self.entry}

    def test_explicit_legacy_origin_whitelist_is_exact(self):
        f={'public_asset':'assets/a.png','public_asset_sha256':'abc'}
        path=('assets/a.png','abc')
        doi=self.base['doi']
        self.assertEqual(exact_origin_citation(f,{path:{doi}},{path:self.entry}),self.entry)
        self.assertIsNone(exact_origin_citation(f,{path:{doi,'10.1234/other'}},{path:self.entry}))
        self.assertIsNone(exact_origin_citation(f,{path:{doi}},{}))

    def test_missing_review_bibliography_recovers_only_exact_registered_asset(self):
        digest='a'*64
        path='assets/reviews/fixture.png'
        with TemporaryDirectory(prefix='figure-credit-') as temp:
            root=Path(temp)
            atlas=root/'recipe-atlas'
            review=atlas/'dist/data/paper-reviews/fixture.json'
            review.parent.mkdir(parents=True)
            policy=root/'publication'
            policy.mkdir()
            registered={'assets':[{'classification':'source_figure','asset_hash':digest,
                        'delivery_paths':[{'repo':'mattersyn-site','path':path}],
                        'source_bindings':[{'doi':self.entry['doi']}]}]}
            raw=json.dumps(registered).encode()
            (policy/'asset-rights-registry.json').write_bytes(raw)
            (policy/'public-release-policy.json').write_text(
                json.dumps({'asset_rights_registry_sha256':sha256(raw).hexdigest()}),encoding='utf-8')
            fig={'public_asset':path,'public_asset_sha256':digest}
            paper={'doi':self.entry['doi'],'paper':{'year':'2026'},'figures':[fig]}
            review.write_text(json.dumps(paper),encoding='utf-8')
            self.assertEqual(legacy_figure_citations(atlas,self.index,{},{}),{path+':'+digest:self.entry})
            self.assertEqual(legacy_figure_citations(atlas,{self.base['doi']:[self.entry,
                {**self.entry,'journal':'Conflicting Journal'}]}, {}, {}),{})
            for edit in ({'public_asset_sha256':'b'*64},{'source_doi':'10.1234/wrong'}):
                review.write_text(json.dumps({**paper,'figures':[{**fig,**edit}]}),encoding='utf-8')
                self.assertEqual(legacy_figure_citations(atlas,self.index,{},{}),{})

    def test_credit_sidecars_do_not_change_public_record_views(self):
        view={'records':{'ab-example':{'figures':[{'id':'original','public_asset':'assets/known.png'}]},
                         'ac-example':{'figures':[]}}}
        records={k:{'sources':[self.base],'lineage':{'source_group':'paper'}}
                 for k in view['records']}
        before=json.dumps(view)
        cited=attach_figure_citations(view,records,self.index)
        parts=reader_figure_citation_parts(cited)
        self.assertEqual(json.dumps(view),before)
        self.assertEqual(parts,{'ab':{'schema':'nanoxtalsyn-reader-figure-citations/1',
            'records':{'ab-example':{'figure_citations':{'paper':self.entry}}}}})


if __name__ == '__main__':
    unittest.main()
