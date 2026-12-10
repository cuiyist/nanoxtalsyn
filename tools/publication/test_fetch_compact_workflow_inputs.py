from copy import deepcopy
import unittest

from fetch_compact_workflow_inputs import SCHEMA, part


class CompactInputTrustTests(unittest.TestCase):
    def setUp(self):
        self.source='a'*40
        known=['figure-plan.json','artifact-index.json','mirror-deployments.json','browser-plan.json','compact-primary-figures-01.zip']
        self.manifest={'schema':SCHEMA,'source_commit':self.source,
                       'files':{name:{'bytes':100,'sha256':'b'*64} for name in known}}

    def test_exact_public_media_and_control_names_only(self):
        self.assertEqual(part(self.manifest,self.source),self.manifest['files'])
        for name in ('../notes.json','08.pdf','primary-materials.zip','unreleased-private-figure.png'):
            with self.subTest(name=name):
                hold=deepcopy(self.manifest);hold['files'][name]={'bytes':100,'sha256':'c'*64}
                with self.assertRaisesRegex(ValueError,'exact named'):part(hold,self.source)

    def test_source_and_download_limits_fail_closed(self):
        with self.assertRaisesRegex(ValueError,'exact named'):part(self.manifest,'d'*40)
        self.manifest['files']['compact-primary-figures-01.zip']['bytes']=65_000_001
        with self.assertRaisesRegex(ValueError,'sizes or pins'):part(self.manifest,self.source)


if __name__=='__main__':unittest.main()
