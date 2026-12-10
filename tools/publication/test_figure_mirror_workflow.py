from pathlib import Path
import unittest

from pages_budget import DEPLOY_STEP, MAX_DEPLOY_SECONDS


class FigureMirrorWorkflowTests(unittest.TestCase):
    workflow = (Path(__file__).parent/'figure_mirror_pages_workflow.yml').read_text(encoding='utf-8')

    def test_manual_exact_commit_and_boundary_before_upload(self):
        body = self.workflow
        events = body.split('\non:\n',1)[1].split('\npermissions:',1)[0]
        self.assertIn('workflow_dispatch:',events)
        for not_authorized in ('pull_request:', 'push:', 'schedule:', 'workflow_run:'):
            self.assertNotIn(not_authorized,events)
        for required in ("github.repository == 'cuiyist/nanoxtalsyn2'", "github.repository == 'cuiyist/nanoxtalsyn3'", "github.ref == 'refs/heads/main'",
                         'git rev-parse HEAD', 'persist-credentials: false', 'asset-rights-registry.json'):
            self.assertIn(required,body)
        self.assertIn('--repo "$RELEASE_REPO"',body)
        self.assertIn("p.get('repo') != os.environ['RELEASE_REPO']",body)
        previous = -1
        for checkpoint in ('Export through the exact stock public boundary','Check complete candidate branding inventory',
                           'Check exact mirror payload byte budget','uses: actions/upload-pages-artifact@v3',
                           'needs: validate',DEPLOY_STEP):
            position = body.index(checkpoint)
            self.assertGreater(position,previous)
            previous = position
        self.assertIn(f'timeout: {MAX_DEPLOY_SECONDS*1000}',body)
