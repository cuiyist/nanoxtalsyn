from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
from compact_reader_chemical_overlays import PREFIX,compact_overlays,resolve
from build_reader_shards import CHEMICAL_SCHEMA,encoded


class ChemicalOverlayTests(unittest.TestCase):
    def test_exact_same_id_distinct_metadata_not_joined(self):
        with TemporaryDirectory(prefix='chemical-scope-') as tmp:
            root=Path(tmp)
            pinned={}
            originals={}
            for i in range(8):
                path=PREFIX+f'paper-{i}.json'
                # Same registry ID, distinct measured-context display notes.
                entry={'id':'bound-chemical','caption':('scope-two:' if i>3 else 'scope-one:')+' λ ' * 420}
                local={'id':f'precursor-{i}','formula':'Cu₂O'}
                doc={'schema':CHEMICAL_SCHEMA,'registry':{'schemaVersion':2,'entries':[entry,local]},
                     'bindings':{'material':f'sample-{i}'},'solutionContexts':[]}
                raw=encoded(doc)
                p=root/path
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(raw)
                pinned[path]={'sha256':sha256(raw).hexdigest(),'bytes':len(raw)}
                originals[path]=raw
            update,more,stats=compact_overlays(root,pinned)
            self.assertEqual((stats['reconstructed'],stats['entry_objects']),(8,2))
            self.assertGreater(stats['byte_saving'],0)
            objects={p[-6]:json.loads(b) for p,b in more.items()}
            hashes={p[-6]:sha256(b).hexdigest() for p,b in more.items()}
            for causal,raw in update.items():
                self.assertEqual(encoded(resolve(json.loads(raw),objects,hashes)),originals[causal])
            key=next(iter(pinned))
            pinned[key]['sha256']='0'*64
            with self.assertRaises(ValueError):
                compact_overlays(root,pinned)


if __name__=='__main__':
    unittest.main()
