from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from zipfile import ZIP_STORED, ZipFile, ZipInfo

sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
from compact_figure_inputs import SCHEMA, assemble


def pin(data):return {'bytes':len(data),'sha256':sha256(data).hexdigest()}


class CheckedFigureInputsTests(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.paths=[self.root/n for n in ('bundle','mirror2','mirror3')]
        for x in self.paths:x.mkdir()
        self.data=b'<svg xmlns="http://www.w3.org/2000/svg"></svg>\n'
        self.asset=lambda name:f'assets/paper-reviews/demo/{name}.svg'
        self.plan={'schema':'nanoxtalsyn-private-figure-route-plan/1','source_commit':'b'*40,'assets':[
            {'current_site_path':self.asset(name),'host':host,'derivative_path':self.asset(name),
             'derivative_bytes':len(self.data),'derivative_sha256':pin(self.data)['sha256']}
            for name,host in (('one','main'),('two','mirror'),('three','mirror3'))]}
        self.member='paper-reviews/'+self.asset('one')
        self.archive='compact-primary-figures-01.zip'
        self.bundle={'schema':SCHEMA,'already_public_predecessor':'a'*40,'artifacts':{},'figures':1,
                     'publication_credit':0,'no_unreleased_figures':True,'includes_no_papers_quotes_model_receipts_or_records':True}
        for root,name in zip(self.paths[1:],('two','three'),strict=True):
            f=root/self.asset(name);f.parent.mkdir(parents=True);f.write_bytes(self.data)

    def pack(self,*,declared=None,extra=False):
        p=self.paths[0]/self.archive
        with ZipFile(p,'w',compression=ZIP_STORED) as z:
            member=ZipInfo(self.member);member.external_attr=0o100644<<16
            z.writestr(member,self.data)
            if extra:z.writestr('extra/unapproved.svg',self.data)
        self.bundle['artifacts'][self.archive]={'archive':pin(p.read_bytes()),'files':{self.member:declared or pin(self.data)}}

    def run_assemble(self):return assemble(self.plan,self.bundle,*self.paths,self.root/'exact-new-inputs')

    def test_replays_both_independently_bound_mirrors_and_primary_figure(self):
        self.pack(); result=self.run_assemble()
        self.assertEqual(result['derivative_routes'],3);self.assertFalse(result['published'])
        self.assertEqual((self.root/'exact-new-inputs'/self.member).read_bytes(),self.data)

    def test_refuses_a_extra_unreviewed_member(self):
        self.pack(extra=True)
        with self.assertRaisesRegex(ValueError,'Exact declared member'):self.run_assemble()

    def test_refuses_wrong_part_hash_and_mirror_figure_bytes(self):
        self.pack(); idx=self.bundle['artifacts'][self.archive]
        idx['archive']['sha256']='a'*64
        with self.assertRaisesRegex(ValueError,'SHA-256'):self.run_assemble()
        self.pack();(self.paths[1]/self.asset('two')).write_bytes(b' '*len(self.data))
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            assemble(self.plan,self.bundle,*self.paths,self.root/'another-fresh-input')

    def test_refuses_previews_with_unreleased_records_or_wrong_route_scope(self):
        self.pack(); self.bundle['no_unreleased_figures']=False
        with self.assertRaisesRegex(ValueError,'already-public'):self.run_assemble()
        self.bundle['no_unreleased_figures']=True
        a=self.plan['assets'][2];a['current_site_path']=a['derivative_path']='assets/figures/demo/three.svg'
        with self.assertRaisesRegex(ValueError,'host/path'):self.run_assemble()


if __name__=='__main__':unittest.main()
