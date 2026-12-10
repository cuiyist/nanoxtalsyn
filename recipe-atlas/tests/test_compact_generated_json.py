from pathlib import Path
from hashlib import sha256
import json
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from compact_generated_json import compact_generated, compact_json


class GeneratedJsonTests(unittest.TestCase):
    def test_keeps_exact_strings_numbers_keys_and_escapes(self):
        degrees = '°C'.encode('utf-8')
        raw = b'{  "a\\\"b": "two  words \\t \\n ' + degrees + b'",\r\n "decimal": 1.200e+0,  "zero": -0 }\n'
        expected = b'{"a\\\"b":"two  words \\t \\n ' + degrees + b'","decimal":1.200e+0,"zero":-0}\n'
        self.assertEqual(compact_json(raw),expected)
        self.assertEqual(compact_json(expected),expected)
        self.assertEqual(json.loads(raw),json.loads(expected))

    def test_invalid_input_is_not_normalized(self):
        for raw in (b'{"a": fal se}',b'{"a": 1 2}',b'{"a": "x\n y"}',b'{"a": "\xff"}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                compact_json(raw)

    def test_generated_coverage_does_not_touch_canonical_records_or_pinned_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw = b'{\n  "title": "One  two"\n}\n'
            expected = {'data/paper-reviews/paper-a.json','data/dataset-manifest.json'}
            never = {'data/records/exact.json','data/reader-presentation.part2.json',
                     'assets/chemical-registry/registry.json','data/release-snapshot.json'}
            for rel in expected|never:
                path = root/rel
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(raw)
            result = compact_generated(root)
            self.assertEqual(set(result),expected)
            self.assertTrue(all(json.loads(val)==json.loads(raw) for val in result.values()))
            self.assertTrue(all((root/rel).read_bytes()==raw for rel in expected|never))

    def test_whitespace_only_for_native_protocol_binding_keeps_every_link_and_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root/'data/protocol-art-bindings'
            folder.mkdir(parents=True)
            canonical = root/'data/records/binding-a.json'
            canonical.parent.mkdir()
            canonical.write_bytes(b'{"record_id":"binding-a"}\n')
            paths = {k:folder/f'{k}.json' for k in ('binding-a','legacy-b','stale-c')}
            native = {'record_id':'binding-a','source_record_sha256':sha256(canonical.read_bytes()).hexdigest(),'bindings':[
                {'operation_id':'s01','asset_path':'assets/protocol/binding-a.svg',
                 'asset_sha256':'b'*64,'caption':'Exact  spaces °C','source_locator':'Main PDF, p. 3'}]}
            legacy = {'record_id':'legacy-b','bindings':[]}
            stale = {'record_id':'stale-c','source_record_sha256':'c'*64,'bindings':[]}
            for name, value in zip(paths, (native,legacy,stale), strict=True):
                paths[name].write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
            result = compact_generated(root)
            self.assertEqual(list(result),['data/protocol-art-bindings/binding-a.json'])
            self.assertEqual(json.loads(next(iter(result.values()))),native)
            self.assertEqual(json.loads(paths['legacy-b'].read_bytes()),legacy)
            self.assertEqual(json.loads(paths['stale-c'].read_bytes()),stale)
            self.assertIn(b'Exact  spaces',next(iter(result.values())))

    def test_native_protocol_binding_refuses_misplaced_record(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            file = root/'data/protocol-art-bindings/right.json'
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps({'bindings':[],'record_id':'wrong','source_record_sha256':'a'*64}),
                            encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Malformed generated protocol bindings'):
                compact_generated(root)
