from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
import unittest


ATLAS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ATLAS/'scripts'))
from compact_inventory_tables import ANCHORS,LOADER,MODULE,project

spec=importlib.util.spec_from_file_location('exact_inventory_table_brand_test',ATLAS.parent/'tools/ci/brand_name_scan.py')
n6=importlib.util.module_from_spec(spec)
spec.loader.exec_module(n6)


def fixture():
    material=b'<tr><td><a href="material.html?id=example-124abc">Example compound</a></td>'+b'<td>12</td>'*3+b'</tr>'
    paper=(b'<tr><td><a href="paper.html?id=paper-123456">Example citation</a><small>2020 &middot; '
           b'<a href="https://doi.org/10.1002/(SICI)0000&lt;1::AID-PAPER&gt;">Example DOI</a></small><small>Selected</small></td>'
           +b'<td>12</td>'*6+b'</tr>')
    segments=[b'<section>'+h+b'<table><tbody>'+row*24+b'</tbody></table></section>'
              for h,row in zip(ANCHORS,(material,paper),strict=True)]
    return b'<html><body>'+b''.join(segments)+b'<a href="data/inventory-summary.json">Existing JSON</a></body></html>'


class InventoryTransportTest(unittest.TestCase):
    def test_both_tables_exact_and_direct_json_stays(self):
        original=fixture();packed,counts=project(original,{LOADER:{}})
        self.assertEqual(n6.packed_inventory_tables('inventory.html',packed),original)
        self.assertIsNone(n6.packed_inventory_tables('inventory.html',original))
        self.assertEqual(counts['rows'],[24,24])
        self.assertEqual(counts['original_sha256'],sha256(original).hexdigest())
        self.assertGreater(counts['bytes_saved'],0)
        self.assertEqual(packed.count(b'href="data/inventory-summary.json"'),3)

    def test_adjacent_count_cells_keep_all_rows_and_bounds(self):
        original=fixture()
        short=original.replace(b'<td>12</td>'*6,b'<td>12'*6+b'</td>')
        short=short.replace(b'<td>12</td>'*3,b'<td>12'*3+b'</td>')
        self.assertEqual(len(original)-len(short),24*(2+5)*5)
        packed,stats=project(short,{LOADER:{}})
        self.assertEqual(stats['rows'],[24,24])
        self.assertEqual(n6.packed_inventory_tables('inventory.html',packed),short)
        for wrong in (b'<td>text',b'<td>01',b'<td>12</td>',b'<td id="n">12',b''):
            with self.subTest(wrong=wrong):
                with self.assertRaises(ValueError):
                    project(short.replace(b'<td>12',wrong,1),{LOADER:{}})
        for anchor,limit in zip(ANCHORS,(200_000,1_600_000),strict=True):
            start=short.index(b'<tbody>',short.index(anchor))+len(b'<tbody>')
            end=short.index(b'</tbody>',start)
            padded=short[:start]+b' '*(limit-(end-start))+short[start:]
            with self.assertRaisesRegex(ValueError,'native size bound'):
                project(padded,{LOADER:{}})

    def test_scanner_rejects_wrong_page_fallback_slot_and_integrity(self):
        small,_=project(fixture(),{LOADER:{}})
        bad=(('index.html',small),('inventory.html',small.replace(MODULE,b'')),
             ('inventory.html',small.replace(b'data-count="24"',b'data-count="23"',1)),
             ('inventory.html',small.replace(b'data-compact-inventory-table="0"',b'data-compact-inventory-table="1"',1)),
             ('inventory.html',small.replace(b'href="data/inventory-summary.json"',b'href="data/wrong.json"',1)))
        for name,body in bad:
            with self.subTest(name=name, test=sha256(body).hexdigest()):
                with self.assertRaises(ValueError): n6.packed_inventory_tables(name,body)

    def test_ordinary_writer_only_accepts_known_rows_and_links(self):
        raw=fixture()
        for bad in (raw.replace(b'https://doi.org/',b'https://example.com/',1),
                    raw.replace(b'<td>12</td>',b'<td colspan="2">12</td>',1),
                    raw.replace(b'<td>12</td>',b'',1),
                    raw.replace(b'data/inventory-summary.json',b'data/wrong.json',1)):
            with self.subTest(test=sha256(bad).hexdigest()):
                with self.assertRaises(ValueError): project(bad,{LOADER:{}})


if __name__=='__main__': unittest.main()
