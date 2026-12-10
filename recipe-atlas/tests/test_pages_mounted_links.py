from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit

from check_site import local_target


class MountedLinkTests(unittest.TestCase):
    def test_custom_404_still_checks_the_real_script_and_landing_page(self):
        with TemporaryDirectory() as d:
            dist=Path(d).resolve()
            nested=dist/'assets'/'old-figure.png'
            self.assertEqual(local_target(dist,nested,urlsplit('/nanoxtalsyn-site/')),dist/'index.html')
            script=local_target(dist,nested,urlsplit('/nanoxtalsyn-site/legacy-delivery.mjs?v=0.56.0'))
            self.assertEqual(script,dist/'legacy-delivery.mjs')
            self.assertFalse(script.exists())
            script.touch()
            self.assertTrue(script.exists())

    def test_mount_requires_its_exact_own_path_prefix(self):
        with TemporaryDirectory() as d:
            dist=Path(d).resolve()
            page=dist/'records/example.html'
            self.assertEqual(local_target(dist,page,urlsplit('/nanoxtalsyn-site-old/app.mjs')),
                             dist/'nanoxtalsyn-site-old/app.mjs')
            self.assertEqual(local_target(dist,page,urlsplit('data%20sheet.json#notes')),
                             dist/'records/data sheet.json')
            self.assertEqual(local_target(dist,page,urlsplit('#notes')),page)


if __name__=='__main__':
    unittest.main()
