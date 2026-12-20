#!/usr/bin/env python3
"""Prepare a reviewed batch, then publish its exact candidate and check it live.

Runs the existing build, allowlist and boundary gates in this order:
  1. check: clean source and site checkouts; source HEAD passed source CI on GitHub
  2. snapshot  (recipe-atlas/scripts/make_runtime_snapshot.py)
  3. candidate (recipe-atlas/scripts/build_release.py --candidate)
  4. site allowlist from the candidate (tools/publication/prepare_allowlist.py; the guard
     refuses any file the policy does not allow)
  5. final gated build with that allowlist (build_release.py --gate ...), which must
     reproduce the candidate byte for byte
  6. stage the final dist into an isolated site worktree and refresh .release-control
  7. site boundary gate, exactly as the site's Pages workflow runs it
  8. review that exact local candidate in a browser; provide a pinned review receipt
  9. --push: commit and push those exact bytes (its Pages workflow deploys)
 10. --verify: anonymous live check of new paper and affected material routes; optional ledger events

The first invocation is always a dry run and leaves the live site checkout clean.
Reuse its --work path with --review-receipt and --push --verify after browser review.
Reuse the same path with --verify alone to retry a timed-out live check.
Paper text is never read.
Standard library only; works on Windows, macOS and Linux.
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, random, re, shutil, stat, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from scoped_status import eligible_scoped_status
from repository_names import (SOURCE_REPO, SITE_URL, CI_WORKFLOW_NAME, SITE_PUBLISH_WORKFLOW_NAME,
                              LEGACY_SITE_PUBLISH_WORKFLOW_NAME, PAGES_WORKFLOW_NAME, LEGACY_PAGES_WORKFLOW_NAME)

SITE_CONTROL = {'.git', '.github', '.release-control', 'tools', '.gitattributes'}  # never replaced by the build
CI_WORKFLOW = CI_WORKFLOW_NAME


# Inline proposal only. Dependencies are the parent's os/stat/shutil globals.
RAW_INPUT_DIRS = ('scripts', 'templates', 'data', 'static', 'tests')


def _plain_generated(path, directory):
    value = path.lstat()
    kind = stat.S_ISDIR(value.st_mode) if directory else stat.S_ISREG(value.st_mode)
    if (not kind or getattr(value, 'st_file_attributes', 0) & 1024
            or (not directory and value.st_nlink != 1)):
        raise SystemExit(f'generated input is not ordinary/unshared: {path}')
    return value.st_dev, value.st_ino


def _raw_work_scope(work, intended):
    # Root supplies the intended workspace explicitly; never infer it from work.
    if intended is None or not intended.is_absolute():
        raise SystemExit('--retire-generated-raw requires absolute --raw-workspace')
    workspace = intended.resolve(strict=True)
    if (workspace != intended or work.resolve(strict=False) != work
            or work == workspace or not work.is_relative_to(workspace)):
        raise SystemExit('fresh work must resolve strictly inside the intended workspace')
    _plain_generated(workspace, True)
    # Existing ancestors must be ordinary, so mkdir cannot traverse a junction.
    here = work.parent
    while here != workspace:
        _plain_generated(here, True)
        if here.resolve(strict=True) != here:
            raise SystemExit('aliased generated-work ancestor')
        here = here.parent
    return workspace


def _check_generated_tree(root):
    pending = [root]
    while pending:
        here = pending.pop()
        _plain_generated(here, True)
        with os.scandir(here) as entries:
            for entry in entries:
                path = here / entry.name
                # Windows DirEntry's cached stat may report st_nlink=0. Obtain
                # fresh explicit stat; the strict single-link requirement stays.
                value = os.stat(path, follow_symlinks=False)
                if getattr(value, 'st_file_attributes', 0) & 1024:
                    raise SystemExit(f'generated reparse input: {path}')
                if stat.S_ISDIR(value.st_mode):
                    pending.append(path)
                elif not stat.S_ISREG(value.st_mode) or value.st_nlink != 1:
                    raise SystemExit(f'generated linked/special input: {path}')


class _FreshRawCopies:
    """Current fresh children only, under the release tool's exclusive owner model.

    This cannot adopt old outputs and is not a malicious-writer sandbox.
    """
    def __init__(self, work, workspace):
        self.work, self.workspace = work, _raw_work_scope(work, workspace)
        self.workspace_identity = _plain_generated(self.workspace, True)
        self.owner = _plain_generated(work, True)
        self.states = {}
        self._same_work()

    def _inside(self, path, exists=True):
        if (path.resolve(strict=exists) != path or path == self.work
                or not path.is_relative_to(self.work)
                or not path.is_relative_to(self.workspace)):
            raise SystemExit('generated target escaped its fresh work/workspace')
        return path

    def _same_work(self):
        if (self.work.resolve(strict=True) != self.work
                or _plain_generated(self.workspace, True) != self.workspace_identity
                or _plain_generated(self.work, True) != self.owner):
            raise SystemExit('fresh generated work/workspace identity changed')
        _raw_work_scope(self.work, self.workspace)

    def arm(self, phase):
        self._same_work()
        if phase not in ('candidate', 'final') or phase in self.states:
            raise SystemExit('one fresh build per normal phase')
        target = self._inside(self.work / phase, exists=False)
        try:
            target.lstat()
        except FileNotFoundError:
            self.states[phase] = 'armed'
        else:
            raise SystemExit('build output must be absent before its own child')

    def retire(self, phase):
        # The only caller is immediately after run(build_release...) returns0.
        self._same_work()
        if self.states.get(phase) != 'armed':
            raise SystemExit('no fresh completed-build lifecycle; never replay')
        output = self._inside(self.work / phase)
        project = self._inside(output / 'project')
        copied = self._inside(project / 'recipe-atlas')
        frames = [(p, _plain_generated(p, True)) for p in (output, project, copied)]
        dist = self._inside(copied / 'dist')
        dist_identity = _plain_generated(dist, True)
        roots = [self._inside(copied / name) for name in RAW_INPUT_DIRS]
        identities = [_plain_generated(p, True) for p in roots]
        for root in roots:
            _check_generated_tree(root)
        self.states[phase] = 'retiring'  # partial failure cannot be retried/adopted
        for root, identity in zip(roots, identities):
            self._same_work()
            self._inside(root)
            if (any(_plain_generated(p, True) != old for p, old in frames)
                    or _plain_generated(dist, True) != dist_identity
                    or _plain_generated(root, True) != identity):
                raise SystemExit('generated output identity changed')
            shutil.rmtree(root)
            try:
                root.lstat()
            except FileNotFoundError:
                pass
            else:
                raise SystemExit('raw input remains; stop before next allocation')
        if _plain_generated(dist, True) != dist_identity:
            raise SystemExit('retained dist identity changed')
        self.states[phase] = 'retired'


# Inline extension of the fresh-owned raw lifecycle. No standalone entry point.
PHASE_CAPACITY_RESERVE = 100 * 1024 ** 3
PHASE_CAPACITY_STEPS = {
    'candidate': ('snapshot', 'build'),
    'final': ('allowlist', 'build'),
    'staging': ('worktree', 'copy', 'controls', 'export', 'receipts'),
    'publication': ('validate', 'copy', 'controls', 'git', 'verify'),
}


def _unique_budget_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate phase-budget key')
        result[key] = value
    return result


def _read_phase_budget(path, workspace):
    # One physically bounded consumed buffer; no hash-then-separate-parse read.
    with path.open('rb') as source:
        raw = source.read(16385)
    if len(raw) > 16384:
        raise SystemExit('phase-budget JSON exceeds 16KiB')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_budget_keys)
    except (ValueError, UnicodeError) as error:
        raise SystemExit('invalid phase-budget JSON') from error
    if (type(data) is not dict or set(data) != {'schema', 'workspace', 'reserve_bytes', 'coverage', 'phases'}
            or data['schema'] != 'mattersyn-complete-owned-phase-peaks/1'
            or data['coverage'] != 'all_remaining_phase_and_concurrent_owned_writes'
            or type(data['reserve_bytes']) is not int
            or data['reserve_bytes'] != PHASE_CAPACITY_RESERVE
            or type(data['workspace']) is not str):
        raise SystemExit('phase-budget schema/coverage/fixed100GiB reserve')
    intended = Path(data['workspace'])
    if (not intended.is_absolute() or intended.resolve(strict=True) != intended
            or intended != workspace):
        raise SystemExit('phase-budget workspace differs from explicit workspace')
    phases = data['phases']
    if type(phases) is not dict or set(phases) != set(PHASE_CAPACITY_STEPS):
        raise SystemExit('phase-budget requires all four phases')
    for phase, steps in PHASE_CAPACITY_STEPS.items():
        values = phases[phase]
        if (type(values) is not dict or set(values) != set(steps)
                or any(type(value) is not int or value <= 0 for value in values.values())):
            raise SystemExit(f'complete positive integer remaining peaks required: {phase}')
    return phases


class _PhaseCapacity:
    """Caller estimates, never certified savings or anticipated cleanup credit.

    Each step value covers its COMPLETE remaining owned positive peak, including
    concurrent owned writes, memory/temp/FS/Git/control overhead and margin. The
    caller must include these; this class only enforces their fresh-free gate.
    """
    def __init__(self, budget, work, workspace, source, site):
        self.work, self.workspace = work, _raw_work_scope(work, workspace)
        self.workspace_identity = _plain_generated(self.workspace, True)
        self.repos = [(path, _plain_generated(path, True)) for path in (source, site)]
        for path, identity in self.repos:
            _raw_work_scope(path, self.workspace)
            if identity[0] != self.workspace_identity[0]:
                raise SystemExit('phase-budget checkout is on another filesystem')
        self.phases = _read_phase_budget(budget, self.workspace)

    def admit(self, phase, step):
        _raw_work_scope(self.work, self.workspace)
        if _plain_generated(self.workspace, True) != self.workspace_identity:
            raise SystemExit('phase-budget workspace identity changed')
        for path, identity in self.repos:
            _raw_work_scope(path, self.workspace)
            if _plain_generated(path, True) != identity:
                raise SystemExit('phase-budget checkout identity changed')
        peak = self.phases[phase][step]
        free = shutil.disk_usage(self.workspace).free
        if type(free) is not int or free < 0 or free - peak < PHASE_CAPACITY_RESERVE:
            raise SystemExit(f'phase capacity HOLD before {phase}/{step}: '
                             f'free={free}, complete remaining peak={peak}, reserve={PHASE_CAPACITY_RESERVE}')


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, cwd=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode:
        raise SystemExit(f'FAILED: {" ".join(map(str, cmd))}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}')
    return r.stdout


def git(repo, *args):
    return run(['git', '-C', repo, *args]).strip()


def tree_files(root, skip_top=()):
    """Relative POSIX path -> absolute path for every file, skipping top-level names in skip_top."""
    root = Path(root); out = {}
    for path in root.rglob('*'):
        rel = path.relative_to(root)
        if rel.parts[0] in skip_top or not path.is_file():
            continue
        out[rel.as_posix()] = path
    return out


def tree_digest(root, skip_top=()):
    """Stable digest of file names and bytes; directories and file times do not matter."""
    files = tree_files(root, skip_top)
    # Map preserves the original file order and propagates hash/read failures.
    # Only independent file reads run concurrently; every digest call reads all files.
    with ThreadPoolExecutor(max_workers=8) as executor:
        rows = dict(zip(files, executor.map(sha256, files.values())))
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def stage_dist(dist, site):
    """Make the site worktree equal to dist outside the control paths. Returns (added, changed, removed)."""
    dist_files = tree_files(dist); site_files = tree_files(site, SITE_CONTROL)
    added, changed, removed = [], [], []
    for rel, path in site_files.items():
        if rel not in dist_files:
            path.unlink(); removed.append(rel)
    with ThreadPoolExecutor(max_workers=2) as executor:
        for rel, src in dist_files.items():
            if rel.split('/')[0] in SITE_CONTROL:
                raise SystemExit(f'build output must not contain site control path: {rel}')
            dst = Path(site) / rel
            if dst.exists():
                # One file pair at a time: no future comparison crosses a copy.
                destination_hash, source_hash = executor.map(sha256, (dst, src))
                if destination_hash == source_hash:
                    continue
                changed.append(rel)
            else:
                added.append(rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    for d in sorted({p for p in Path(site).rglob('*') if p.is_dir()}, key=lambda p: -len(p.parts)):
        if d.relative_to(site).parts[0] not in SITE_CONTROL and not any(d.iterdir()):
            d.rmdir()
    return sorted(added), sorted(changed), sorted(removed)


def papers_in(dist):
    """primary source group -> sorted record ids, from the built records."""
    out = {}
    for f in sorted((Path(dist) / 'data' / 'records').glob('*.json')):
        rec = json.loads(f.read_text(encoding='utf-8'))
        src = (rec.get('lineage') or {}).get('source_group') or next((s.get('id') for s in rec.get('sources', []) if s.get('id')), None)
        if src:
            out.setdefault(src, []).append(rec['record_id'])
    return {k: sorted(v) for k, v in out.items()}


def new_papers(old_dist, new_dist):
    old = papers_in(old_dist) if (Path(old_dist) / 'data' / 'records').is_dir() else {}
    new = papers_in(new_dist)
    return {k: v for k, v in new.items() if k not in old}


def relative_route(route, dist):
    parsed = urllib.parse.urlsplit(route)
    path = parsed.path
    if (parsed.scheme or parsed.netloc or parsed.fragment or not path or path.startswith('/') or '\\' in path or
            any(part in ('', '.', '..') for part in path.split('/')) or
            not (Path(dist) / path).is_file()):
        raise SystemExit(f'paper route is not a local built page: {route}')
    return path


def selected_page_scope(documents):
    """Scoped document reading does not imply a formal whole-paper review.

    Independent PDF/page evidence is checked by scoped package preflight.
    Here, any complete-reading flag must agree with complete page coverage.
    """
    if not isinstance(documents, list) or len(documents) not in (1, 2):
        return False
    roles = [doc.get('role') if isinstance(doc, dict) else None for doc in documents]
    if roles.count('main') != 1 or any(role not in ('main', 'si') for role in roles) or roles.count('si') > 1:
        return False
    for doc in documents:
        page_count = doc.get('page_count')
        pages_read = doc.get('pages_read')
        flags = (doc.get('all_text_read'), doc.get('all_visually_reviewed'))
        if not (type(page_count) is int and page_count > 1 and
                isinstance(pages_read, list) and 0 < len(pages_read) <= page_count and
                all(type(n) is int and 1 <= n <= page_count for n in pages_read) and
                pages_read == sorted(set(pages_read)) and
                all(type(flag) is bool for flag in flags)):
            return False
        # Sorted unique pages in 1..N cover 1..N exactly iff their count is N.
        if any(flags) and len(pages_read) != page_count:
            return False
    return True


def extracted_page_scope(row):
    """Bind the separately labelled local-extraction lane without claiming an audit."""
    if row.get('main_status') != 'extracted_not_expert_reviewed':
        return False
    documents = row.get('documents')
    if not isinstance(documents, list) or len(documents) != 1 or not isinstance(documents[0], dict):
        return False
    doc = documents[0]
    page_count, pages_read = doc.get('page_count'), doc.get('pages_read')
    if (doc.get('role') != 'main' or type(page_count) is not int or page_count < 1 or
            not isinstance(pages_read, list) or not pages_read or
            not all(type(n) is int and 1 <= n <= page_count for n in pages_read) or
            pages_read != sorted(set(pages_read)) or
            type(doc.get('all_text_read')) is not bool or doc.get('all_visually_reviewed') is not False):
        return False
    if doc['all_text_read'] and len(pages_read) != page_count:
        return False
    return True


def new_paper_routes(dist, papers):
    """Bind each new source to a formal review or its explicitly scoped record page."""
    if not papers:
        return {}
    index = json.loads((Path(dist) / 'data/paper-review-index.json').read_text(encoding='utf-8'))
    rows = index.get('papers', [])
    inventory_groups = None
    out = {}
    for source, ids in sorted(papers.items()):
        matches = [row for row in rows if row.get('id') == source or
                   set(ids).issubset(set(row.get('record_ids', [])))]
        if len(matches) > 1:
            raise SystemExit(f'expected one paper review route for new source {source}; found {len(matches)}')
        if not matches:
            # A selected method/figure audit need not claim a completed paper review.
            # Only the exact built inventory row may nominate a record as its route.
            inventory = 'data/inventory-summary.json'
            inventory_path = Path(dist) / inventory
            if not inventory_path.is_file():
                raise SystemExit(f'scoped inventory missing for new source {source}')
            # One snapshot for this invocation, not a process-wide cache. Keep
            # duplicates so the exact-one check still rejects ambiguous rows.
            if inventory_groups is None:
                inventory_groups = {}
                inventory_rows = json.loads(inventory_path.read_text(encoding='utf-8')).get('per_paper', [])
                for item in inventory_rows:
                    inventory_groups.setdefault(item.get('source_group'), []).append(item)
            scoped = inventory_groups.get(source, [])
            if len(scoped) != 1:
                raise SystemExit(f'expected one scoped inventory row for new source {source}; found {len(scoped)}')
            row = scoped[0]
            rid_list = row.get('record_ids')
            extracted = row.get('review_status') == 'source_extracted'
            valid_scope = (extracted_page_scope(row) if extracted else
                           row.get('review_status') == 'selected_recipe_and_figure_review' and
                           eligible_scoped_status(row) and selected_page_scope(row.get('documents')))
            if (row.get('paper_id') != source or not valid_scope or
                    row.get('paper_review_url') not in (None, '') or
                    not isinstance(row.get('review_scope'), str) or not row['review_scope'].strip() or
                    not isinstance(rid_list, list) or not rid_list or len(rid_list) != len(set(rid_list)) or
                    sorted(rid_list) != sorted(ids)):
                raise SystemExit(f'new source {source} lacks an exact independently audited scoped inventory row')
            doi = row.get('doi')
            if not isinstance(doi, str) or not doi.strip():
                raise SystemExit(f'scoped inventory DOI missing for new source {source}')
            for rid in ids:
                record_path = Path(dist) / f'data/records/{rid}.json'
                if not record_path.is_file():
                    raise SystemExit(f'scoped record data missing for new source {source}: {rid}')
                rec = json.loads(record_path.read_text(encoding='utf-8'))
                if extracted and (rec.get('quality') or {}).get('review_status') != 'source_extracted':
                    raise SystemExit(f'source-extracted route contains a differently labelled record: {source}: {rid}')
                if (rec.get('record_id') != rid or (rec.get('lineage') or {}).get('source_group') != source or
                        not any(s.get('id') == source and s.get('doi') == doi for s in rec.get('sources', []))):
                    raise SystemExit(f'scoped record identity differs from inventory for {source}: {rid}')
            evidence = row.get('evidence_locator')
            if evidence not in {f'data/records/{rid}.json' for rid in ids}:
                raise SystemExit(f'scoped evidence locator does not name a new source record: {source}')
            rid = Path(evidence).stem
            route = (row.get('record_urls') or {}).get(rid)
            if route != f'records/{rid}.html':
                raise SystemExit(f'scoped record route differs from its evidence record: {source}')
            page = relative_route(route, dist)
            out[source] = {'route': route, 'page': page, 'data': evidence, 'inventory': inventory}
            continue
        row = matches[0]
        if not set(ids).issubset(set(row.get('record_ids', []))):
            raise SystemExit(f'paper review route omits new records for {source}')
        route = row.get('url', '')
        page = relative_route(route, dist)
        if page in ('paper-review.html', 'paper.html') and urllib.parse.parse_qs(
                urllib.parse.urlsplit(route).query).get('id') != [row['id']]:
            raise SystemExit(f'paper route does not select the new source review: {source}')
        data = f"data/paper-reviews/{row['id']}.json"
        if not (Path(dist) / data).is_file():
            raise SystemExit(f'paper review data missing for {source}: {data}')
        out[source] = {'route': route, 'page': page, 'data': data}
    return out


def new_material_routes(dist, papers):
    """Every material hub touched by a new paper, including component and existing hubs."""
    if not papers:
        return {}
    index_path = Path(dist) / 'data/materials-index.json'
    index = json.loads(index_path.read_text(encoding='utf-8'))
    out = {source: [] for source in papers}
    for row in index.get('materials', []):
        material_id = row['id']
        data = f'data/materials/{material_id}.json'
        shard_path = Path(dist) / data
        if not shard_path.is_file():
            raise SystemExit(f'material shard missing: {data}')
        shard = json.loads(shard_path.read_text(encoding='utf-8'))
        if shard.get('id') != material_id:
            raise SystemExit(f'material shard identity differs from index: {data}')
        members = set(shard.get('record_ids', []))
        affected = [source for source, ids in papers.items() if members.intersection(ids)]
        if not affected:
            continue
        route = row.get('url', '')
        page = relative_route(route, dist)
        if page == 'material.html' and urllib.parse.parse_qs(
                urllib.parse.urlsplit(route).query).get('id') != [material_id]:
            raise SystemExit(f'material route does not select its indexed hub: {material_id}')
        binding = {'id': material_id, 'route': route, 'page': page, 'data': data}
        for source in affected:
            out[source].append(binding)
    for source, bindings in out.items():
        if not bindings:
            raise SystemExit(f'new paper has no material hub containing its synthesis records: {source}')
    return {source: sorted(bindings, key=lambda item: item['route']) for source, bindings in out.items()}


def http_get(url, headers=None, opener=None):
    """Anonymous HTTPS GET (no cookies or credentials). Falls back to the system curl when this
    Python has no CA bundle (common with python.org installers on macOS)."""
    req = urllib.request.Request(url, headers={'User-Agent': 'NanoXtalSyn-release-check', **(headers or {})})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=60) as r:
            return r.read()
    except urllib.error.URLError as exc:
        if opener is not None or 'CERTIFICATE_VERIFY_FAILED' not in str(exc) or not shutil.which('curl'):
            raise
        cmd = ['curl', '-fsSL', '--max-time', '60'] + [x for k, v in (headers or {}).items() for x in ('-H', f'{k}: {v}')] + [url]
        return subprocess.run(cmd, capture_output=True, check=True).stdout


def papers_added_by_last_site_commit(site):
    """Papers whose records were added by the site's HEAD commit (for re-verifying a pushed release)."""
    names = run(['git', '-C', site, 'diff', '--name-only', '--diff-filter=A', 'HEAD~1', 'HEAD', '--', 'data/records']).split()
    out = {}
    for rel in names:
        if not rel.endswith('.json'):
            continue
        rec = json.loads((Path(site) / rel).read_text(encoding='utf-8'))
        src = (rec.get('lineage') or {}).get('source_group')
        if src:
            out.setdefault(src, []).append(rec['record_id'])
    return {k: sorted(v) for k, v in out.items()}


