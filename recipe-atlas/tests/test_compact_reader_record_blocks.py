from hashlib import sha256
import base64
import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_reader_shards import encoded
from compact_reader_record_blocks import BUCKET,compact_record_views, pack_bucket_transports, ref, resolve_record
import json


class SharedRecordBlocksTests(unittest.TestCase):
    def test_every_referenced_record_roundtrips_and_unique_blocks_stay_inline(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            records={}
            originals={}
            for r in range(5):
                key=f'data/reader/records/paper-{r}.json'
                value={'source_id':'p','figures':[{'large':('abc'+str(r))*250}],
                       'general_background':[{'large':'same repeat'*250}]}
                raw=encoded(value)
                p=root/key
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(raw)
                records[key]={'bytes':len(raw),'sha256':sha256(raw).hexdigest()}
                originals[key]=raw
            changed, buckets, report=compact_record_views(root,records)
            decoded={path.rsplit('-',1)[1][0]:json.loads(contents) for path,contents in buckets.items()}
            self.assertEqual(changed.keys(),records.keys())
            self.assertGreater(report['net_reader_bytes_saved'],0)
            self.assertEqual(report['exact_reconstructions'],5)
            for path,raw in changed.items():
                view=json.loads(raw)
                self.assertIn('large',view['view']['figures'][0])
                self.assertEqual(encoded(resolve_record(view,decoded)),originals[path])

    def test_internal_bucket_expands_to_byte_identical_original_and_rejects_wrong_identity(self):
        field=[{'id':'exact','original':'reference figure and citation'*500}]
        key=ref(encoded(field))
        rel='data/reader/records/_shared-blocks-'+key[0]+'.json'
        body=encoded({'schema':BUCKET,'blocks':{key:field}})
        wire,summary=pack_bucket_transports({rel:body})
        self.assertEqual(summary,{'packed':1,'bytes_saved':len(body)-len(wire[rel])})
        pinned=json.loads(wire[rel])
        self.assertEqual(gzip.decompress(base64.b64decode(pinned['gzip'])),body)
        self.assertEqual(pinned['sha256'],sha256(body).hexdigest())
        self.assertEqual(pinned['path'],rel)
        with self.assertRaisesRegex(ValueError,'Only exact generated Reader'):
            pack_bucket_transports({'data/records/saved.json':body})
        with self.assertRaisesRegex(ValueError,'stable block identity'):
            pack_bucket_transports({rel:encoded({'schema':BUCKET,'blocks':{key:[]}})})


if __name__=='__main__':
    unittest.main()
