#!/usr/bin/env python3
"""Build, check and publish the NanoXtalSyn site from GitHub Actions.

This is the GitHub-hosted counterpart of `release_batch.py`. It runs the same
build commands and release checks, in the same order, and reuses that helper's
functions, so the site is built exactly as the local release builds it:

  build   1. make_runtime_snapshot.py binds the clean source commit
          2. build_release.py --candidate (complete build and every build test/check)
          3. prepare_allowlist.py derives the site allowlist from the candidate
          4. build_release.py with --gate/--allowlist/--policy (final gated build)
          5. the final tree must equal the candidate tree byte for byte
  stage   6. the exact site tree: final dist + the site's own control paths
             (.github, tools, .gitattributes) + refreshed .release-control
             (release_batch.stage_controls)
          7. the site boundary gate (export_release.py from the site's own tools,
             as the site's Pages workflow runs it)
          8. comparison with nanoxtalsyn-site main by Git blob id, using a blobless
             clone without checkout, so the site's 4.7 GB is never downloaded
  push    9. one ordinary commit on top of the site's main, pushed without force.
             Nothing is pushed when nothing changed; a moved site main fails.
  verify 10. wait for the site's Pages run, then release_batch.verify_live
             (the local release's anonymous live check)

`compare` (dry run) classifies every difference between the staged tree and the
site's main without printing file contents. Paper text is never read.
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'ci'))
import release_batch as rb  # noqa: E402  (same directory; reuses the local release helpers)
from brand_name_scan import PacedAnonymousFetch, compact_intake_scope
import compact_pages_transport as compact
import compact_served_predecessor as served
from pages_budget import MAX_SITE_BYTES, MAX_DEPLOY_SECONDS, deploy_seconds, stage_budget
from repository_names import (SOURCE_REPO, SITE_REPO, SITE_URL, PAGES_WORKFLOW_NAME,
                              SITE_PUBLISH_WORKFLOW_NAME, LEGACY_SITE_PUBLISH_WORKFLOW_NAME)

RAW_INPUT_DIRS = ('scripts', 'templates', 'data', 'static', 'tests')
REFRESHED_CONTROLS = ('site-allowlist.json', 'asset-rights-registry.json', 'site-policy.json')
PAGES_WORKFLOW = PAGES_WORKFLOW_NAME
ZERO_OID = '0' * 40
TIMESTAMP = re.compile(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?')
DIST = Path('final/project/recipe-atlas/dist')


def log(message):
    print(f'[{dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")}] {message}', flush=True)


def fail(message):
    print(f'::error::{message}', flush=True)
    raise SystemExit(1)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def step(name, cmd, cwd=None):
    """Run one release command, log its duration, and fail with its output tail."""
    started = time.monotonic()
    log(f'start: {name}')
    rb.run(cmd, cwd=cwd)
    log(f'done: {name} ({time.monotonic() - started:.0f} s)')


def git(repo, *args, env=None, input=None):
    result = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, env=env, input=input)
    if result.returncode:
        fail(f'git {" ".join(args[:3])} failed: {result.stderr.decode("utf-8", "replace")[-2000:]}')
    return result.stdout.decode('utf-8')


def ls_tree(repo, rev='HEAD'):
    """path -> (mode, oid) from tree objects only; a blobless clone needs no blob for this."""
    out = {}
    for item in git(repo, 'ls-tree', '-r', '-z', '--full-tree', rev).split('\0'):
        if item:
            meta, path = item.split('\t', 1)
            mode, kind, oid = meta.split()
            if kind == 'blob':
                out[path] = (mode, oid)
    return out


def hash_objects(repo, paths, write=False):
    """Raw Git blob ids of local files (no filters), one git process for all files."""
    if not paths:
        return []
    args = ['hash-object', '--no-filters', '--stdin-paths'] + (['-w'] if write else [])
    out = git(repo, *args, input=('\n'.join(str(p) for p in paths) + '\n').encode('utf-8')).split()
    if len(out) != len(paths):
        fail('git hash-object returned the wrong number of ids')
    return out


def link_tree(source, destination):
    """Hard-link copy (no extra disk); falls back to a byte copy across filesystems."""
    def link(src, dst):
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)
    shutil.copytree(source, destination, copy_function=link)


def diff_trees(preview, site):
    """Return (rows, added, changed, removed) for the staged tree against the site's HEAD."""
    head = ls_tree(site)
    files = rb.tree_files(preview)
    names = sorted(files)
    oids = dict(zip(names, hash_objects(site, [files[n] for n in names])))
    rows, added, changed = {}, [], []
    for name in names:
        before = head.get(name)
        mode = before[0] if before else '100644'
        rows[name] = (mode, oids[name])
        if before is None:
            added.append(name)
        elif before[1] != oids[name]:
            changed.append(name)
    removed = sorted(set(head) - set(files))
    return rows, added, changed, removed


# --------------------------------------------------------------------- build
def cmd_build(a):
    src, work = a.source.resolve(), a.work.resolve()
    if work == src or work.is_relative_to(src):
        fail('--work must be outside the source checkout')
    if rb.git(src, 'status', '--porcelain', '--untracked-files=all'):
        fail(f'source checkout is not clean: {src}')
    commit = rb.git(src, 'rev-parse', 'HEAD')
    if a.expect_commit and commit != a.expect_commit:
        fail(f'source checkout is {commit}, expected {a.expect_commit}')
    work.mkdir(parents=True, exist_ok=False)
    receipts = work / 'receipts'
    receipts.mkdir()
    py = sys.executable
    snap = work / 'snapshot.json'
    step('runtime snapshot', [py, src / 'recipe-atlas/scripts/make_runtime_snapshot.py', '--root', src,
                              '--blueprint', src / 'publication/build-inputs.json', '--output', snap], cwd=src)
    common = ['--snapshot', snap, '--registry', src / 'publication/asset-rights-registry.json',
              '--artifact-transform', src / 'tools/publication/source_link_artifacts.py']
    step('candidate build and build checks',
         [py, src / 'recipe-atlas/scripts/build_release.py', '--candidate', '--output', work / 'candidate', *common], cwd=src)
    cand = work / 'candidate/project/recipe-atlas/dist'
    candidate_hash = rb.tree_digest(cand)
    allow = work / 'site-allowlist.json'
    step('site allowlist from the candidate',
         [py, src / 'tools/publication/prepare_allowlist.py', '--root', cand,
          '--guard', src / 'tools/mattersyn-release/public_release_guard.py',
          '--policy', src / 'publication/public-release-policy.json',
          '--registry', src / 'publication/asset-rights-registry.json', '--repo', 'mattersyn-site',
          '--source-commit', commit, '--release-id', a.release_id, '--reviewer', a.reviewer, '--out', allow], cwd=src)
    shutil.copyfile(work / 'candidate/candidate-manifest.json', receipts / 'candidate-manifest.json')
    # The candidate's digest is kept; its bytes are removed before the final build
    # so the runner never holds two complete builds at once.
    shutil.rmtree(work / 'candidate')
    step('final gated build and build checks',
         [py, src / 'recipe-atlas/scripts/build_release.py', '--output', work / 'final', *common,
          '--gate', src / 'tools/mattersyn-release/gate.py', '--allowlist', allow,
          '--policy', src / 'publication/public-release-policy.json'], cwd=src)
    final = work / DIST
    final_hash = rb.tree_digest(final)
    if final_hash != candidate_hash:
        fail('final build differs from the candidate build; stop and investigate')
    log(f'final build equals the candidate: {final_hash}')
    for name in ('release-manifest.json', 'boundary-report.json'):
        if (work / 'final' / name).is_file():
            shutil.copyfile(work / 'final' / name, receipts / f'final-{name}')
    for name in RAW_INPUT_DIRS:  # copied build inputs; every later step reads only dist
        shutil.rmtree(work / 'final/project/recipe-atlas' / name, ignore_errors=True)
    rb.write_json(work / 'build.json', {
        'schema': 'mattersyn-ci-site-build/1', 'source_commit': commit, 'release_id': a.release_id,
        'reviewer': a.reviewer, 'candidate_tree_sha256': candidate_hash, 'final_tree_sha256': final_hash,
        'allowlist_sha256': rb.sha256(allow), 'built_at': rb.now()})
    return 0


