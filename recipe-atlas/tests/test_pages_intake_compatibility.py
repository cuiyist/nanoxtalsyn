from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pages_intake_compatibility import bind_checked_intake, SCHEMA


class IntakeCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.fig='assets/paper-reviews/paper/figure-2.png'
        self.art='assets/protocol/one.svg'
        self.rows=[{'path':'data/records/exact.json','kind':'canonical_record','bytes':310,'sha256':'a'*64},
                   {'path':self.fig,'kind':'registered_asset','bytes':1199,'sha256':'b'*64},
                   {'path':self.art,'kind':'registered_asset','bytes':60,'sha256':'c'*64}]
        self.stock={'source_commit':'d'*40,'files':[{k:v for k,v in row.items() if k!='kind'}
                                                   for row in self.rows]}
        self.scope={'schema':SCHEMA,'source_commit':'d'*40,'files':self.rows,
                    'canonical_records':1,'registered_assets':2,'payload_bytes':1569}

    def test_preserves_the_exact_figure_only_without_removing_other_native_checks(self):
        self.assertEqual(bind_checked_intake(self.scope,self.stock,{'paper-reviews'}),
                         {self.fig:{'bytes':1199,'sha256':'b'*64}})
        self.assertEqual(bind_checked_intake(self.scope,self.stock,{'figures'}),{})

    def test_inexact_source_missing_row_and_duplicate_path_fail(self):
        for changes in ({'source_commit':'e'*40},{'files':self.rows[:-1]},
                        {'files':self.rows+[self.rows[1]]}):
            with self.assertRaises(ValueError):
                bind_checked_intake(self.scope|changes,self.stock,{'paper-reviews'})
        self.rows[1]['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'same exact unique checked'):
            bind_checked_intake(self.scope,self.stock,{'paper-reviews'})

    def test_limits_apply_to_the_complete_scope_not_only_the_moved_figures(self):
        rows=[{**self.rows[0],'bytes':125_000_000},*self.rows[1:]]
        stock={**self.stock,'files':[{k:v for k,v in r.items() if k!='kind'} for r in rows]}
        with self.assertRaisesRegex(ValueError,'limit'):
            bind_checked_intake(self.scope|{'files':rows,'payload_bytes':sum(r['bytes'] for r in rows)},
                                stock,{'paper-reviews'})
        rows[0]=self.rows[0]
        rows[2]={**self.rows[2],'bytes':8_000_001}
        stock={**self.stock,'files':[{k:v for k,v in r.items() if k!='kind'} for r in rows]}
        with self.assertRaisesRegex(ValueError,'asset size'):
            bind_checked_intake(self.scope|{'files':rows},stock,{'paper-reviews'})


if __name__=='__main__':
    unittest.main()
