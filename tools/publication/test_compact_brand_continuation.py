"""Offline checks for the two jobs in one verified compact publisher."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ci_site_publish as ci

CI=Path(__file__).resolve().parents[1]/'ci'
sys.path.insert(0,str(CI))
from brand_name_scan import release_paths

SOURCE='a'*40
SITE='b'*40


def dump(path,body):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(body),encoding='utf-8')


class ContinuationTests(unittest.TestCase):
    def test_both_jobs_use_the_same_attempt_receipts_and_live_tree(self):
        with TemporaryDirectory() as temp:
            work=Path(temp); site=work/'site-preview';
            site.mkdir(); (site/'index.html').write_text('public bytes',encoding='utf-8')
            (site/'.git').mkdir()
            sha=ci.rb.tree_digest(site,skip_top={'.git'})
            files={
                'build.json':{'source_commit':SOURCE},
                'push.json':{'source_commit':SOURCE,'site_commit':SITE,'pushed':True},
                'stage.json':{'source_commit':SOURCE,'compact_transport':True,'preview_tree_sha256':sha},
                'receipts/live-verification.json':{'anonymous':True,'passed':True,'verified_site_commit':SITE,
                                                 'pages_deployment':{'deployment_seconds':220}},
                ci.compact.ALLOWLIST.as_posix():{},
                'receipts/live-benchmark-index.json':{},
            }
            for name,value in files.items():dump(work/name,value)
            binding={'schema':'nanoxtalsyn-compact-brand-job/1','source_commit':SOURCE,'site_commit':SITE,
                     'run_id':'441','attempt':'1','file_pins':{n:ci.rb.sha256(work/n) for n in files}}
            dump(work/'receipts/verify-job-handoff.json',binding)
            args=SimpleNamespace(work=work,source=work,source_commit=SOURCE,site_commit=SITE)
            identity={'GITHUB_ACTIONS':'true','GITHUB_RUN_ID':'441','GITHUB_RUN_ATTEMPT':'1'}
            with patch.dict(ci.os.environ,identity),patch.object(ci.rb,'git',return_value=SITE), \
                    patch.object(ci,'scan_published_brand') as scan:
                self.assertEqual(ci.cmd_brand_continuation(args),0)
                scan.assert_called_once()
                self.assertTrue(args.changed_plus_recovery_brand_scan)
                with patch.dict(ci.os.environ,{'GITHUB_RUN_ATTEMPT':'2'}):
                    with self.assertRaises(SystemExit):ci.cmd_brand_continuation(args)
                dump(work/'receipts/live-benchmark-index.json',{'changed':True})
                with self.assertRaises(SystemExit):ci.cmd_brand_continuation(args)
                self.assertEqual(scan.call_count,1)

    def test_failed_predecessor_intake_is_not_lost_from_brand_scope(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp); a=folder/'stage'; b=folder/'live'
            record='data/records/never-served.json'
            manifest={'files':[{'path':'index.html'},{'path':record},{'path':'other.html'}]}
            stage={'files_added':[],'files_changed':['index.html'],
                   'compact_transport':{'intake_delivery':{'intake_files':1}},
                   'compact_intake_verification_paths':[record]}
            args=SimpleNamespace(phase='published',stage_receipt=a,live_receipt=b,recovery_receipt=None)
            dump(a,stage); dump(b,{'checked_changed_files':['index.html',record]})
            self.assertEqual(release_paths(args,manifest),[record,'index.html'])
            dump(b,{'checked_changed_files':['index.html']})
            with self.assertRaises(ValueError):release_paths(args,manifest)
            dump(a,{**stage,'compact_transport':{}})
            with self.assertRaises(ValueError):release_paths(args,manifest)


if __name__=='__main__':unittest.main()
