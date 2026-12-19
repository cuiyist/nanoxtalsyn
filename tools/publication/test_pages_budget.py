"""Boundary tests for the additional Pages size and deployment-time controls."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from pages_budget import DEPLOY_STEP, deploy_seconds, enforce_workflow_budget, stage_budget


class PagesBudgetTest(unittest.TestCase):
    def test_exact_boundary_including_hidden_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'index.html').write_bytes(b'1234')
            (root/'.nojekyll').write_bytes(b'5')
            self.assertEqual(stage_budget(root, 5), {'published_bytes':5,'published_files':2,'max_published_bytes':5})
            with self.assertRaisesRegex(ValueError, 'exceeds 4'):
                stage_budget(root, 4)

    def test_empty_payload_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, 'has no files'):
            stage_budget(Path(temp))

    def job(self):
        return {'id':123,'name':'deploy','run_id':456,'run_attempt':3,'head_sha':'a'*40,
                'status':'completed','conclusion':'success','steps':[
                    {'name':'Set up job','status':'completed','conclusion':'success',
                     'started_at':'2026-12-08T00:00:00Z','completed_at':'2026-12-08T00:00:30Z'},
                    {'name':DEPLOY_STEP,'status':'completed','conclusion':'success',
                     'started_at':'2026-12-08T00:01:00Z','completed_at':'2026-12-08T00:06:00Z'},
                ]}

    def elapsed(self, jobs):
        return deploy_seconds(jobs,run_id=456,attempt=3,site_commit='a'*40)

    def test_strictly_under_ten_minutes_counts_only_the_deploy_step(self):
        job = self.job()
        for seconds in (299, 300, 301, 599, 600, 601):
            minutes, remainder = divmod(seconds + 60, 60)
            job['steps'][1]['completed_at'] = f'2026-12-08T00:{minutes:02d}:{remainder:02d}Z'
            if seconds < 600:
                self.assertEqual(self.elapsed([job])['deployment_seconds'], seconds)
            else:
                with self.assertRaisesRegex(ValueError,f'took {seconds} seconds; must be under 600 seconds'):
                    self.elapsed([job])

    def test_rejects_other_attempt_commit_failed_duplicated_or_incomplete_step(self):
        for edits in ({'run_attempt':2},{'head_sha':'b'*40},{'run_id':455}):
            with self.assertRaises(ValueError):
                self.elapsed([{**self.job(),**edits}])
        with self.assertRaises(ValueError):
            self.elapsed([self.job(),self.job()])
        for edits in ({'conclusion':'failure'},{'completed_at':None},{'completed_at':'2026-12-08T00:00:00Z'}):
            job = deepcopy(self.job())
            job['steps'][1].update(edits)
            with self.assertRaises(ValueError):
                self.elapsed([job])

    def test_only_two_exact_workflow_insertions_and_conflicts_fail(self):
        config = (b'      - name: Build a fresh, allowlisted public stage\n'
                  b'        run: python tools/mattersyn-release/export_release.py\n\n'
                  b'      - name: Upload only the validated stage\n'
                  b'        uses: actions/upload-pages-artifact@v3\n'
                  b'        with:\n'
                  b'          path: ${{ runner.temp }}/mattersyn-site-stage\n'
                  b'      - name: Deploy the validated Pages artifact\n'
                  b'        id: deployment\n'
                  b'        uses: actions/deploy-pages@v4\n')
        altered = enforce_workflow_budget(config)
        self.assertEqual(enforce_workflow_budget(altered),altered)
        self.assertIn(b'python tools/mattersyn-release/export_release.py',altered)
        self.assertIn(b'          timeout: 600000\n',altered)
        old = altered.replace(b'timeout: 600000',b'timeout: 300000')
        self.assertEqual(enforce_workflow_budget(old), altered)
        self.assertEqual(enforce_workflow_budget(old.replace(b'\n',b'\r\n')), altered.replace(b'\n',b'\r\n'))
        self.assertIn(b'total > 900000000',altered)
        self.assertLess(altered.index(b'Check validated Pages payload'),altered.index(b'Upload only the validated stage'))
        with self.assertRaises(ValueError):
            enforce_workflow_budget(config+b'        with:\n          timeout: 600000\n')
        with self.assertRaises(ValueError):
            enforce_workflow_budget(config.replace(b'actions/deploy-pages@v4',b'actions/deploy-pages@future'))


if __name__=='__main__':
    unittest.main()
