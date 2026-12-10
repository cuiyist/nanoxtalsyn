from pathlib import Path
from copy import deepcopy
from hashlib import sha256
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from public_release_guard import (
    BoundaryError, FIGURE_MIRROR_REPO, _approved_rule, _rights_result, _validate_release_bindings, history_project,
)


def rule(scope, path, *, klass='site_asset', decision='allow'):
    return {'repo':scope,'path_glob':path,'content_class':klass,'decision':decision,
            'review_status':'approved','reviewer':'review-fixture','rule_id':'test-figure-mirror'}


class DedicatedMirrorTests(unittest.TestCase):
    picture = 'assets/paper-reviews/paper-a/figure-1.webp'

    def test_no_inherited_approval_and_no_nonfigure_data(self):
        scope = FIGURE_MIRROR_REPO
        any_repo = rule('*','*')
        self.assertEqual(_approved_rule(scope,self.picture,{'path_rules':[any_repo]})[1],'path_not_allowlisted')
        image = rule(scope,'assets/paper-reviews/*')
        broad = rule(scope,'*')
        self.assertEqual(_approved_rule(scope,'data/records/paper-a.json',{'path_rules':[broad]})[1],
                         'figure_mirror_path_out_of_scope')
        self.assertEqual(_approved_rule(scope,'assets/paper-reviews/paper-a/full-paper.pdf',{'path_rules':[broad]})[1],
                         'figure_mirror_path_out_of_scope')
        self.assertEqual(_approved_rule(scope,self.picture,{'path_rules':[image]})[0],image)
        self.assertIsNotNone(_approved_rule(scope,self.picture,{'path_rules':[image,rule('*','*',decision='omit')]})[1])

    def test_explicit_path_still_requires_its_own_exact_rights_entry(self):
        scope = FIGURE_MIRROR_REPO
        cfg = {'path_rules':[rule(scope,self.picture)],'allowed_content_classes':['site_asset'],
               'asset_rights_registry':{'schema_version':'mattersyn-public-asset-rights/1','assets':[]}}
        result = history_project(scope,self.picture,b'not a registered asset',cfg)
        self.assertEqual(result['action'],'omit')
        self.assertEqual(result['reason'],'asset_rights_record_missing')

    def test_a_mirror_requires_the_same_normal_entrypoint_receipt(self):
        cfg = {'policy_sha256':'a'*64,'asset_rights_registry_sha256':'b'*64}
        manifest = {**cfg,'release_id':'mirror-demo','source_commit':'c'*40,'repo':FIGURE_MIRROR_REPO,
                    'files':[{'path':self.picture}]}
        with self.assertRaisesRegex(BoundaryError,'site_entrypoint_missing'):
            _validate_release_bindings(manifest,cfg,FIGURE_MIRROR_REPO)

    def test_display_derivative_needs_its_own_reviewed_digest_and_unchanged_prior_rights(self):
        body = bytes.fromhex('524946461a000000574542505650384c0e0000002f000000000710fd8ffe07000000')
        original_sha = 'a'*64
        image_sha = sha256(body).hexdigest()
        original = self.picture.removesuffix('.webp')+'.png'
        parent = {'classification':'authored_diagram','asset_hash':original_sha,
                  'rights':{'status':'not_source_derived','attribution':'Code test fixture'},
                  'delivery_paths':[{'repo':'mattersyn-site','path':original}]}
        approval = {'schema':'nanoxtalsyn-reviewed-figure-display/1','source_site_commit':'b'*40,
                    'original_path':original,'original_sha256':original_sha,'derivative_sha256':image_sha,
                    'visual_receipt_sha256':'c'*64,'reviewed_at':'2026-12-08T21:00:00Z','reviewer':'review fixture',
                    'whole_crop_preserved':True,'reuse_approved':True}
        child = {'classification':'authored_diagram','asset_hash':image_sha,
                 'rights':{'status':'derived_for_display','figure_display_review':approval},
                 'delivery_paths':[{'repo':FIGURE_MIRROR_REPO,'path':self.picture,'bytes':len(body)}]}
        reg = {'schema_version':'mattersyn-public-asset-rights/1','assets':[parent,child]}
        self.assertIsNone(_rights_result(self.picture,body,FIGURE_MIRROR_REPO,reg))
        for field,value,error in (('reuse_approved',False,'figure_display_review_not_bound_to_candidate'),
                                  ('original_sha256','d'*64,'figure_display_original_rights_not_exactly_approved'),
                                  ('whole_crop_preserved',False,'figure_display_review_not_bound_to_candidate'),
                                  ('original_path','private/crop.png','figure_display_original_out_of_scope')):
            with self.subTest(field=field):
                changed = deepcopy(reg)
                changed['assets'][1]['rights']['figure_display_review'][field]=value
                self.assertEqual(_rights_result(self.picture,body,FIGURE_MIRROR_REPO,changed),error)
        changed = deepcopy(reg)
        changed['assets'][1]['classification']='source_figure'
        self.assertEqual(_rights_result(self.picture,body,FIGURE_MIRROR_REPO,changed),'figure_display_provenance_changed')
        changed = deepcopy(reg)
        changed['assets'][0]['rights']['status']='withheld'
        self.assertEqual(_rights_result(self.picture,body,FIGURE_MIRROR_REPO,changed),
                         'figure_display_original_rights_not_exactly_approved')

        exact = deepcopy(reg)
        move=exact['assets'][1]
        move['delivery_paths'][0]['repo']='mattersyn3'
        checked=move['rights']['figure_display_review']
        checked['public_figure_path']=checked.pop('original_path')
        self.assertIsNone(_rights_result(self.picture,body,'mattersyn3',exact))
        self.assertEqual(_rights_result(self.picture,body,'mattersyn3',reg),'asset_rights_record_missing_or_ambiguous')
        checked['public_figure_path']='/'.join(('C:', 'Users', 'test', 'not-a-public-figure.png'))
        self.assertEqual(_rights_result(self.picture,body,'mattersyn3',exact),'figure_display_review_not_bound_to_candidate')
