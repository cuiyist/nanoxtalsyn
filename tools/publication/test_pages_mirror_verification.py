from hashlib import sha256
from io import BytesIO
import unittest

from pages_mirror_verification import MIRROR, verification_groups, verify_mirror_inventory


def pin(body):
    return {'sha256':sha256(body).hexdigest(),'bytes':len(body)}


class PagesMirrorTests(unittest.TestCase):
    def setUp(self):
        self.file='assets/paper-reviews/fixture/figure-2.webp'
        self.body={'.nojekyll':b'', 'index.html':b'index', self.file:b'test image'}
        self.rows={k:pin(v) for k,v in self.body.items()}

    def test_byte_budget_partitions_without_omitting_any_file(self):
        groups=verification_groups(self.rows,limit=10)
        self.assertEqual(set(k for keys,_ in groups for k in keys),set(self.body))
        self.assertEqual(len(groups),2)
        self.assertTrue(all(n<=10 for _,n in groups))
        with self.assertRaisesRegex(ValueError,'unsafe or oversized'):
            verification_groups({**self.rows,'data/recipes.json':pin(b'{}')})

    def test_exhaustive_anonymous_comparison_rejects_a_stale_file(self):
        touched=[]
        def open_(request,timeout):
            self.assertTrue(request.full_url.startswith(MIRROR))
            self.assertIsNone(request.get_header('Authorization'))
            self.assertIsNone(request.get_header('Cookie'))
            path=request.full_url.removeprefix(MIRROR).split('?')[0]
            touched.append(path)
            return BytesIO(self.body[path])
        self.body[self.file]=b'old image'
        result=verify_mirror_inventory(self.rows,site_commit='a'*40,source_commit='b'*40,opener=open_)
        self.assertEqual(set(touched),set(self.rows))
        self.assertFalse(result['passed'])
        self.assertEqual(result['groups'][0]['mismatched'][0]['path'],self.file)
        self.assertTrue(result['anonymous'])
