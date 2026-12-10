"""Maintain exact new-paper verification when Site Git main never reached Pages."""
from hashlib import sha256
import json
import re
from pathlib import Path

from compact_pages_cutover_checks import COMMIT, require

SCHEMA='nanoxtalsyn-compact-served-predecessor/1'
RECORD=re.compile(r'data/records/([A-Za-z0-9][A-Za-z0-9_-]*)\.json')
SITE_URL='https://cuiyist.github.io/nanoxtalsyn-site/'


def checked_recovery_scope(scope,site_base,served_parent,served_snapshot,failed_run,added_paths):
    """Check independent immutable Git and anonymous Pages facts; accept no later candidate as live."""
    require(scope.get('schema')==SCHEMA and
            all(COMMIT.fullmatch(scope[k]) for k in ('site_base','served_site','served_source')) and
            scope['site_base']==site_base and scope['served_site']==served_parent and served_parent!=site_base and
            type(scope['failed_pages_run']) is int and scope['failed_pages_run']>0,
            'The successful served predecessor must be the actual failed Git tip parent')
    require(failed_run.get('id')==scope['failed_pages_run'] and failed_run.get('head_sha')==site_base and
            failed_run.get('head_branch')=='main' and failed_run.get('status')=='completed' and
            failed_run.get('path','').split('@')[0]=='.github/workflows/pages.yml' and
            failed_run.get('conclusion') in {'failure','cancelled','timed_out'},
            'Do not recover a successful or non-Pages candidate; require the exact failed workflow')
    require(sha256(served_snapshot).hexdigest()==scope['served_snapshot_sha256'] and
            json.loads(served_snapshot)['source_commit']==scope['served_source'],
            'The ordinary anonymous Source snapshot must still show the earlier successful Pages commit')
    rows=scope['never_served_record_paths']; records={path for path in added_paths if RECORD.fullmatch(path)}
    require(type(rows) is list and rows==sorted(records) and 0<len(records)<=200,
            'Hold if any actual failed-tip record is missing or any already-served one was added')
    return {RECORD.fullmatch(path)[1] for path in records}


def merge_pending_records(older_ids, current_additions, full_build_groups, intake_pins):
    expected={RECORD.fullmatch(r['path'])[1] for r in intake_pins['files'] if r['kind']=='canonical_record'}
    previously_omitted={rid for rs in full_build_groups.values() for rid in rs if rid in older_ids}
    known_new={rid for rs in current_additions.values() for rid in rs}
    require(older_ids==previously_omitted and not (older_ids&known_new) and
            expected==older_ids|known_new and len(expected)==intake_pins['canonical_records'],
            'All records from both the failed tip and the new release must remain under ordinary intake verification')
    result={source:list(ids) for source,ids in current_additions.items()}
    for source,ids in full_build_groups.items():
        overlapping=[rid for rid in ids if rid in older_ids]
        if overlapping:
            require(set(overlapping)==set(ids) and source not in result,
                    'A previously failed-paper recovery must not claim records from an already served paper group')
            result[source]=sorted(overlapping)
    require(len(result)<=200,'Split the new-paper release instead of weakening the ordinary release limit')
    return result
