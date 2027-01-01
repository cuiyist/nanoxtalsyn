"""Reject collisions, misrouting and unapproved paths in a raster-only move."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo
import unittest
from compact_figure_inputs import identified_figure_plan, assemble, SCHEMA
from pages_figure_routes import mirror_path

def row(prefix, host, dest=None, name='picture.png'):
    src = 'assets/' + prefix + '/' + name
    return dict(current_site_path=src, host=host,
                derivative_path=dest or src.rsplit('.',1)[0]+'.webp',
                derivative_bytes=56, derivative_sha256='b'*64)

def check(*extra):
    return identified_figure_plan(dict(schema='nanoxtalsyn-private-figure-route-plan/1',
        source_commit='1'*40, assets=[
            row('paper-reviews/one', 'main', 'assets/paper-reviews/one/line.svg','line.svg'),
            row('paper-reviews/two','mirror'),row('paper-reviews/three','mirror3'),*extra]))

class TestApprovedRasterMove(unittest.TestCase):
    def test_approved_targets(self):
        a = row('figures/a','mirror')
        b = row('source-figures/a','mirror','assets/source-figures/a/picture.avif')
        view = check(a,b)
        self.assertEqual(1,len(view['main']))
        self.assertEqual(3,len(view['mirror']))
        for r in (a,b):
            d = r['derivative_path']
            self.assertIn(d,view['mirror'])
            self.assertEqual('assets/paper-reviews/source-mirror/'+d[7:],mirror_path(d))

    def test_not_a_general_rewrite(self):
        for bad in [
            row('figures/a','mirror3'),row('figures/a','alien'),
            row('figures/a','mirror','assets/figures/a/picture.svg','picture.svg'),
            row('source-figures/a','mirror','assets/figures/a/picture.avif'),
            row('paper-reviews/source-mirror/a','main'),
            row('paper-reviews/Source-Mirror/a','mirror'),
            row('paper-reviews/source-mirror/figures','mirror3'),
            row('FIGURES/a','main'), row('Paper-reviews/one','mirror'),
            row('figures/../escape','mirror'),row('style','mirror'),
        ]:
            with self.subTest(row=bad), self.assertRaises(ValueError):
                check(bad)

    def test_ambiguous_keys(self):
        a = row('source-figures/a','mirror')
        for b in (a,row('source-figures/A','mirror'),
                  row('source-figures/a','mirror',name='picture.jpg')):
            with self.subTest(row=b), self.assertRaises(ValueError):
                check(a,b)

    def test_reject_ambiguous_shared_tree(self):
        a = row('paper-reviews/plot','mirror')
        for b in (row('paper-reviews/Plot','mirror3',name='picture.jpg'),
                  row('paper-reviews/plot','main',name='picture.jpg'),
                  row('paper-reviews/plot','mirror3','assets/paper-reviews/plot/picture.avif')):
            with self.subTest(row=b), self.assertRaises(ValueError):
                check(a,b)


def pin(body):
    return {'bytes':len(body), 'sha256':sha256(body).hexdigest()}


class WrappedAssembly(unittest.TestCase):
    """Exercise the real assembler on signature fixtures only; no paper inputs."""
    def setUp(self):
        work=TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root=Path(work.name)
        self.paths=[self.root/k for k in ('pack','two','three')]
        for p in self.paths:
            p.mkdir()
        pack,two,three=self.paths
        self.web=b'RIFF'+bytes(4)+b'WEBP'+b'body'
        self.avif=bytes([0,0,0,16])+b'ftypavif'+bytes(4)
        svg=b'<svg/>'
        main=row('paper-reviews/one','main','assets/paper-reviews/one/a.svg','a.svg')
        alias=row('figures/aa','mirror')
        alias2=row('source-figures/bb','mirror','assets/source-figures/bb/picture.avif')
        standard=row('paper-reviews/cc','mirror3')
        for item,body in [(main,svg),(alias,self.web),(alias2,self.avif),(standard,self.web)]:
            item.update(derivative_bytes=len(body),derivative_sha256=sha256(body).hexdigest())
        self.plan=dict(schema='nanoxtalsyn-private-figure-route-plan/1',
                       source_commit='a'*40,assets=[main,alias,alias2,standard])
        self.plain=two/alias['derivative_path']
        self.wrapped=two/'assets/paper-reviews/source-mirror/figures/aa/picture.webp'
        self.wrapped2=two/'assets/paper-reviews/source-mirror/source-figures/bb/picture.avif'
        for f,data in ((self.wrapped,self.web),(self.wrapped2,self.avif),
                       (three/standard['derivative_path'],self.web)):
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(data)
        archive=pack/'compact-primary-figures-01.zip'
        filename='paper-reviews/'+main['derivative_path']
        with ZipFile(archive,'x',compression=ZIP_STORED) as z:
            info=ZipInfo(filename)
            info.external_attr=0o100644<<16
            z.writestr(info,svg)
        part={'files':{filename:pin(svg)},'archive':pin(archive.read_bytes())}
        self.bundle=dict(schema=SCHEMA,figures=1,already_public_predecessor='b'*40,
                         includes_no_papers_quotes_model_receipts_or_records=True,
                         no_unreleased_figures=True,publication_credit=0,artifacts={archive.name:part})

    def test_stages_original_logical_keys_without_alias_prefix(self):
        dest=self.root/'stage'
        result=assemble(self.plan,self.bundle,*self.paths,dest)
        self.assertEqual(4,result['unique_staged_assets'])
        self.assertFalse(result['published'])
        self.assertEqual(self.web,(dest/'figures/assets/figures/aa/picture.webp').read_bytes())
        self.assertEqual(self.avif,(dest/'source-figures/assets/source-figures/bb/picture.avif').read_bytes())
        self.assertFalse((dest/'figures/assets/paper-reviews/source-mirror').exists())

    def test_plain_location_is_not_a_fallback(self):
        self.plain.parent.mkdir(parents=True)
        self.wrapped.rename(self.plain)
        with self.assertRaisesRegex(ValueError,'missing'):
            assemble(self.plan,self.bundle,*self.paths,self.root/'stage')

    def test_modified_alias_rejected_even_if_plain_copy_is_right(self):
        self.plain.parent.mkdir(parents=True)
        self.plain.write_bytes(self.web)
        self.wrapped.write_bytes(self.avif)
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            assemble(self.plan,self.bundle,*self.paths,self.root/'stage')


class TestPrimaryInventory(unittest.TestCase):
    def test_two_hosts_do_not_authorize_an_empty_archive(self):
        spec=dict(schema='nanoxtalsyn-private-figure-route-plan/1',source_commit='1'*40,
                  assets=[row('paper-reviews/two','mirror'),row('paper-reviews/three','mirror3')])
        with self.assertRaisesRegex(ValueError, 'Unverified all-mirror layout'):
            identified_figure_plan(spec)