LIVE_REVERIFICATION_INPUT = Path('publication/live-reverification-scope.json')
LIVE_REVERIFICATION_RECEIPT = Path('receipts/live-reverification-scope.json')


def compact_recovery_files(work, full):
    """A recovery URL must survive on the primary host at its original path.

    Reader buckets are generated during compaction, after the full build.
    select_at_stage and reopen_for_verify independently bind the actual
    primary bytes to the approved assembly on the two sides of the push.
    """
    primary = work / compact.PAYLOAD
    if not primary.is_dir() or primary.resolve(strict=True) != primary:
        fail('Missing or redirected compact recovery payload')
    original = rb.tree_files(full)
    published = rb.tree_files(primary)
    paths = original.keys() & published.keys()
    for key in published.keys() - original.keys():
        if (re.fullmatch(r'data/reader/records/_shared-blocks-[0-9a-f]\.json', key)
                and published[key].resolve(strict=True) == published[key]):
            paths.add(key)
    return paths


def replay_workflow_parent(site, full, rows, scope_file, site_base, parent, build):
    """Historical dry run: a timeout-only commit sits above the last verified publication."""
    if (build['source_commit'] != '3ff9063058afaaa50a5f89e5e7e74393980f46b6' or
            site_base != '6f1df11a57429123b6115769246e53811c596301' or
            parent != '080ead027da634913554c55e86cc5055fb875820' or
            rb.sha256(scope_file) != '8daf78b94d720d15ea5f27e363527a7b6113767e8f6de58373b5d852bcc497b2'):
        fail('Historical dry run recovery scope does not bind the original first parent')
    scope = read_json(scope_file)
    workflow = '.github/workflows/pages.yml'
    def raw(*args):
        return subprocess.check_output(['git', '-C', str(site), *args])
    parents = re.findall(rb'^parent ([a-f0-9]{40})$', raw('cat-file', 'commit', parent).split(b'\n\n', 1)[0], re.M)
    before = raw('show', parent + ':' + workflow)
    after = raw('show', site_base + ':' + workflow)
    if (parents != [scope['prior_site_commit'].encode('ascii')] or
            raw('diff', '--name-only', parent, site_base).splitlines() != [workflow.encode('ascii')] or
            before.count(b'timeout: 300000') != 1 or after != before.replace(b'timeout: 300000', b'timeout: 600000')):
        fail('Historical dry run must bind the exact timeout-only change and the original parent')

    # Stock distributions omit the generated Reader buckets. Reconstruct them
    # with the checked-out historical algorithm and require exact Site bytes.
    missing = set(scope['required_paths']) - set(rows)
    if not missing or not all(re.fullmatch(r'data/reader/records/_shared-blocks-[0-9a-f]\.json', p) for p in missing):
        fail('Unexpected historical inputs missing from the gated stock build')
    manifest = read_json(full.parents[2] / 'release-manifest.json')
    if manifest['source_commit'] != build['source_commit']:
        fail('Unbound historical manifest')
    scripts = scope_file.parents[1] / 'recipe-atlas/scripts'
    sys.path.insert(0, str(scripts))
    try:
        import compact_reader_record_blocks as block
        if Path(block.__file__).resolve() != scripts / 'compact_reader_record_blocks.py':
            fail('Historical compactor was not sourced from the replay checkout')
        pins = {r['path']: {k: r[k] for k in ('bytes', 'sha256')} for r in manifest['files']}
        _, exact, _ = block.compact_record_views(full, pins)
        generated, _ = block.pack_bucket_transports(exact)
    finally:
        sys.path.pop(0)
    for path in sorted(missing):
        if path not in generated or raw('show', site_base + ':' + path) != generated[path]:
            fail('Historical recovery block does not reproduce the published bytes')
    return scope['prior_site_commit'], set(rows) | missing


def validate_live_reverification_scope(value, built_paths, site_base_commit):
    """Retain a reviewed prior mandatory probe set; current build hashes still win."""
    if not isinstance(value, dict) or value.get('schema') != 'MatterSyn-live-reverification-scope/1':
        fail('invalid live reverification scope schema')
    for key in ('prior_source_commit', 'prior_site_commit'):
        if not isinstance(value.get(key), str) or not re.fullmatch(r'[0-9a-f]{40}', value[key]):
            fail('invalid prior live reverification commit')
    if value['prior_site_commit'] != site_base_commit:
        fail('live reverification scope does not name this staged Site base')
    if type(value.get('prior_publisher_run')) is not int or value['prior_publisher_run'] <= 0:
        fail('invalid prior publisher run')
    if not isinstance(value.get('prior_receipt_sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', value['prior_receipt_sha256']):
        fail('invalid prior live receipt digest')
    paths = value.get('required_paths')
    if (not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths)
            or len(paths) != len(set(paths))
            or any(p not in built_paths or p.split('/')[0] in rb.SITE_CONTROL for p in paths)):
        fail('live reverification paths must name unique built files')
    return paths


