from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
import unittest


ATLAS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ATLAS/'scripts'))
from compact_dataset_table import LOADER, LOADER_HTML, project

spec=importlib.util.spec_from_file_location('exact_pair_table_brand_test',ATLAS.parent/'tools/ci/brand_name_scan.py')
n6=importlib.util.module_from_spec(spec)
spec.loader.exec_module(n6)


URL=(b'https://github.com/cuiyist/nanoxtalsyn-site/releases/download/data-'+b'a'*40+
     b'/recipe-structure-pairs-and-training-exports.zip')
BEGIN=(b'<!doctype html><html><body><a class="data-download" href="'+URL+
       b'">Download all counted pairs and source locators</a><details class="pair-row-browser"><summary>Browse</summary>'
       b'<table><tbody>')
END=b'</tbody></table></details><a href="data/dataset-manifest.json" download>Manifest</a></body></html>'


def original(extra=b''):
    return BEGIN+b''.join(b'<tr><td><a href="records/entry-'+str(i).encode()+b'.html">Stored record</a><small>Details &amp; methods</small></td>'
                          b'<td>Product '+extra+b'</td><td>Pair comments</td><td>Partial</td></tr>' for i in range(36))+END


class NativeCompactDatasetTableTest(unittest.TestCase):
    def test_exact_reconstruction_and_no_script_uses_the_real_release(self):
        raw=original(); small, proof=project(raw,{LOADER:{}})
        self.assertEqual(n6.packed_pair_table('dataset.html',small),raw)
        self.assertTrue(proof['bytes_saved']>0)
        self.assertEqual(proof['rows'],36)
        self.assertEqual(proof['original_sha256'],sha256(raw).hexdigest())
        self.assertEqual(small.count(URL),2)
        self.assertEqual(small.count(b'data/dataset-manifest.json'),1)
        self.assertIsNone(n6.packed_pair_table('dataset.html',raw))

    def test_requires_existing_loader_and_archive(self):
        for raw,files in ((original(),{}),(original().replace(URL,b'data/reader-collection.json'),{LOADER:{}}),
                          (original().replace(URL,URL.replace(b'github.com',b'example.com')),{LOADER:{}})):
            with self.subTest():
                with self.assertRaises(ValueError):project(raw,files)

    def test_unexpected_rows_do_not_pack(self):
        for bad in (b'<a href="javascript:bad()">bad</a>', b'<small onclick="bad()">bad</small>', b'<td/><td>',
                    b'<script>bad()</script>', b'Unscoped raw text', b'<a href="records/../other.html">bad</a>',
                    b'<a href="records/duplicate.html">duplicate links</a>'):
            raw=original().replace(b'<small>Details &amp; methods</small>',bad,1) if bad!=b'Unscoped raw text' else BEGIN+bad+END
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):project(raw,{LOADER:{}})

    def test_wrong_scope_or_tampered_fallback_size_and_checksum_are_rejected(self):
        packed,_=project(original(),{LOADER:{}})
        with self.assertRaises(ValueError):n6.packed_pair_table('inventory.html',packed)
        for candidate in (packed.replace(LOADER_HTML,b'',1),packed.replace(URL,URL.replace(b'a'*40,b'b'*40),1),
                          packed.replace(b'data-length="',b'data-length="9',1),packed.replace(b'data-count="36"',b'data-count="35"')):
            with self.subTest():
                with self.assertRaises(ValueError):n6.packed_pair_table('dataset.html',candidate)

    def test_expanded_brand_classification_detects_hidden_violation(self):
        raw=original(b'MatterSyn'); packed,_=project(raw,{LOADER:{}})
        ordinary=lambda r:n6.classify('dataset.html',r,{}, {}, {})[0]['anything_else']
        self.assertEqual(ordinary(packed),0)
        self.assertEqual(ordinary(n6.packed_pair_table('dataset.html',packed)),36)


if __name__=='__main__':unittest.main()
