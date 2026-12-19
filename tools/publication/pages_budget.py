"""Exact, fail-closed GitHub Pages capacity and deployed-step checks."""

from datetime import datetime
import os
from pathlib import Path
import stat


MAX_SITE_BYTES = 900_000_000
MAX_DEPLOY_SECONDS = 600
DEPLOY_STEP = 'Deploy the validated Pages artifact'


def stage_budget(root, limit=MAX_SITE_BYTES):
    """Measure the validated directory that is passed to upload-pages-artifact."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Pages payload must be an existing regular directory')
    total = count = 0

    def walk_error(error):
        raise error

    for base, directories, files in os.walk(root, onerror=walk_error, followlinks=False):
        directory = Path(base)
        for name in directories:
            if not stat.S_ISDIR((directory / name).lstat().st_mode):
                raise ValueError('Pages payload contains a non-regular directory')
        for name in files:
            item = (directory / name).lstat()
            if not stat.S_ISREG(item.st_mode):
                raise ValueError('Pages payload contains a non-regular file')
            total += item.st_size
            count += 1
    if not count:
        raise ValueError('Validated Pages payload has no files')
    if total > limit:
        raise ValueError(f'Validated Pages payload exceeds {limit:,} bytes: {total:,} bytes across {count:,} files')
    return {'published_bytes': total, 'published_files': count, 'max_published_bytes': limit}


def deploy_seconds(job_list, *, run_id, attempt, site_commit, limit=MAX_DEPLOY_SECONDS):
    """Measure the exact deploy step; workflow setup/validation is not deployment."""
    candidates = [job for job in job_list if job.get('name')=='deploy'
                  and job.get('run_id')==run_id and job.get('run_attempt')==attempt
                  and job.get('head_sha')==site_commit]
    if len(candidates)!=1:
        raise ValueError('No unique deploy job bound to the successful run attempt and Site commit')
    job, = candidates
    steps = [step for step in job.get('steps', []) if step.get('name') == DEPLOY_STEP]
    if job.get('status')!='completed' or job.get('conclusion')!='success' or len(steps)!=1:
        raise ValueError('No unique completed successful Pages deploy step')
    step, = steps
    if step.get('status')!='completed' or step.get('conclusion')!='success':
        raise ValueError('Pages deploy step has not succeeded')
    try:
        def timestamp(key):
            value = step[key]
            if not isinstance(value, str) or not value.endswith('Z'):
                raise ValueError('Expected a UTC timestamp')
            return datetime.fromisoformat(value[:-1]+'+00:00')
        start, end = timestamp('started_at'), timestamp('completed_at')
    except (ValueError, AttributeError, KeyError) as exc:
        raise ValueError('Pages deploy step has invalid or missing UTC timestamps') from exc
    seconds = (end-start).total_seconds()
    if not 0 < seconds < limit:
        raise ValueError(f'Pages deploy step took {seconds:g} seconds; must be under {limit} seconds')
    return {'run_id':run_id,'attempt':attempt,'job_id':job['id'],'deployment_seconds':seconds,
            'max_deployment_seconds':limit,'started_at':step['started_at'],'completed_at':step['completed_at']}


def enforce_workflow_budget(raw):
    """Make two exact insertions in the existing Site workflow; refuse drift."""
    newline = b'\r\n' if b'\r\n' in raw else b'\n'
    text = raw.replace(b'\r\n',b'\n')
    upload = (b'      - name: Upload only the validated stage\n'
              b'        uses: actions/upload-pages-artifact@v3\n'
              b'        with:\n'
              b'          path: ${{ runner.temp }}/mattersyn-site-stage\n')
    deployment = (b'      - name: Deploy the validated Pages artifact\n'
                  b'        id: deployment\n'
                  b'        uses: actions/deploy-pages@v4\n')
    sized = b'''      - name: Check validated Pages payload byte budget
        env:
          STAGE: ${{ runner.temp }}/mattersyn-site-stage
        run: |
          python - "$STAGE" <<'PAGES_BUDGET_PY'
          from pathlib import Path
          import stat
          import sys
          root = Path(sys.argv[1])
          total = count = 0
          for path in root.rglob('*'):
              mode = path.lstat().st_mode
              if stat.S_ISREG(mode):
                  count += 1
                  total += path.stat().st_size
              elif not stat.S_ISDIR(mode):
                  raise SystemExit('Non-regular path in the Pages payload')
          print(f'Pages payload: {total:,} bytes; {count:,} files')
          if not count or total > @MAX_SITE_BYTES@:
              raise SystemExit('Validated Pages artifact exceeds the configured capacity')
          PAGES_BUDGET_PY

'''.replace(b'@MAX_SITE_BYTES@',str(MAX_SITE_BYTES).encode())
    timing = f'        with:\n          timeout: {MAX_DEPLOY_SECONDS * 1000}\n'.encode()
    if text.count(upload)!=1 or text.count(deployment)!=1:
        raise ValueError('Site Pages workflow changed; exact budget insertion cannot be verified')
    has_size = sized + upload in text
    has_timeout = deployment + timing in text
    previous = b'        with:\n          timeout: 300000\n'
    if (has_size and text.count(sized)==1 and text.count(previous)==1
            and deployment + previous in text and text.count(b'timeout:')==1):
        return text.replace(deployment+previous,deployment+timing,1).replace(b'\n',newline)
    if has_size and has_timeout and text.count(sized)==text.count(timing)==1:
        return raw
    if (has_size or has_timeout or b'Check validated Pages payload byte budget' in text or
            text[text.index(deployment)+len(deployment):].startswith(b'        with:')):
        raise ValueError('Conflicting Pages budget settings; preserve the existing workflow')
    return text.replace(upload,sized+upload,1).replace(deployment,deployment+timing,1).replace(b'\n',newline)