def site_built_from(site, commit):
    snap = Path(site) / 'data' / 'release-snapshot.json'
    return snap.exists() and json.loads(snap.read_text(encoding='utf-8')).get('source_commit') == commit


def source_ci_passed(repo_slug, commit, opener=None):
    url = f'https://api.github.com/repos/{repo_slug}/actions/runs?head_sha={commit}&per_page=50'
    runs = json.loads(http_get(url, {'Accept': 'application/vnd.github+json'}, opener)).get('workflow_runs', [])
    mine = [x for x in runs if x.get('name') == CI_WORKFLOW]
    return any(x.get('conclusion') == 'success' for x in mine), [(x.get('status'), x.get('conclusion')) for x in mine]


def wait_for_ci(repo_slug, commit, minutes, opener=None, sleep=time.sleep, poll_s=30):
    """Poll source CI for this commit. Returns (passed, runs). Stops early on a completed failure."""
    deadline = time.monotonic() + minutes * 60
    while True:
        ok, runs = source_ci_passed(repo_slug, commit, opener)
        finished = runs and all(status == 'completed' for status, _ in runs)
        if ok or finished or time.monotonic() > deadline:
            return ok, runs
        sleep(poll_s)


def fetch(url, opener=None):
    return http_get(url, {'Cache-Control': 'no-cache'}, opener)  # anonymous: no cookies, no credentials