def carry_live_reverification_scope(source, work, built_paths, site_base_commit):
    path = source / LIVE_REVERIFICATION_INPUT
    if not path.is_file():
        return None
    raw = path.read_bytes()
    validate_live_reverification_scope(json.loads(raw), built_paths, site_base_commit)
    target = work / LIVE_REVERIFICATION_RECEIPT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return {'receipt': LIVE_REVERIFICATION_RECEIPT.as_posix(), 'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest()}


def read_live_reverification_scope(stage, work, built_paths):
    binding = stage.get('live_reverification_scope')
    if binding is None:
        if (work / LIVE_REVERIFICATION_RECEIPT).exists():
            fail('carried live reverification receipt is missing its stage binding')
        return [], None
    if not isinstance(binding, dict) or binding.get('receipt') != LIVE_REVERIFICATION_RECEIPT.as_posix():
        fail('invalid live reverification receipt binding')
    raw = (work / LIVE_REVERIFICATION_RECEIPT).read_bytes()
    if len(raw) != binding.get('bytes') or hashlib.sha256(raw).hexdigest() != binding.get('sha256'):
        fail('live reverification receipt bytes changed after staging')
    value = json.loads(raw)
    paths = validate_live_reverification_scope(value, built_paths, stage['site_base_commit'])
    return paths, {'receipt_sha256': binding['sha256'],
                   **{key: value[key] for key in ('prior_source_commit', 'prior_site_commit', 'prior_publisher_run', 'prior_receipt_sha256')}}


# --------------------------------------------------------------------- stage
def check_git_blob_sizes(root, limit=100 * 1024 * 1024):
    """Fail before staging/pushing any file GitHub cannot accept, including controls."""
    oversized = [(rel, path.stat().st_size) for rel, path in rb.tree_files(root).items()
                 if path.stat().st_size > limit]
    if oversized:
        fail('Site files exceed the Git blob limit: ' + ', '.join(f'{p} ({n} bytes)' for p, n in sorted(oversized)))


def scan_complete_compact(src, work, payload, allowlist, binding):
    """Run the same Actions-only full candidate scan on the compact delivery bytes."""
    manifest = work / 'receipts/compact-candidate-brand-input.json'
    result = work / 'receipts/compact-candidate-brand.json'
    stock = read_json(allowlist)
    rb.write_json(manifest, {'schema':'mattersyn-unapproved-build-candidate/1',
                             'source_commit':binding['source_commit'],'files':stock['files']})
    step('check complete compact candidate branding inventory', [
        sys.executable, src / 'tools/ci/brand_name_scan.py', '--scan',
        '--phase', 'candidate', '--root', payload, '--manifest', manifest,
        '--source-blueprint', src / 'publication/build-inputs.json',
        '--identifiers', src / 'tools/ci/brand-name-identifiers.json',
        '--source-commit', binding['source_commit'], '--out', result], cwd=src)
    report = read_json(result)
    if (report.get('phase') != 'candidate' or report.get('scope') != 'full'
            or report.get('passed') is not True or report.get('failure_count') != 0
            or report.get('source_commit') != binding['source_commit']
            or report.get('allowlisted_file_count') != binding['files']):
        fail('Complete compact candidate brand scan did not cover the verified payload')
    return hashlib.sha256(result.read_bytes()).hexdigest()


def compact_new_paper_scope(site, full, work, site_base):
    """Use the normal new-paper comparison plus the exact failed-tip recovery."""
    normal=rb.new_papers(site,full)
    scope_path=work/'compact/control/served-predecessor.json'
    local=json.loads(subprocess.check_output(['git','-C',str(site),'show','HEAD:data/release-snapshot.json']))
    url=served.SITE_URL+'data/release-snapshot.json?release='+site_base
    request=urllib.request.Request(url,headers={'Cache-Control':'no-cache','User-Agent':'NanoXtalSyn-compact-cutover'})
    with urllib.request.urlopen(request,timeout=45) as response:
        served.require(response.status==200 and response.geturl()==url,'Keep the exact normal anonymous Pages origin')
        raw=response.read(2_000_001)
    served.require(len(raw)<=2_000_000,'Invalid served snapshot size')
    current=json.loads(raw)
    if not scope_path.exists():
        served.require(current['source_commit']==local['source_commit'],
                       'Pages is not serving Site Git main; exact predecessor recovery is required')
        return normal,None
    served.require(current['source_commit']!=local['source_commit'],'Do not recover a currently served Site branch')
    scope=json.loads(compact.read_file(work,Path('compact/control/served-predecessor.json')))
    predecessor=subprocess.check_output(['git','-C',str(site),'rev-parse','HEAD^'],text=True).strip()
    paths=subprocess.check_output(['git','-C',str(site),'diff','--name-only','--diff-filter=A','-z',predecessor,site_base,
                                   '--','data/records/']).decode().split('\0')
    run=scope['failed_pages_run']; served.require(type(run) is int and run>0,'Untrusted run identity')
    metadata_url=f'https://api.github.com/repos/{SITE_REPO}/actions/runs/{run}'
    headers={'Accept':'application/vnd.github+json'}
    if token:=os.environ.get('GITHUB_TOKEN'):headers['Authorization']='Bearer '+token
    metadata=json.loads(rb.http_get(metadata_url,headers))
    withheld=served.checked_recovery_scope(scope,site_base,predecessor,raw,metadata,paths)
    pins=json.loads(compact.read_file(work,compact.INTAKE_PINS))
    recovered=served.merge_pending_records(withheld,normal,rb.papers_in(full),pins)
    return recovered,{'last_verified_served_site':predecessor,'failed_tip':site_base,'failed_pages_run':run,
                      'restored_exact_new_record_ids':len(withheld)}


def cmd_stage(a):
    src, work, site = a.source.resolve(), a.work.resolve(), a.site.resolve()
    build = read_json(work / 'build.json')
    if rb.git(src, 'rev-parse', 'HEAD') != build['source_commit']:
        fail('source checkout changed since the build')
    final = work / DIST
    if rb.tree_digest(final) != build['final_tree_sha256']:
        fail('final build changed since it was checked')
    preview = work / 'site-preview'
    if preview.exists():
        fail('site preview already exists')
    site_base = rb.git(site, 'rev-parse', 'HEAD')
    head = ls_tree(site)
    added_papers = None
    payload = final
    allowlist = work / 'site-allowlist.json'
    compact_binding = None
    served_recovery = None
    if getattr(a, 'compact', False):
        if getattr(a, 'replay_existing_site', False):
            fail('Do not use a prospective compact candidate to replay an existing Site')
        recovery_input = src / LIVE_REVERIFICATION_INPUT
        recovery_paths = (validate_live_reverification_scope(
            read_json(recovery_input), compact_recovery_files(work, final), site_base)
            if recovery_input.is_file() else ())
        try:
            added_papers,served_recovery=compact_new_paper_scope(site,final,work,site_base)
            payload, compact_binding = compact.select_at_stage(work, src, build, site_base,
                rb.SITE_CONTROL, recovery_paths, {rid for ids in added_papers.values() for rid in ids})
            allowlist = work / compact.ALLOWLIST
        except (KeyError, OSError, TypeError, ValueError) as exc:
            fail(f'Compact cutover preflight failed: {exc}')
        compact_binding['complete_candidate_brand_sha256'] = scan_complete_compact(
            src, work, payload, allowlist, compact_binding)
    for rel in rb.tree_files(payload):
        if rel.split('/')[0] in rb.SITE_CONTROL:
            fail(f'build output must not contain site control path: {rel}')
    log('assemble the site tree: checked payload (hard links) + site control paths')
    link_tree(payload, preview)
    carried = []
    for path, (mode, oid) in sorted(head.items()):
        top = path.split('/')[0]
        if top not in rb.SITE_CONTROL or top == '.git':
            continue
        if top == '.release-control' and path.split('/', 1)[1] in REFRESHED_CONTROLS:
            continue  # replaced below, exactly as release_batch.stage_controls replaces them
        target = preview / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(subprocess.run(['git', '-C', str(site), 'cat-file', 'blob', oid],
                                          capture_output=True, check=True).stdout)
        carried.append(path)
    rb.stage_controls(src, preview, allowlist, a.sync_gate_tools)
    check_git_blob_sizes(preview)
    rc = preview / '.release-control'
    started = time.monotonic()
    log('start: site boundary gate')
    rb.run([sys.executable, '-B', preview / 'tools/mattersyn-release/export_release.py', '--source-root', preview,
            '--destination', work / 'site-stage', '--allowlist', rc / 'site-allowlist.json',
            '--registry', rc / 'asset-rights-registry.json', '--policy', rc / 'site-policy.json',
            '--repo', 'mattersyn-site', '--manifest-out', work / 'receipts/site-manifest.json',
            '--report-out', work / 'receipts/site-boundary.json'], cwd=preview)
    boundary = read_json(work / 'receipts/site-boundary.json')
    if boundary.get('status') != 'passed':
        fail('site boundary gate did not pass')
    capacity = None
    if not getattr(a, 'replay_existing_site', False):
        try:
            capacity = stage_budget(work / 'site-stage')
        except (OSError, ValueError) as exc:
            fail(str(exc))
    stage_digest = rb.tree_digest(work / 'site-stage')
    shutil.rmtree(work / 'site-stage')  # the gate's copy; its digest is kept
    log(f'done: site boundary gate ({time.monotonic() - started:.0f} s, '
        f'{boundary.get("checked_files")} files checked)')
    rows, added, changed, removed = diff_trees(preview, site)
    if added_papers is None:
        added_papers = rb.new_papers(site, final)
    paper_routes = rb.new_paper_routes(final, added_papers)
    material_routes = rb.new_material_routes(final, added_papers)
    review_routes = sorted({b['route'] for b in paper_routes.values()} |
                           {b['route'] for bs in material_routes.values() for b in bs}) or ['index.html']
    stage = {'schema': 'mattersyn-ci-site-stage/1', 'source_commit': build['source_commit'],
             'release_id': build['release_id'], 'site_base_commit': site_base,
             'preview_tree_sha256': rb.tree_digest(preview), 'site_stage_tree_sha256': stage_digest,
             'carried_site_control_files': carried, 'new_papers': added_papers,
             'paper_routes': paper_routes, 'material_routes': material_routes, 'review_routes': review_routes,
             'files_added': added, 'files_changed': changed, 'files_removed': removed,
             'entries': {p: rows[p] for p in added + changed}}
    if capacity is not None:
        stage['pages_budget'] = capacity
    if compact_binding is not None:
        if (stage['pages_budget']['published_bytes'] != compact_binding['bytes']
                or stage['pages_budget']['published_files'] != compact_binding['files']):
            fail('Independently exported compact payload differs from the checked size/count')
        stage['compact_transport'] = compact_binding
        if compact_binding.get('intake_delivery'):
            stage['compact_intake_verification_paths']=[r['path'] for r in
                json.loads(compact.read_file(work,compact.INTAKE_PINS))['files']
                if r['path'] not in compact_binding['intake_delivery'].get('verified_by_mirror',{})]
            compact_intake_scope(stage, rows)  # Reject an inconsistent split before any Site push.
        if served_recovery:stage['compact_served_predecessor']=served_recovery
    scope_base = site_base
    recovery_rows = rows
    if getattr(a, 'replay_existing_site', False):
        snapshot = json.loads(subprocess.check_output(['git','-C',str(site),'show','HEAD:data/release-snapshot.json']))
        if snapshot.get('source_commit') != build['source_commit']:
            fail('Historical dry run must rebuild the Source of the exact checked-out Site')
        scope_file = src / LIVE_REVERIFICATION_INPUT
        if scope_file.exists() and read_json(scope_file).get('prior_site_commit') != site_base:
            parent = rb.git(site, 'rev-parse', 'HEAD^')
            if read_json(scope_file).get('prior_site_commit') != parent:
                scope_base, recovery_rows = replay_workflow_parent(site, final, rows, scope_file, site_base, parent, build)
            else:
                scope_base = parent
        stage['replay_existing_site'] = True
    recovery = carry_live_reverification_scope(src, work, recovery_rows, scope_base)
    if recovery is not None:
        stage['live_reverification_scope'] = recovery
    rb.write_json(work / 'stage.json', stage)
    rb.write_json(work / 'receipts/review-routes.json', review_routes)
    log(f'site main {site_base[:12]}: {len(added)} added, {len(changed)} changed, {len(removed)} removed; '
        f'{len(added_papers)} new papers, {len(review_routes)} affected routes')
    return 0


# ------------------------------------------------------------------- compare
def _json_differences(old, new, pointer=''):
    """Yield (pointer, timestamp_only) for each differing JSON leaf; values are never returned."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            sub = f'{pointer}/{key}'
            if key not in old or key not in new:
                yield sub, False
            else:
                yield from _json_differences(old[key], new[key], sub)
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for index, (x, y) in enumerate(zip(old, new)):
            yield from _json_differences(x, y, f'{pointer}/{index}')
    elif old != new:
        stamp = isinstance(old, str) and isinstance(new, str) and bool(TIMESTAMP.fullmatch(old)) and bool(TIMESTAMP.fullmatch(new))
        yield pointer or '/', stamp


def _allowlist_difference(old, new):
    keep = ('sha256', 'bytes', 'content_class', 'decision', 'review_status', 'source_refs')
    o = {r['path']: r for r in old.get('files', [])}
    n = {r['path']: r for r in new.get('files', [])}
    differing = sorted(p for p in set(o) & set(n) if any(o[p].get(k) != n[p].get(k) for k in keep))
    return {'top_level_keys_differing': sorted(k for k in set(old) | set(new)
                                               if k != 'files' and old.get(k) != new.get(k)),
            'rows_only_on_site': len(set(o) - set(n)), 'rows_only_in_build': len(set(n) - set(o)),
            'rows_with_different_file_identity_or_class': len(differing), 'examples': differing[:20],
            'reviewer_values_site': sorted({r.get('reviewer', '') for r in o.values()})[:5],
            'reviewer_values_build': sorted({r.get('reviewer', '') for r in n.values()})[:5],
            'note': 'reviewer and reviewed_at are written when an allowlist is prepared'}


def classify(path, old, new):
    if path == '.release-control/site-allowlist.json':
        try:
            diff = _allowlist_difference(json.loads(old), json.loads(new))
        except ValueError:
            diff = None
        if diff is not None:
            same_rows = not (diff['rows_only_on_site'] or diff['rows_only_in_build'] or
                             diff['rows_with_different_file_identity_or_class'] or diff['top_level_keys_differing'])
            return {'class': 'allowlist review stamps only' if same_rows else 'content', **diff}
    try:
        diffs = list(_json_differences(json.loads(old), json.loads(new)))
        content = [p for p, stamp in diffs if not stamp]
        if not content:
            return {'class': 'timestamp-only', 'json_pointers': [p for p, _ in diffs][:20]}
        return {'class': 'content', 'json_pointers': content[:20], 'differing_values': len(content)}
    except ValueError:
        pass
    try:
        if TIMESTAMP.sub('<t>', old.decode('utf-8')) == TIMESTAMP.sub('<t>', new.decode('utf-8')):
            return {'class': 'timestamp-only'}
    except UnicodeDecodeError:
        pass
    return {'class': 'content', 'bytes_site': len(old), 'bytes_build': len(new)}


def cmd_compare(a):
    work, site = a.work.resolve(), a.site.resolve()
    stage = read_json(work / 'stage.json')
    head = ls_tree(site)
    preview = work / 'site-preview'
    details = []
    for path in stage['files_changed'][:a.limit]:
        old = subprocess.run(['git', '-C', str(site), 'cat-file', 'blob', head[path][1]],
                             capture_output=True, check=True).stdout
        details.append({'path': path, **classify(path, old, (preview / path).read_bytes())})
    classes = {}
    for row in details:
        classes[row['class']] = classes.get(row['class'], 0) + 1
    report = {'schema': 'mattersyn-ci-site-comparison/1', 'source_commit': stage['source_commit'],
              'site_commit': stage['site_base_commit'], 'files_compared': len(rb.tree_files(preview)),
              'identical_files': len(rb.tree_files(preview)) - len(stage['files_added']) - len(stage['files_changed']),
              'files_added': stage['files_added'], 'files_removed': stage['files_removed'],
              'files_changed': len(stage['files_changed']), 'changed_classified': len(details),
              'changed_by_class': classes, 'changed': details,
              'build_only_matches_site': not stage['files_added'] and not stage['files_removed'] and
              all(r['class'] in ('timestamp-only', 'allowlist review stamps only') for r in details) and
              len(details) == len(stage['files_changed'])}
    rb.write_json(work / 'receipts/site-comparison.json', report)
    log(f"comparison: {report['identical_files']} identical, {len(report['files_added'])} only in build, "
        f"{len(report['files_removed'])} only on site, {report['files_changed']} differing {classes}")
    return 0


# ---------------------------------------------------------------------- push
def cmd_push(a):
    work, site = a.work.resolve(), a.site.resolve()
    stage = read_json(work / 'stage.json')
    if stage.get('replay_existing_site'):
        fail('A historical dry-run replay cannot publish')
    result = {'schema': 'mattersyn-ci-site-push/1', 'source_commit': stage['source_commit'],
              'site_base_commit': stage['site_base_commit'], 'pushed': False}
    if not (stage['files_added'] or stage['files_changed'] or stage['files_removed']):
        log('website content unchanged; nothing to publish')
        rb.write_json(work / 'push.json', {**result, 'reason': 'unchanged'})
        return 0
    token = os.environ.get(a.token_env, '').strip()
    if not token:
        print(f'::warning::{a.token_env} is not set: the site was built and checked, but nothing was pushed.', flush=True)
        rb.write_json(work / 'push.json', {**result, 'reason': f'{a.token_env} not set'})
        return 0
    preview = work / 'site-preview'
    if rb.tree_digest(preview) != stage['preview_tree_sha256']:
        fail('staged site tree changed after its boundary gate')
    if binding := stage.get('compact_transport'):
        complete_brand = work / 'receipts/compact-candidate-brand.json'
        if (not complete_brand.is_file()
                or hashlib.sha256(complete_brand.read_bytes()).hexdigest() != binding.get('complete_candidate_brand_sha256')):
            fail('Complete compact candidate branding receipt changed after staging')
    check_git_blob_sizes(preview)
    check_staged_pages_budget(stage)
    base = stage['site_base_commit']
    remote = git(site, 'ls-remote', 'origin', 'refs/heads/main').split()
    if not remote or remote[0] != base:
        fail(f'nanoxtalsyn-site main moved during this run (was {base}, now {remote[0] if remote else "missing"}); '
             'nothing was pushed. Re-run this workflow to build on top of the new site main.')
    write = stage['files_added'] + stage['files_changed']
    written = hash_objects(site, [preview / p for p in write], write=True)
    if written != [stage['entries'][p][1] for p in write]:
        fail('staged file bytes changed before the commit')
    env = {**os.environ, 'GIT_INDEX_FILE': str(work / 'site-publish.index')}
    git(site, 'read-tree', base, env=env)
    lines = [f'{stage["entries"][p][0]} {stage["entries"][p][1]}\t{p}' for p in write]
    lines += [f'0 {ZERO_OID}\t{p}' for p in stage['files_removed']]
    git(site, 'update-index', '--index-info', env=env, input=('\n'.join(lines) + '\n').encode('utf-8'))
    tree = git(site, 'write-tree', '--missing-ok', env=env).strip()
    names = {line.split('\t', 1)[1] for line in git(site, 'diff-tree', '-r', '--no-renames', '--name-status', base, tree).splitlines() if line}
    if names != set(write) | set(stage['files_removed']):
        fail('the publish tree does not contain exactly the staged changes')
    short = stage['source_commit'][:7]
    body = f'Built from {SOURCE_REPO} {stage["source_commit"]} by the site publish workflow'
    if a.run_url:
        body += f' ({a.run_url})'
    papers = stage['new_papers']
    body += '.\n\n' + ('\n'.join(f'- {p} ({len(papers[p])} records)' for p in sorted(papers)) or '- no new source papers')
    who = {'GIT_AUTHOR_NAME': 'github-actions[bot]', 'GIT_COMMITTER_NAME': 'github-actions[bot]',
           'GIT_AUTHOR_EMAIL': '41898282+github-actions[bot]@users.noreply.github.com',
           'GIT_COMMITTER_EMAIL': '41898282+github-actions[bot]@users.noreply.github.com'}
    commit = git(site, 'commit-tree', tree, '-p', base, '-m', f'Publish site from source {short}', '-m', body,
                 env={**os.environ, **who}).strip()
    header = 'AUTHORIZATION: basic ' + base64.b64encode(f'x-access-token:{token}'.encode()).decode()
    pushed = subprocess.run(['git', '-C', str(site), '-c', f'http.https://github.com/.extraheader={header}',
                             'push', '--no-thin', '--porcelain', 'origin', f'{commit}:refs/heads/main'],
                            capture_output=True, text=True)
    if pushed.returncode:
        now_remote = git(site, 'ls-remote', 'origin', 'refs/heads/main').split()
        moved = now_remote and now_remote[0] != base
        fail(('nanoxtalsyn-site main moved during this run; ' if moved else '') +
             'the site push was refused and nothing was published: ' + (pushed.stdout + pushed.stderr)[-1500:].replace(token, '***'))
    result.update(pushed=True, site_commit=commit, pushed_at=rb.now(),
                  files_added=len(stage['files_added']), files_changed=len(stage['files_changed']),
                  files_removed=len(stage['files_removed']))
    if stage.get('compact_transport'):
        result['compact_inventory_sha256'] = stage['compact_transport']['inventory_sha256']
    rb.write_json(work / 'push.json', result)
    log(f'pushed site commit {commit} ("Publish site from source {short}")')
    return 0


# -------------------------------------------------------------------- verify
def wait_for_pages(site_repo, site_commit, minutes, token=None, sleep=time.sleep, poll_s=30):
    headers = {'Accept': 'application/vnd.github+json', **({'Authorization': f'Bearer {token}'} if token else {})}
    url = f'https://api.github.com/repos/{site_repo}/actions/runs?head_sha={site_commit}&per_page=20'
    deadline = time.monotonic() + minutes * 60
    while True:
        try:
            runs = [r for r in json.loads(rb.http_get(url, headers)).get('workflow_runs', []) if r.get('name') == PAGES_WORKFLOW]
        except Exception as exc:  # transient API failure: keep waiting until the deadline
            log(f'Pages run lookup failed: {exc.__class__.__name__}')
            runs = []
        if runs and all(r.get('status') == 'completed' for r in runs):
            return any(r.get('conclusion') == 'success' for r in runs), [(r.get('id'), r.get('conclusion')) for r in runs]
        if time.monotonic() > deadline:
            return False, [(r.get('id'), r.get('status')) for r in runs]
        sleep(poll_s)


def check_staged_pages_budget(stage):
    value = stage.get('pages_budget')
    if (not isinstance(value, dict) or value.get('max_published_bytes') != MAX_SITE_BYTES or
            type(value.get('published_bytes')) is not int or not 0 <= value['published_bytes'] <= MAX_SITE_BYTES or
            type(value.get('published_files')) is not int or value['published_files'] < 1):
        fail('Missing or invalid exact validated Pages payload budget')
    return value


def measured_pages_deployment(site_repo, site_commit, runs, token):
    successful = next((i for i,c in runs if c=='success'), None)
    if type(successful) is not int:
        raise ValueError('No successful exact Pages run to time')
    prefix = f'https://api.github.com/repos/{site_repo}/actions/runs/{successful}'
    headers = {'Accept':'application/vnd.github+json', **({'Authorization': f'Bearer {token}'} if token else {})}
    run = json.loads(rb.http_get(prefix, headers))
    if (run.get('id')!=successful or run.get('head_sha')!=site_commit or run.get('name')!=PAGES_WORKFLOW or
            run.get('status')!='completed' or run.get('conclusion')!='success' or type(run.get('run_attempt')) is not int):
        raise ValueError('Pages timing is not tied to the successful expected commit')
    attempt = run['run_attempt']
    jobs = json.loads(rb.http_get(f'{prefix}/attempts/{attempt}/jobs?per_page=100', headers))
    if not isinstance(jobs.get('jobs'), list) or jobs.get('total_count')!=len(jobs['jobs']):
        raise ValueError('Incomplete Pages timing job list')
    return deploy_seconds(jobs['jobs'], run_id=successful, attempt=attempt, site_commit=site_commit)


def built_changed_paths(stage):
    """The added or changed built site files, as release_batch.stage_dist lists them for verify_live.

    The staged tree also carries the site control paths (rb.SITE_CONTROL); the site boundary gate
    checks those, and they are not part of the built site that the live check compares."""
    return sorted({p for p in stage['files_added'] + stage['files_changed'] + stage.get('compact_intake_verification_paths',[])
                   if p.split('/')[0] not in rb.SITE_CONTROL})


def scan_published_brand(a, work, stage, push):
    """Post-gate N6: anonymous full scan of the exact published-preview/manifest binding."""
    source = a.source.resolve()
    build = read_json(work / 'build.json')
    expected = build.get('source_commit')
    if (not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{40}', expected)
            or stage.get('source_commit') != expected or push.get('source_commit') != expected
            or rb.git(source, 'rev-parse', 'HEAD') != expected
            or rb.git(source, 'status', '--porcelain', '--untracked-files=all')):
        fail('brand scan Source differs from the exact clean published build')
    names = re.findall(rb'^name: ([^\r\n]+)', (source / '.github/workflows/site-publish.yml').read_bytes(), re.M)
    if names == [LEGACY_SITE_PUBLISH_WORKFLOW_NAME.encode()]:
        return {'status': 'not_applicable_historical_Source', 'source_commit': expected}
    if names != [SITE_PUBLISH_WORKFLOW_NAME.encode()]:
        fail('unexpected Source publisher name for the brand scan')
    if a.site_repo != SITE_REPO or a.site_url.rstrip('/')+'/' != SITE_URL:
        fail('N6 must check the renamed Site repository and public Pages address')
    blueprint = source / 'publication/build-inputs.json'
    inputs = read_json(blueprint).get('input_files', [])
    for relative in ('tools/ci/brand_name_scan.py', 'tools/ci/brand-name-identifiers.json'):
        rows = [row for row in inputs if row.get('path') == relative]
        path = source / relative
        if len(rows) != 1 or path.is_symlink() or not path.resolve().is_relative_to(source):
            fail('brand scan input is missing, duplicate or aliased: '+relative)
        raw = path.read_bytes()
        if len(raw) != rows[0].get('bytes') or hashlib.sha256(raw).hexdigest() != rows[0].get('sha256'):
            fail('brand scan input differs from Source blueprint: '+relative)
    report_path = work / 'receipts/n-brand-published-scan.json'
    scoped = getattr(a, 'changed_plus_recovery_brand_scan', False)
    scope_args = []
    if scoped:
        scope_args = ['--changed-plus-recovery']
        if stage.get('live_reverification_scope'):
            scope_args.extend(['--recovery-receipt', work / LIVE_REVERIFICATION_RECEIPT])
    scan_started = dt.datetime.now(dt.timezone.utc)
    manifest = work / (compact.ALLOWLIST if stage.get('compact_transport') else 'site-allowlist.json')
    step('anonymous changed plus recovery brand inventory' if scoped else 'anonymous full published-brand inventory', [
        sys.executable, source / 'tools/ci/brand_name_scan.py', '--scan',
        '--root', work / 'site-preview', '--manifest', manifest,
        '--source-blueprint', blueprint, '--identifiers', source / 'tools/ci/brand-name-identifiers.json',
        '--phase', 'published', '--source-commit', expected, '--site-commit', push['site_commit'],
        '--build-receipt', work / 'build.json', '--stage-receipt', work / 'stage.json',
        '--push-receipt', work / 'push.json', '--live-receipt', work / 'receipts/live-verification.json',
        '--out', report_path, *scope_args], cwd=source)
    report = read_json(report_path)
    count = report.get('selected_text_file_count')
    schema = 'NanoXtalSyn-N6-scoped-published-text-scan/1' if scoped else 'NanoXtalSyn-N6-full-published-text-scan/1'
    if (report.get('schema') != schema
            or report.get('phase') != 'published' or report.get('passed') is not True
            or report.get('source_commit') != expected or report.get('site_commit') != push['site_commit']
            or report.get('all_selected_HTTP_verified') is not True
            or type(count) is not int or count <= 0 or report.get('anonymous_HTTP_verified_files') != count):
        fail('full published-brand inventory did not verify every selected anonymous file')
    if scoped:
        live = read_json(work / 'receipts/live-verification.json')
        if (report.get('scope') != 'changed_plus_recovery'
                or report.get('requested_paths') != sorted(live['checked_changed_files'])):
            fail('S1 scan receipt does not match exact-byte verification scope')
    elif report.get('scope', 'full') != 'full':
        fail('Full scan was required but report was scoped')
    rb.write_json(work / 'receipts/n-brand-published-timing.json', {
        'source_commit': expected, 'site_commit': push['site_commit'],
        'scope': 'changed_plus_recovery' if scoped else 'full',
        'started_at': scan_started.isoformat(),
        'elapsed_seconds': (dt.datetime.now(dt.timezone.utc) - scan_started).total_seconds(),
        'anonymous_files': count})
    return report


def cmd_verify(a):
    work = a.work.resolve()
    push = read_json(work / 'push.json')
    if not push.get('pushed'):
        log(f'nothing was pushed ({push.get("reason")}); no live check')
        return 0
    stage = read_json(work / 'stage.json')
    if stage.get('replay_existing_site'):
        fail('A historical dry-run replay cannot stand in for live verification')
    capacity = check_staged_pages_budget(stage)
    payload = work / DIST
    if binding := stage.get('compact_transport'):
        if push.get('compact_inventory_sha256') != binding.get('inventory_sha256'):
            fail('Push receipt does not name the same exact compact payload')
        try:
            recovery_paths, _ = read_live_reverification_scope(stage, work, compact_recovery_files(work, payload))
            payload = compact.reopen_for_verify(work, a.source, read_json(work / 'build.json'),
                                                stage, rb.SITE_CONTROL, recovery_paths)
            if binding.get('intake_delivery'):
                exact_paths=[r['path'] for r in json.loads(compact.read_file(work,compact.INTAKE_PINS))['files']
                             if r['path'] not in binding['intake_delivery'].get('verified_by_mirror',{})]
                if stage.get('compact_intake_verification_paths')!=exact_paths:
                    fail('The complete ordinary intake scope changed after staging')
        except (KeyError, OSError, TypeError, ValueError) as exc:
            fail(f'Compact anonymous verification input changed: {exc}')
    log(f'waiting for {PAGES_WORKFLOW} on {push["site_commit"][:12]}')
    ok, runs = wait_for_pages(a.site_repo, push['site_commit'], a.pages_minutes, os.environ.get('GITHUB_TOKEN'))
    if not ok:
        rb.write_json(work / 'receipts/live-verification.json', {'passed': False, 'pages_runs': runs})
        fail(f'the site Pages workflow did not succeed for {push["site_commit"]}: {runs}')
    log(f'Pages run finished: {runs}; anonymous live check')
    built = rb.tree_files(payload)
    required_paths, recovery = read_live_reverification_scope(stage, work, built)
    _, partition = compact_intake_scope(stage, built)
    paths = sorted(set(built_changed_paths(stage)) | set(required_paths))
    # Same mandatory paths, three attempts and exact SHA-256 decisions. Pace
    # requests across all native workers and honor a Pages 429's Retry-After.
    transport = PacedAnonymousFetch(fetch=lambda request, timeout: urllib.request.urlopen(request, timeout=timeout),
                                    initial_rps=4, throttled_rps=2)
    result = rb.verify_live(a.site_url, payload, stage['source_commit'], stage['paper_routes'],
                            stage['material_routes'], changed_paths=paths,
                            opener=lambda request, timeout: transport(request, timeout))
    result['anonymous_transport'] = transport.receipt()
    if partition is not None:
        result['compact_intake_partition_sha256'] = partition
    if recovery is not None:
        checked = set(result.get('checked_changed_files', []))
        result['reverification_scope'] = {**recovery, 'required_files': len(required_paths),
                                         'checked_required_files': len(set(required_paths) & checked),
                                         'failed_required_paths': sorted(set(required_paths) - checked)}
    result['pages_runs'] = runs
    result['pages_budget'] = capacity
    if stage.get('compact_transport'):
        result['compact_inventory_sha256'] = stage['compact_transport']['inventory_sha256']
    if result['passed']:
        try:
            result['pages_deployment'] = measured_pages_deployment(
                a.site_repo, push['site_commit'], runs, os.environ.get('GITHUB_TOKEN'))
            result['verified_site_commit'] = push['site_commit']
        except (OSError, ValueError, RuntimeError) as exc:
            result.update(passed=False, pages_budget_error=str(exc))
    rb.write_json(work / 'receipts/live-verification.json', result)
    if result.get('pages_budget_error'):
        fail(f"Pages deployment budget failed: {result['pages_budget_error']}")
    if not result['passed']:
        fail(f'live check failed: {result.get("reason") or result.get("mismatched_files")[:10]}')
    log(f"live check passed: {result['checked_files']} files, {len(result['checked_paper_routes'])} paper routes, "
        f"{len(result['checked_material_routes'])} material routes")
    if getattr(a, 'continue_brand_in_same_workflow', False):
        if (os.environ.get('GITHUB_ACTIONS')!='true' or not binding or
                not a.changed_plus_recovery_brand_scan):
            fail('Only the gated compact workflow can continue branding in its next job')
        index_path='receipts/live-benchmark-index.json'
        shutil.copyfile(work/DIST/'data/materials-index.json', work/index_path)
        rb.write_json(work/'receipts/verify-job-handoff.json', {
            'schema':'nanoxtalsyn-compact-brand-job/1','source_commit':stage['source_commit'],
            'site_commit':push['site_commit'],'run_id':os.environ['GITHUB_RUN_ID'],
            'attempt':os.environ['GITHUB_RUN_ATTEMPT'],'file_pins':{
                p:rb.sha256(work/p) for p in [
                    'build.json','stage.json','push.json','receipts/live-verification.json',index_path,
                    compact.ALLOWLIST.as_posix(),
                    *([LIVE_REVERIFICATION_RECEIPT.as_posix()] if stage.get('live_reverification_scope') else [])]}})
    else:
        scan_published_brand(a, work, stage, push)
    log(f"Pages budget: {capacity['published_bytes']:,} published bytes; "
        f"{result['pages_deployment']['deployment_seconds']:g} s to deploy")
    return 0


def cmd_brand_continuation(a):
    work=a.work.resolve()
    handoff=read_json(work/'receipts/verify-job-handoff.json')
    stage=read_json(work/'stage.json')
    push=read_json(work/'push.json')
    live=read_json(work/'receipts/live-verification.json')
    source=stage['source_commit']; site=push['site_commit']; checked=work/'site-preview'
    paths={'build.json','stage.json','push.json','receipts/live-verification.json',
           'receipts/live-benchmark-index.json',compact.ALLOWLIST.as_posix()}
    if stage.get('live_reverification_scope'):
        paths.add(LIVE_REVERIFICATION_RECEIPT.as_posix())
    if (os.environ.get('GITHUB_ACTIONS')!='true' or handoff.get('schema')!='nanoxtalsyn-compact-brand-job/1' or
        handoff['run_id']!=os.environ.get('GITHUB_RUN_ID') or handoff['attempt']!=os.environ.get('GITHUB_RUN_ATTEMPT') or
        handoff['site_commit']!=site or handoff['source_commit']!=source or push['source_commit']!=source or
        a.source_commit!=source or a.site_commit!=site or not stage.get('compact_transport') or
        set(handoff['file_pins'])!=paths or any(rb.sha256(work/p)!=h for p,h in handoff['file_pins'].items()) or
        not live.get('anonymous') or not live.get('passed') or not push.get('pushed') or
        live.get('verified_site_commit')!=site or
        not 0<live.get('pages_deployment',{}).get('deployment_seconds',0)<MAX_DEPLOY_SECONDS or
        rb.git(checked,'rev-parse','HEAD')!=site or
        rb.tree_digest(checked,skip_top={'.git'})!=stage['preview_tree_sha256']):
        fail('Continue the same anonymous verification and branding on the exact pushed tree and release attempt')
    a.site_repo=SITE_REPO; a.site_url=SITE_URL; a.changed_plus_recovery_brand_scan=True
    scan_published_brand(a, work, stage, push)
    return 0


# ------------------------------------------------------------------- summary
def cmd_summary(a):
    work = a.work.resolve()
    lines = ['## NanoXtalSyn site publish', '']
    for name, label in (('build.json', 'Build'), ('stage.json', 'Stage'), ('push.json', 'Push'),
                        ('receipts/site-comparison.json', 'Dry-run comparison'),
                        ('receipts/live-verification.json', 'Live check'), ('receipts/browser/receipt.json', 'Browser check')):
        path = work / name
        if not path.is_file():
            lines.append(f'- {label}: not reached')
            continue
        data = read_json(path)
        if name == 'build.json':
            lines.append(f"- {label}: source `{data['source_commit']}`, final build equals candidate (`{data['final_tree_sha256'][:16]}`)")
        elif name == 'stage.json':
            lines.append(f"- {label}: boundary gate passed; against site `{data['site_base_commit'][:12]}`: "
                         f"{len(data['files_added'])} added, {len(data['files_changed'])} changed, {len(data['files_removed'])} removed")
        elif name == 'push.json':
            lines.append(f"- {label}: " + (f"pushed `{data['site_commit']}`" if data.get('pushed') else f"nothing pushed ({data.get('reason')})"))
        elif name.endswith('site-comparison.json'):
            lines.append(f"- {label}: {data['identical_files']} identical files, {len(data['files_added'])} only in build, "
                         f"{len(data['files_removed'])} only on site, {data['files_changed']} differing {data['changed_by_class']}; "
                         f"matches apart from timestamps and allowlist review stamps: **{data['build_only_matches_site']}**")
        elif name.endswith('live-verification.json'):
            lines.append(f"- {label}: passed **{data.get('passed')}**, {data.get('checked_files')} files")
            if data.get('pages_deployment') and data.get('pages_budget'):
                lines.append(f"- Pages budget: {data['pages_budget']['published_bytes']:,} bytes; "
                             f"{data['pages_deployment']['deployment_seconds']:g} s deployment")
        else:
            lines.append(f"- {label}: {data.get('summary')}")
    text = '\n'.join(lines) + '\n'
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as handle:
            handle.write(text)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    b = sub.add_parser('build')
    b.add_argument('--source', type=Path, required=True)
    b.add_argument('--work', type=Path, required=True)
    b.add_argument('--release-id', required=True)
    b.add_argument('--reviewer', required=True)
    b.add_argument('--expect-commit')
    s = sub.add_parser('stage')
    s.add_argument('--source', type=Path, required=True)
    s.add_argument('--work', type=Path, required=True)
    s.add_argument('--site', type=Path, required=True, help='blobless nanoxtalsyn-site clone on main')
    s.add_argument('--sync-gate-tools', action='store_true')
    s.add_argument('--compact', action='store_true',
                   help='Require an already independently gated compact layout with exact receipt bindings')
    s.add_argument('--replay-existing-site', action='store_true',
                   help='Read-only rebuild of the current Site for dry-run comparison; prohibits push')
    c = sub.add_parser('compare')
    c.add_argument('--work', type=Path, required=True)
    c.add_argument('--site', type=Path, required=True)
    c.add_argument('--limit', type=int, default=2000)
    u = sub.add_parser('push')
    u.add_argument('--work', type=Path, required=True)
    u.add_argument('--site', type=Path, required=True)
    u.add_argument('--token-env', default='SITE_PUSH_TOKEN')
    u.add_argument('--run-url', default='')
    v = sub.add_parser('verify')
    v.add_argument('--source', type=Path, required=True)
    v.add_argument('--work', type=Path, required=True)
    v.add_argument('--site-repo', default=SITE_REPO)
    v.add_argument('--site-url', default=SITE_URL)
    v.add_argument('--pages-minutes', type=float, default=45)
    v.add_argument('--changed-plus-recovery-brand-scan', action='store_true',
                   help='Owner S1: scope only the post-release branding scan; unchanged byte verification')
    v.add_argument('--continue-brand-in-same-workflow', action='store_true',
                   help='Pin the passed compact byte check for the unchanged separate branding job')
    n = sub.add_parser('brand-continuation')
    n.add_argument('--source',type=Path,required=True)
    n.add_argument('--work',type=Path,required=True)
    n.add_argument('--source-commit',required=True)
    n.add_argument('--site-commit',required=True)
    m = sub.add_parser('summary')
    m.add_argument('--work', type=Path, required=True)
    a = p.parse_args(argv)
    return {'build': cmd_build, 'stage': cmd_stage, 'compare': cmd_compare, 'push': cmd_push,
            'verify': cmd_verify, 'brand-continuation':cmd_brand_continuation,'summary': cmd_summary}[a.command](a)


if __name__ == '__main__':
    sys.exit(main())
