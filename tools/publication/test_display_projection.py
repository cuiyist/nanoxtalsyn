import copy,hashlib,io,json,re,tempfile,unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from source_link_artifacts import display_guard,main,project_display_json,rows,SCRIPT,RETIRED_PUBLIC_ARTIFACTS

def restored_asset(path,raw):
    digest=hashlib.sha256(raw).hexdigest()
    return {'asset_hash':digest,'classification':'source_figure','source_bindings':[{'doi':'10.1000/example'}],
            'delivery_paths':[{'repo':'mattersyn-site','path':path,'bytes':len(raw)},
                              {'repo':'mattersyn','path':'recipe-atlas/static/'+path,'bytes':len(raw)}],
            'rights':{'status':'user_directed_display','attribution':'DOI 10.1000/example, Figure 2',
                      'copyright_permission_verified':False,
                      'user_direction':{'record_id':'synthetic-explicit-direction','recorded_at':'2026-09-24T12:00:00Z',
                                        'scope':'restore_previously_delivered_source_figures','asset_hash':digest,
                                        'previous_delivery':[{'repo':'mattersyn-site','path':path,'commit':'a'*40,'asset_hash':digest}]}}}

class DisplayProjectionTests(unittest.TestCase):
    def setUp(self):
        self.row={'original_path':'assets/figure.png','original_sha256':'a'*64,'display_path':'assets/source-links/card.svg','display_sha256':'b'*64,'source_url':'https://doi.org/10.1000/example','display_note':'Source link; not measured data.'}
        self.lookup={self.row['original_path']:self.row};self.pattern=re.compile(re.escape(self.row['original_path']));self.replacements={self.row['original_path']:self.row['display_path']}
    def apply(self,d):
        private=[];out=project_display_json(copy.deepcopy(d),self.lookup,private,'data/example.json',self.pattern,self.replacements);return out,private
    def test_original_crop_identity_and_facts_are_not_display_identity(self):
        original={'file':'assets/figure.png','sha256':'a'*64,'source_pdf_sha256':'c'*64,'pdf_page':4,'pixel_size':[150,200],'original_published_figure':True}
        d={'original_figure_asset':original,'sample':'sample-2','size_nm':4.2};out,private=self.apply(d)
        self.assertEqual(out['original_figure_asset']['sha256'],'a'*64)
        self.assertEqual(out['original_figure_asset']['source_pdf_sha256'],'c'*64)
        self.assertEqual(out['original_figure_asset']['source_asset_locator'],'assets/figure.png')
        self.assertNotIn('file',out['original_figure_asset'])
        self.assertEqual(out['display_asset']['sha256'],'b'*64)
        self.assertEqual(out['sample'],d['sample']);self.assertEqual(out['size_nm'],d['size_nm'])
        self.assertEqual(private[0]['original'],original)
    def test_public_display_hash_is_distinct_from_source_pdf_and_crop(self):
        d={'public_asset':'assets/figure.png','public_asset_sha256':'a'*64,'source_sha256':'c'*64,'page':2,'summary':'Authored factual summary.'};out,private=self.apply(d)
        self.assertEqual(out['public_asset_sha256'],'b'*64);self.assertEqual(out['source_crop_sha256'],'a'*64);self.assertEqual(out['source_sha256'],'c'*64);self.assertEqual(private[0]['original'],d)
    def test_wrong_original_hash_is_rejected(self):
        for d in [{'original_figure_asset':{'file':'assets/figure.png','sha256':'d'*64}},{'public_asset':'assets/figure.png','public_asset_sha256':'d'*64}]:
            with self.assertRaises(RuntimeError):self.apply(d)
    def test_unrelated_data_remains_unchanged(self):
        d={'temperature':{'value':280,'unit':'C'},'sample':'sample-1','source_sha256':'c'*64};out,private=self.apply(d);self.assertEqual(out,d);self.assertEqual(private,[])
    def test_idempotent_display_projection(self):
        d={'public_asset':'assets/figure.png','public_asset_sha256':'a'*64};once,_=self.apply(d);twice,private=self.apply(once);self.assertEqual(once,twice);self.assertEqual(private,[])
    def test_user_directed_source_is_not_substituted_but_unknown_graphics_are(self):
        asset=restored_asset('assets/figures/example/figure-2.png',b'synthetic')
        unknown=[{'asset_hash':c*64,'classification':'unknown','rights':{'status':'withheld'},
                  'delivery_paths':[{'repo':'mattersyn-site','path':p}]}for c,p in [('b','og.png'),('c','assets/flask.png')]]
        registry={'assets':[asset]+unknown};before=copy.deepcopy(registry)
        self.assertEqual([location['path']for _,location in rows(registry)],['og.png','assets/flask.png'])
        self.assertEqual(registry,before)
    def test_invalid_user_direction_fails_substitution_instead_of_silently_allowing(self):
        asset=restored_asset('assets/figures/example/figure-2.png',b'synthetic')
        for field,value in [('classification','unknown'),('rights',{'status':'user_directed_display'})]:
            changed=copy.deepcopy(asset);changed[field]=value
            with self.assertRaisesRegex(RuntimeError,'user_directed_display_'):list(rows({'assets':[changed]}))
        changed=copy.deepcopy(asset);changed['delivery_paths'][1]['path']='private/figure.png'
        with self.assertRaisesRegex(RuntimeError,'user_directed_display_path_ineligible'):list(rows({'assets':[changed]}))
    def test_postbuild_keeps_restored_figure_bytes_and_scientific_metadata(self):
        path='assets/figures/example/figure-2.png';raw=b'\x89PNG\r\n\x1a\nsynthetic figure bytes';asset=restored_asset(path,raw)
        metadata={'original_figure_asset':{'file':path,'sha256':asset['asset_hash'],'source_pdf_sha256':'d'*64},
                  'public_asset':path,'public_asset_sha256':asset['asset_hash'],'sample':'sample-2','size_nm':4.2}
        with tempfile.TemporaryDirectory()as td:
            source=Path(td)/'atlas';dist=source/'dist';(dist/'data').mkdir(parents=True)
            image=dist/path;image.parent.mkdir(parents=True);image.write_bytes(raw)
            target=dist/'data/figure.json';payload=(json.dumps(metadata,indent=2)+'\n').replace('\n','\r\n').encode();target.write_bytes(payload)
            coordinate=dist/'assets/reference.cif';coordinate_raw=b'data_fixture\r\n_cell_length_a 4.2\r\n';coordinate.write_bytes(coordinate_raw)
            record=dist/'data/records/example.json';record.parent.mkdir();record_raw=b'{\r\n  "value": 4.2\r\n}\r\n';record.write_bytes(record_raw)
            redirect=dist/'progress.html'
            redirect_raw=b'<!doctype html><meta http-equiv="refresh" content="0;url=dataset.html"><body><a href="dataset.html">Data</a></body>\n'
            redirect.write_bytes(redirect_raw)
            display=dist/'figure.html'
            display.write_text(f'<!doctype html><body><img src="{path}"></body>\n',encoding='utf-8',newline='\n')
            for rel in RETIRED_PUBLIC_ARTIFACTS:
                retired=dist/rel;retired.parent.mkdir(parents=True,exist_ok=True)
                retired.write_text('{"schema":"retired-fixture","entries":[]}' if rel.endswith('.json') else 'retired synthetic fixture',encoding='utf-8')
            registry=Path(td)/'registry.json';registry.write_text(json.dumps({'schema_version':'mattersyn-public-asset-rights/1','assets':[asset]}),encoding='utf-8')
            with patch('sys.argv',['source_link_artifacts.py','--phase','postbuild','--root',str(dist),
                                   '--source-root',str(source),'--registry',str(registry)]),redirect_stdout(io.StringIO()):main()
            self.assertEqual(image.read_bytes(),raw);self.assertEqual(target.read_bytes(),payload)
            self.assertEqual(coordinate.read_bytes(),coordinate_raw);self.assertEqual(record.read_bytes(),record_raw)
            self.assertEqual(redirect.read_bytes(),redirect_raw)
            self.assertIn(b'<script type="module" src="source-figure-links.mjs"></script>',display.read_bytes())
            for rel in RETIRED_PUBLIC_ARTIFACTS:self.assertFalse((dist/rel).exists(),rel)
            self.assertEqual((dist/'source-figure-links.mjs').read_bytes(),SCRIPT.encode('utf-8'))
            self.assertNotIn(b'\r\n',(dist/'data/source-figure-links.json').read_bytes())
            overrides=json.loads((source/'private-build/asset-display-overrides.json').read_text())
            self.assertEqual(overrides['assets'],[])
            self.assertEqual(json.loads((dist/'data/source-figure-links.json').read_text())['assets'],{})
            report=json.loads((source/'private-build/source-link-transform-report.json').read_text())
            self.assertEqual(report['retired_public_artifacts_removed'],list(RETIRED_PUBLIC_ARTIFACTS))

    def test_packed_source_rights_restore_bindings_without_projecting_derivatives(self):
        raws=[b'first fixture',b'second fixture']
        bases=[restored_asset(f'assets/figures/demo/figure-{i}.png',raw) for i,raw in enumerate(raws)]
        for asset in bases:
            asset['source_bindings'][0]['reference_urls']=['https://doi.org/10.1000/example-a-long-shared-binding']
        derivative={'classification':'source_figure','asset_hash':'a'*64,'rights':{'status':'derived_for_display'},
                    'delivery_paths':[{'repo':'mattersyn-site','path':'assets/figures/demo/figure-0.avif'}]}
        packed=display_guard().encode_asset_rights_pool({'schema_version':'mattersyn-public-asset-rights/1',
                                                        'assets':[*bases,derivative]})
        self.assertIn(b'"source_bindings":{"pool":',packed)
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);dist=base/'dist';dist.mkdir();registry=base/'registry.json';registry.write_bytes(packed)
            with patch('sys.argv',['source_link_artifacts.py','--phase','prepare','--root',str(dist),
                               '--source-root',str(base),'--registry',str(registry)]),redirect_stdout(io.StringIO()):main()
            overrides=json.loads((base/'private-build/asset-display-overrides.json').read_text())
            self.assertEqual(overrides['assets'],[])

if __name__=='__main__':unittest.main()