def _transient_live_transport_error(error):
    """Retry only transient anonymous transport failures, never wrong bytes."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 429 or 500 <= error.code < 600
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    return isinstance(reason, (TimeoutError, ConnectionResetError))


def _live_hash_check(url, expected_sha256, opener, sleep):
    """Keep every failed attempt; a successful response must match exact bytes."""
    failures = []
    for attempt in range(1, 4):
        try:
            actual = hashlib.sha256(fetch(url, opener)).hexdigest()
        except Exception as error:
            transient = _transient_live_transport_error(error)
            failures.append({'attempt': attempt, 'outcome': 'fetch_error',
                             'error_class': error.__class__.__name__,
                             'reason_class': error.reason.__class__.__name__ if isinstance(error, urllib.error.URLError) else None,
                             'http_status': error.code if isinstance(error, urllib.error.HTTPError) else None,
                             'retryable': transient})
            if transient and attempt < 3:
                sleep(attempt)
                continue
            return False, {'attempts': attempt, 'final_outcome': 'fetch_error', 'attempt_failures': failures}
        if actual != expected_sha256:
            failures.append({'attempt': attempt, 'outcome': 'sha256_mismatch',
                             'expected_sha256': expected_sha256, 'actual_sha256': actual,
                             'retryable': False})
            return False, {'attempts': attempt, 'final_outcome': 'sha256_mismatch', 'attempt_failures': failures}
        return True, ({'attempts': attempt, 'final_outcome': 'sha256_match', 'attempt_failures': failures} if failures else None)


def verify_live(site_url, dist, source_commit, paper_routes=None, material_routes=None,
                sample=40, timeout_s=1800, poll_s=20, opener=None, sleep=time.sleep, changed_paths=None):
    base = site_url.rstrip('/') + '/'
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            snap = json.loads(fetch(f'{base}data/release-snapshot.json?v={int(time.time())}', opener))
            if snap.get('source_commit') == source_commit:
                break
        except Exception:
            pass
        if time.monotonic() > deadline:
            return {'passed': False, 'reason': 'live release-snapshot never showed the source commit', 'anonymous': True}
        sleep(poll_s)
    files = tree_files(dist)
    changed_paths = [] if changed_paths is None else changed_paths
    if (not isinstance(changed_paths, list) or not all(isinstance(name,str) and name in files for name in changed_paths)
            or len(set(changed_paths)) != len(changed_paths)):
        return {'passed':False,'reason':'changed-file inventory does not name unique built files','anonymous':True}
    must = [p for p in ('index.html', 'data/dataset-manifest.json', 'data/release-snapshot.json') if p in files]
    if material_routes:
        if 'data/materials-index.json' not in files:
            return {'passed': False, 'reason': 'built material index is missing', 'anonymous': True}
        must.append('data/materials-index.json')
    rest = sorted(set(files) - set(must)); random.Random(source_commit).shuffle(rest)
    checked, mismatched = [], []
    probes = list(dict.fromkeys(must + rest[:max(0, sample - len(must))] + sorted(changed_paths)))
    def check_file(rel):
        try:
            matches, details = _live_hash_check(f'{base}{rel}?v={int(time.time())}', sha256(files[rel]), opener, sleep)
            return rel, matches, details
        except Exception as error:
            return rel, False, {'attempts': 0, 'final_outcome': 'local_check_error',
                                'attempt_failures': [{'attempt': 0, 'outcome': 'local_check_error',
                                                      'error_class': error.__class__.__name__, 'retryable': False}]}
    # Every existing probe is still mandatory. Independent anonymous GET/hash
    # checks use at most eight workers; map yields the original probe order so
    # slow requests and failures cannot change deterministic receipt ordering.
    probe_attempt_failures = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        for rel, matches, details in executor.map(check_file, probes):
            (checked if matches else mismatched).append(rel)
            if details:
                probe_attempt_failures.append({'scope': 'file', 'path': rel, **details})
    def check_route(binding):
        route = binding['route']
        route_url = urllib.parse.urljoin(base, route)
        route_url += ('&' if '?' in route_url else '?') + f'v={int(time.time())}'
        details = []
        def component(url, rel, kind):
            matches, attempts = _live_hash_check(url, sha256(files[rel]), opener, sleep)
            if attempts:
                details.append({'component': kind, 'path': rel, **attempts})
            return matches, bool(attempts and attempts['final_outcome'] == 'fetch_error')
        try:
            page_ok, fetch_failed = component(route_url, binding['page'], 'page')
            if fetch_failed:
                return False, details
            data_ok, fetch_failed = component(f"{base}{binding['data']}?v={int(time.time())}", binding['data'], 'data')
            if fetch_failed:
                return False, details
            inventory = binding.get('inventory')
            inventory_ok = True
            if inventory:
                inventory_ok, _ = component(f"{base}{inventory}?v={int(time.time())}", inventory, 'inventory')
        except Exception as error:
            details.append({'component': 'binding', 'attempts': 0, 'final_outcome': 'local_check_error',
                            'attempt_failures': [{'attempt': 0, 'outcome': 'local_check_error',
                                                  'error_class': error.__class__.__name__, 'retryable': False}]})
            return False, details
        return page_ok and data_ok and inventory_ok, details

    checked_routes, failed_routes = [], []
    # Each route still performs its own anonymous page/data/inventory GETs.
    # Only independent routes run concurrently; map preserves receipt order
    # and duplicate bindings remain separate checks, without a content cache.
    with ThreadPoolExecutor(max_workers=8) as executor:
        paper_rows = sorted((paper_routes or {}).items())
        for (source, binding), (matches, details) in zip(paper_rows, executor.map(
                check_route, (binding for _, binding in paper_rows))):
            (checked_routes if matches else failed_routes).append(source)
            if details:
                probe_attempt_failures.append({'scope': 'paper_route', 'source': source, 'route': binding['route'], 'components': details})
        checked_materials, failed_materials = [], []
        material_rows = [(source, binding)
                         for source, bindings in sorted((material_routes or {}).items())
                         for binding in bindings]
        for (source, binding), (matches, details) in zip(material_rows, executor.map(
                check_route, (binding for _, binding in material_rows))):
            label = f"{source}:{binding['id']}"
            (checked_materials if matches else failed_materials).append(label)
            if details:
                probe_attempt_failures.append({'scope': 'material_route', 'source': source, 'id': binding['id'], 'route': binding['route'], 'components': details})
    return {'passed': not mismatched and not failed_routes and not failed_materials and bool(checked), 'anonymous': True,
            'checked_files': len(checked), 'mismatched_files': mismatched,
            'checked_changed_files': sorted(set(changed_paths)&set(checked)),
            'checked_paper_routes': checked_routes, 'failed_paper_routes': failed_routes,
            'checked_material_routes': checked_materials, 'failed_material_routes': failed_materials,
            'source_commit': source_commit, 'verified_at': now(), 'site_url': base,
            'probe_attempt_failures': probe_attempt_failures}


def ledger_events(papers, source_commit, site_url, receipt_sha256, at):
    return [{'event_id': f'live:{src}:{source_commit[:12]}', 'at': at, 'stage': 'live_verified', 'package_id': src,
             'primary_source_id': src, 'source_identity_verified': True, 'tier': 'gold', 'record_ids': ids,
             'commit': source_commit, 'url': site_url,
             'verification': {'anonymous': True, 'passed': True, 'receipt_sha256': receipt_sha256}}
            for src, ids in sorted(papers.items())]


def append_ledger_events(path, events):
    """Retries do not count a paper twice, even when the live receipt time changes."""
    path = Path(path)
    prior = {}
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                event = json.loads(line)
                if event.get('event_id'):
                    prior[event['event_id']] = event
    fresh = []
    for event in events:
        old = prior.get(event['event_id'])
        if old:
            identity = ('stage', 'package_id', 'primary_source_id', 'commit', 'record_ids')
            if any(old.get(key) != event.get(key) for key in identity):
                raise SystemExit(f"conflicting ledger event id: {event['event_id']}")
        else:
            fresh.append(event)
    if fresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as f:
            for event in fresh:
                f.write(json.dumps(event) + '\n')
    return len(fresh)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def stage_pages_workflow_name(src, site):
    """Rename only the Pages display header for renamed Source; old-source dry runs stay exact."""
    source_workflow = Path(src) / '.github/workflows/site-publish.yml'
    if not source_workflow.is_file():
        return False  # pre-workflow historical sources and small synthetic fixtures
    names = re.findall(rb'^name: ([^\r\n]+)', source_workflow.read_bytes(), re.M)
    if names == [LEGACY_SITE_PUBLISH_WORKFLOW_NAME.encode()]:
        return False
    if names != [SITE_PUBLISH_WORKFLOW_NAME.encode()]:
        raise SystemExit('Unexpected Source publisher workflow name')
    target = Path(site) / '.github/workflows/pages.yml'
    raw = target.read_bytes()
    headers = list(re.finditer(rb'^name: ([^\r\n]+)', raw, re.M))
    if len(headers) != 1 or headers[0].group(1) not in {
            LEGACY_PAGES_WORKFLOW_NAME.encode(), PAGES_WORKFLOW_NAME.encode()}:
        raise SystemExit('Unexpected Site Pages workflow name; preserve its job/check configuration')
    header = headers[0]
    changed = raw[:header.start(1)]+PAGES_WORKFLOW_NAME.encode()+raw[header.end(1):]
    if changed != raw:
        target.write_bytes(changed)
    return changed != raw


def stage_controls(src, site, allow, sync_gate_tools):
    stage_pages_workflow_name(src, site)
    # An old, exact historical replay must keep its original workflow bytes.
    if (Path(src) / 'tools/publication/pages_budget.py').is_file():
        from pages_budget import enforce_workflow_budget
        target = Path(site) / '.github/workflows/pages.yml'
        raw = target.read_bytes()
        updated = enforce_workflow_budget(raw)
        if updated != raw:
            target.write_bytes(updated)
    rc = Path(site) / '.release-control'
    rc.mkdir(exist_ok=True)
    shutil.copyfile(allow, rc / 'site-allowlist.json')
    shutil.copyfile(Path(src) / 'publication/asset-rights-registry.json', rc / 'asset-rights-registry.json')
    shutil.copyfile(Path(src) / 'publication/public-release-policy.json', rc / 'site-policy.json')
    if sync_gate_tools:
        tools = Path(site) / 'tools/mattersyn-release'
        if tools.exists():
            shutil.rmtree(tools)
        shutil.copytree(Path(src) / 'tools/mattersyn-release', tools,
                        ignore=shutil.ignore_patterns('__pycache__'))


def validate_browser_review(path, plan):
    if not path or not Path(path).is_file():
        raise SystemExit('--push requires a completed --review-receipt from the exact dry-run candidate')
    review = json.loads(Path(path).read_text(encoding='utf-8'))
    for key in ('source_commit', 'site_base_commit', 'release_id',
                'candidate_tree_sha256', 'preview_tree_sha256'):
        if review.get(key) != plan[key]:
            raise SystemExit(f'browser review does not match the prepared candidate: {key}')
    required = set(plan['review_routes'])
    checked = review.get('checked_routes', [])
    if (review.get('schema') != 'mattersyn-release-browser-review/1' or
            review.get('passed') is not True or not isinstance(review.get('reviewer'), str) or
            not review['reviewer'].strip() or not isinstance(review.get('reviewed_at'), str) or
            not review['reviewed_at'].strip() or not isinstance(checked, list) or
            not all(isinstance(route, str) for route in checked) or not required.issubset(set(checked))):
        raise SystemExit('browser review must attest a passed inspection of every required candidate route')
    return review


def validate_prepared(work, src, site, release_id, reviewer, sync_gate_tools, source_repo, site_url):
    path = Path(work) / 'release-plan.json'
    if not path.is_file():
        raise SystemExit('--push/--verify requires an existing --work from a successful dry run')
    plan = json.loads(path.read_text(encoding='utf-8'))
    if (plan.get('schema') != 'mattersyn-release-plan/1' or plan.get('source_path') != str(src) or
            plan.get('site_path') != str(site) or plan.get('release_id') != release_id or
            plan.get('reviewer') != reviewer or plan.get('sync_gate_tools') != sync_gate_tools or
            plan.get('source_repo') != source_repo or plan.get('site_url') != site_url):
        raise SystemExit('prepared release arguments differ from the dry run')
    if git(src, 'rev-parse', 'HEAD') != plan['source_commit']:
        raise SystemExit('source HEAD changed since candidate review')
    cand = Path(work) / 'candidate/project/recipe-atlas/dist'
    final = Path(work) / 'final/project/recipe-atlas/dist'
    preview = Path(work) / 'site-preview'
    for name, root, skip in (('candidate_tree_sha256', cand, ()), ('final_tree_sha256', final, ()),
                             ('preview_tree_sha256', preview, ('.git',))):
        if not root.is_dir() or tree_digest(root, skip) != plan[name]:
            raise SystemExit(f'prepared release changed since browser review: {name}')
    if plan['candidate_tree_sha256'] != plan['final_tree_sha256']:
        raise SystemExit('final build differs from the reviewed candidate')
    if (new_paper_routes(final, plan['new_papers']) != plan['paper_routes'] or
            new_material_routes(final, plan['new_papers']) != plan['material_routes']):
        raise SystemExit('required paper or material routes changed since browser review')
    required = sorted({binding['route'] for binding in plan['paper_routes'].values()} |
                      {binding['route'] for bindings in plan['material_routes'].values() for binding in bindings}) or ['index.html']
    if plan['review_routes'] != required:
        raise SystemExit('required browser routes changed since candidate review')
    if sha256(Path(work) / 'site-allowlist.json') != plan['allowlist_sha256']:
        raise SystemExit('site allowlist changed since the dry run')
    for name, file in (('site_manifest_sha256', 'site-manifest.json'),
                       ('site_boundary_sha256', 'site-boundary.json')):
        if sha256(Path(work) / file) != plan[name]:
            raise SystemExit(f'prepared site gate receipt changed since the dry run: {file}')
    if tree_digest(Path(work) / 'site-stage') != plan['site_stage_tree_sha256']:
        raise SystemExit('prepared site boundary output changed since the dry run')
    boundary = json.loads((Path(work) / 'site-boundary.json').read_text(encoding='utf-8'))
    if boundary.get('status') != 'passed':
        raise SystemExit('prepared site boundary gate did not pass')
    return plan


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--source', required=True, type=Path, help='clean source checkout at the commit to release')
    ap.add_argument('--site', required=True, type=Path, help='clean nanoxtalsyn-site checkout on main')
    ap.add_argument('--work', required=True, type=Path, help='new for dry run; reuse for push and live re-verification')
    ap.add_argument('--release-id', required=True)
    ap.add_argument('--reviewer', required=True, help='who approved the papers in this batch (quick audit)')
    ap.add_argument('--review-receipt', type=Path, help='completed browser review of the exact dry-run candidate; required for --push')
    ap.add_argument('--push', action='store_true', help='publish the previously prepared and browser-reviewed candidate')
    ap.add_argument('--verify', action='store_true', help='after --push check live, or retry checking a previously pushed release')
    ap.add_argument('--ledger', type=Path, help='private metrics ledger (JSONL) to append live_verified events to')
    ap.add_argument('--sync-gate-tools', action='store_true', help='also copy tools/mattersyn-release into the site')
    ap.add_argument('--retire-generated-raw', action='store_true', help='fresh dry run only: remove own copied raw inputs after each successful build; retain every dist and check')
    ap.add_argument('--raw-workspace', type=Path, help='explicit absolute existing workspace containing --work; required with raw retirement or phase budgets')
    ap.add_argument('--phase-budget', type=Path, help='optional complete positive per-step owned peak JSON; fresh free minus peak must retain fixed100GiB')
    ap.add_argument('--source-repo', default=SOURCE_REPO)
    ap.add_argument('--site-url', default=SITE_URL)
    ap.add_argument('--skip-ci-check', action='store_true', help='dry runs only: do not require source CI success')
    ap.add_argument('--wait-ci', type=float, default=0, metavar='MINUTES', help='wait up to MINUTES for source CI to finish')
    a = ap.parse_args()
    py = sys.executable
    src, site, work = a.source.resolve(), a.site.resolve(), a.work.resolve()
    if a.raw_workspace is not None and not (a.retire_generated_raw or a.phase_budget):
        raise SystemExit('--raw-workspace requires raw retirement or phase budgets')
    raw_workspace = _raw_work_scope(work, a.raw_workspace) if (a.retire_generated_raw or a.phase_budget) else None
    capacity = _PhaseCapacity(a.phase_budget, work, raw_workspace, src, site) if a.phase_budget else None
    times = {}; t0 = time.monotonic()
    def mark(stage): times[stage] = round(time.monotonic() - t0, 1)

    for repo in (src, site):
        if work == repo or work.is_relative_to(repo):
            raise SystemExit('--work must be outside both checkouts')
        if git(repo, 'status', '--porcelain', '--untracked-files=all'):
            raise SystemExit(f'checkout is not clean: {repo}')
    if a.push and a.skip_ci_check:
        raise SystemExit('--skip-ci-check is only for dry runs')
    if a.push and not a.verify:
        raise SystemExit('--push requires --verify so every new paper route is checked after deployment')
    if a.retire_generated_raw and (a.push or a.verify):
        raise SystemExit('--retire-generated-raw applies only to a fresh dry run')
    if a.push or a.verify:
        if capacity: capacity.admit('publication', 'validate')
        plan = validate_prepared(work, src, site, a.release_id, a.reviewer, a.sync_gate_tools,
                                 a.source_repo, a.site_url)
        commit = plan['source_commit']
        final = work / 'final/project/recipe-atlas/dist'
        summary = json.loads((work / 'release-summary.json').read_text(encoding='utf-8'))
        if a.push:
            if not any(plan[key] for key in ('files_added', 'files_changed', 'files_removed')):
                raise SystemExit('website content unchanged; nothing to publish')
            if (work / 'push-receipt.json').exists():
                raise SystemExit('this release was already pushed; use --verify alone to retry the live check')
            if git(site, 'rev-parse', 'HEAD') != plan['site_base_commit']:
                raise SystemExit('site HEAD changed since candidate review')
            validate_browser_review(a.review_receipt, plan)
            ok, seen = wait_for_ci(a.source_repo, commit, a.wait_ci)
            if not ok:
                raise SystemExit(f'source CI has not passed for {commit} (runs: {seen}); wait for CI')
            added_papers = plan['new_papers']
            if capacity: capacity.admit('publication', 'copy')
            stage_dist(final, site)
            if capacity: capacity.admit('publication', 'controls')
            stage_controls(src, site, work / 'site-allowlist.json', a.sync_gate_tools)
            if tree_digest(site, ('.git',)) != plan['preview_tree_sha256']:
                raise SystemExit('site staging differs from the reviewed, gated preview')
            if capacity: capacity.admit('publication', 'git')
            git(site, 'add', '-A')
            body = '\n'.join(f'- {p} ({len(added_papers[p])} records)' for p in sorted(added_papers)) or '- no new source papers'
            run(['git', '-C', site, 'commit', '-q', '-m', f'Publish {len(added_papers)} papers ({a.release_id})', '-m',
                 f'Built from {SOURCE_REPO} {commit}.\n\n{body}'])
            run(['git', '-C', site, 'push', '-q', 'origin', 'HEAD:main'])
            pushed = {'source_commit': commit, 'site_commit': git(site, 'rev-parse', 'HEAD'), 'pushed_at': now()}
            write_json(work / 'push-receipt.json', pushed)
            summary.update(pushed=True, site_commit=pushed['site_commit'])
            mark('push')
        else:
            pushed_path = work / 'push-receipt.json'
            if not pushed_path.is_file():
                raise SystemExit('--verify without --push requires a previously pushed release in this --work path')
            pushed = json.loads(pushed_path.read_text(encoding='utf-8'))
            if (pushed.get('source_commit') != commit or git(site, 'rev-parse', 'HEAD') != pushed.get('site_commit') or
                    not site_built_from(site, commit)):
                raise SystemExit('site checkout no longer matches the pushed release')
        if capacity: capacity.admit('publication', 'verify')
        result = verify_live(a.site_url, final, commit, plan['paper_routes'], plan['material_routes'],
                             changed_paths=sorted(set(plan['files_added'])|set(plan['files_changed'])))
        receipt = work / 'live-verification.json'
        write_json(receipt, result)
        summary['live_verification'] = {k: result.get(k) for k in
                                        ('passed', 'checked_files', 'mismatched_files', 'checked_paper_routes',
                                         'failed_paper_routes', 'checked_material_routes',
                                         'failed_material_routes', 'reason')}
        mark('live_verification')
        if result['passed'] and a.ledger:
            events = ledger_events(plan['new_papers'], commit, a.site_url, sha256(receipt), result['verified_at'])
            summary['ledger_events'] = append_ledger_events(a.ledger, events)
        summary['stage_seconds'] = times
        write_json(work / 'release-summary.json', summary)
        print(json.dumps(summary, indent=1))
        return 0 if result['passed'] else 1

    if a.retire_generated_raw and work.exists():
        raise SystemExit('raw-input lifecycle cannot adopt an existing work directory')
    if work.exists() and any(work.iterdir()):
        raise SystemExit('dry-run --work must be new or empty')
    commit = git(src, 'rev-parse', 'HEAD')
    site_base = git(site, 'rev-parse', 'HEAD')
    if not a.skip_ci_check:
        ok, seen = wait_for_ci(a.source_repo, commit, a.wait_ci)
        if not ok:
            raise SystemExit(f'source CI has not passed for {commit} (runs: {seen}); push it and wait for CI')
    if capacity: capacity.admit('candidate', 'snapshot')
    work.mkdir(parents=True, exist_ok=not a.retire_generated_raw)
    raw_lifecycle = _FreshRawCopies(work, raw_workspace) if a.retire_generated_raw else None
    mark('checks')
    snap = work / 'snapshot.json'
    run([py, src / 'recipe-atlas/scripts/make_runtime_snapshot.py', '--root', src, '--blueprint', src / 'publication/build-inputs.json', '--output', snap], cwd=src)
    common = ['--snapshot', snap, '--registry', src / 'publication/asset-rights-registry.json',
              '--artifact-transform', src / 'tools/publication/source_link_artifacts.py']
    if capacity: capacity.admit('candidate', 'build')
    if raw_lifecycle: raw_lifecycle.arm('candidate')
    run([py, src / 'recipe-atlas/scripts/build_release.py', '--candidate', '--output', work / 'candidate', *common], cwd=src)
    if raw_lifecycle: raw_lifecycle.retire('candidate')
    cand = work / 'candidate/project/recipe-atlas/dist'
    mark('candidate_build')
    if capacity: capacity.admit('final', 'allowlist')
    allow = work / 'site-allowlist.json'
    run([py, src / 'tools/publication/prepare_allowlist.py', '--root', cand, '--guard', src / 'tools/mattersyn-release/public_release_guard.py',
         '--policy', src / 'publication/public-release-policy.json', '--registry', src / 'publication/asset-rights-registry.json',
         '--repo', 'mattersyn-site', '--source-commit', commit, '--release-id', a.release_id, '--reviewer', a.reviewer, '--out', allow], cwd=src)
    if capacity: capacity.admit('final', 'build')
    if raw_lifecycle: raw_lifecycle.arm('final')
    run([py, src / 'recipe-atlas/scripts/build_release.py', '--output', work / 'final', *common,
         '--gate', src / 'tools/mattersyn-release/gate.py', '--allowlist', allow, '--policy', src / 'publication/public-release-policy.json'], cwd=src)
    if raw_lifecycle: raw_lifecycle.retire('final')
    final = work / 'final/project/recipe-atlas/dist'
    candidate_hash = tree_digest(cand)
    if candidate_hash != tree_digest(final):
        raise SystemExit('final build differs from the reviewed candidate; stop and investigate')
    mark('final_build')
    added_papers = new_papers(site, final)
    paper_routes = new_paper_routes(final, added_papers)
    material_routes = new_material_routes(final, added_papers)
    preview = work / 'site-preview'
    if capacity: capacity.admit('staging', 'worktree')
    git(site, 'worktree', 'add', '--detach', str(preview), 'HEAD')
    if capacity: capacity.admit('staging', 'copy')
    added, changed, removed = stage_dist(final, preview)
    if capacity: capacity.admit('staging', 'controls')
    stage_controls(src, preview, allow, a.sync_gate_tools)
    rc = preview / '.release-control'
    # The site boundary gate executes from the reviewed preview worktree. Suppress
    # Python bytecode there: an incidental __pycache__ would otherwise enter the
    # preview tree hash but never be staged into the publish checkout.
    if capacity: capacity.admit('staging', 'export')
    run([py, '-B', preview / 'tools/mattersyn-release/export_release.py', '--source-root', preview,
         '--destination', work / 'site-stage', '--allowlist', rc / 'site-allowlist.json',
         '--registry', rc / 'asset-rights-registry.json', '--policy', rc / 'site-policy.json',
         '--repo', 'mattersyn-site', '--manifest-out', work / 'site-manifest.json',
         '--report-out', work / 'site-boundary.json'], cwd=preview)
    mark('stage_and_site_gate')
    review_routes = sorted({binding['route'] for binding in paper_routes.values()} |
                           {binding['route'] for bindings in material_routes.values() for binding in bindings}) or ['index.html']
    plan = {'schema': 'mattersyn-release-plan/1', 'source_path': str(src), 'site_path': str(site),
            'release_id': a.release_id, 'reviewer': a.reviewer, 'sync_gate_tools': a.sync_gate_tools,
            'source_repo': a.source_repo, 'site_url': a.site_url,
            'source_commit': commit, 'site_base_commit': site_base, 'new_papers': added_papers,
            'paper_routes': paper_routes, 'material_routes': material_routes, 'review_routes': review_routes,
            'candidate_tree_sha256': candidate_hash, 'final_tree_sha256': tree_digest(final),
            'preview_tree_sha256': tree_digest(preview, ('.git',)), 'allowlist_sha256': sha256(allow),
            'site_manifest_sha256': sha256(work / 'site-manifest.json'),
            'site_boundary_sha256': sha256(work / 'site-boundary.json'),
            'site_stage_tree_sha256': tree_digest(work / 'site-stage'),
            'files_added': added, 'files_changed': changed, 'files_removed': removed,
            'generated_raw_inputs_retired': bool(raw_lifecycle)}
    if capacity: capacity.admit('staging', 'receipts')
    write_json(work / 'release-plan.json', plan)
    template = {'schema': 'mattersyn-release-browser-review/1', 'source_commit': commit,
                'site_base_commit': site_base, 'release_id': a.release_id,
                'candidate_tree_sha256': candidate_hash, 'preview_tree_sha256': plan['preview_tree_sha256'],
                'passed': False, 'reviewer': '', 'reviewed_at': '',
                'checked_routes': [], 'required_routes': review_routes, 'notes': ''}
    write_json(work / 'browser-review.template.json', template)
    summary = {'release_id': a.release_id, 'source_commit': commit, 'new_papers': sorted(added_papers),
               'new_records': sum(len(v) for v in added_papers.values()), 'files_added': len(added),
               'files_changed': len(changed), 'files_removed': len(removed), 'pushed': False,
               'candidate_tree_sha256': candidate_hash, 'required_browser_routes': review_routes,
               'preview_path': str(preview), 'stage_seconds': times}
    if not (added or changed or removed):
        summary['note'] = 'website content unchanged; nothing to publish'
    write_json(work / 'release-summary.json', summary)
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
