"""Reconcile independent Y2/Y3/Y4 receipts before switching the primary site.

This does not upload, modify or approve any tree. The normal publisher's
boundary, branding, Pages and anonymous checks still run independently.
"""
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from pages_budget import MAX_SITE_BYTES, deploy_seconds
from pages_mirror_verification import MIRRORS, inventory_digest, verification_groups


RELEASES = 'https://github.com/cuiyist/nanoxtalsyn-site/releases/download/'
DOWNLOAD_NAMES = {'synthesis-records.zip','reader-presentation.zip','recipe-structure-pairs-and-training-exports.zip'}
PAGE_TYPES = {'home','material','record','paper','paper-review','library','inventory','dataset','evidence'}
SHA256 = re.compile('[a-f0-9]{64}')
COMMIT = re.compile('[a-f0-9]{40}')
VERIFIED_FILE_FIELDS = ('path','sha256','bytes','content_class','source_refs')
EXPORT_FILE_FIELDS = {'source_sha256','projection_reason'}


def require(condition,message):
    if not condition:
        raise ValueError(message)


def exact_boundary(manifest, report, rows, repo, source):
    # A native stage v1 inventory does not carry the independent report's
    # verdict. An export v1 manifest adds a verdict and projection metadata,
    # but its snapshot is the separately verified stage-row projection.
    exported='status' in manifest
    require(manifest.get('schema_version')=='mattersyn-public-release-manifest/1' and
            report.get('schema_version')=='mattersyn-public-boundary-report/1' and
            (not exported or manifest['status']=='passed') and report.get('status')=='passed' and
            manifest['repo']==report['repo']==repo and manifest['source_commit']==source and
            report['failure_count']==0 and report.get('failures')==[] and
            report['checked_files']==report['passed_files']==manifest['file_count']==len(rows),
            'An independent complete boundary must pass for each exact candidate')
    files=manifest['files']
    fields=set(VERIFIED_FILE_FIELDS) | (EXPORT_FILE_FIELDS if exported else set())
    require(isinstance(files,list) and all(isinstance(row,dict) and row.keys()==fields and
            (not exported or row['source_sha256']==row['sha256'] and
             isinstance(row['projection_reason'],str) and bool(row['projection_reason'])) for row in files),
            'Boundary rows must use the native receipt format and preserve the approved export bytes')
    verified=[{key:row[key] for key in VERIFIED_FILE_FIELDS} for row in files]
    pinned=sha256(json.dumps(verified,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    require(manifest['snapshot_sha256']==pinned and len(files)==len(rows) and
            {r['path']:{k:r[k] for k in ('bytes','sha256')} for r in files}==rows,
            'Boundary file hashes differ from the assembled payload')


def exact_preview(browser, inventory, source):
    require(browser.get('source_commit')==source and browser.get('passed') is True and
            browser.get('anonymous') is False and browser.get('byte_verification_is_separate') is True and
            browser.get('primary_inventory_sha256')==inventory_digest(inventory),
            'A full preview browser check must pass for the exact Source')
    results=browser['route_checks']
    nonrecord={k for k in inventory if k.endswith('.html') and not k.startswith('records/')}
    for device in ('desktop','phone'):
        checks=[r for r in results if r['device']==device]
        paths=[r['route'].split('?')[0].split('#')[0] for r in checks]
        require(nonrecord<=set(paths)<=inventory.keys() and all(r['passed'] is True for r in checks) and
                PAGE_TYPES<={r['kind'] for r in checks} and
                {'material','paper-review'}<={r['kind'] for r in checks if r.get('figure') is True},
                f'Incomplete or unsuccessful {device} route and figure coverage')


def exact_mirror_receipt(rows, source, host, jobs, run, attempt, repo):
    groups=verification_groups(rows)
    require(host.get('schema')=='nanoxtalsyn-figure-mirror-verification/1' and host.get('passed') is True and
            host.get('anonymous') is True and host['source_commit']==source and COMMIT.fullmatch(host['mirror_commit']) and
            host.get('mirror_repo','mattersyn2')==repo and host.get('mirror_url',MIRRORS['mattersyn2'])==MIRRORS[repo] and
            host['inventory_sha256']==inventory_digest(rows) and host['checked_files']==len(rows) and
            host['checked_bytes']==sum(v['bytes'] for v in rows.values()) and len(host['groups'])==len(groups),
            'The complete figure mirror must already pass anonymous byte comparison on the intended host')
    for group,(paths,amount) in zip(host['groups'],groups,strict=True):
        require(group['passed'] and not group['mismatched'] and group['files']==len(paths) and group['bytes']==amount and
                group['checked_scope_sha256']==sha256(('\n'.join(paths)+'\n').encode()).hexdigest(),
                'The published figure mirror has unverified paths')
    return deploy_seconds(jobs,run_id=run,attempt=attempt,site_commit=host['mirror_commit'])


def validate_cutover_prerequisites(stage, *, main_boundary, mirror_boundary, browser, downloads,
                                    mirror_verification, mirror_jobs, mirror_run, mirror_attempt,
                                    mirror3=None):
    require(not stage.get('independent_local_runtime_experiment_not_stock_final'),
            'A detached local runtime experiment cannot be used for cutover')
    source=stage['source_commit']
    require(COMMIT.fullmatch(source) and stage['archive_source']==source and
            stage.get('verified_public_or_released') is False and stage.get('publication_credit')==0,
            'Only exact still-unpublished, independently assembled Source may cut over')
    main,mirror=stage['main_inventory'],stage['mirror_inventory']
    third=stage.get('mirror3_inventory')
    require((third is None)==(mirror3 is None) and
            (third is not None or not any(k.startswith('mirror3_') for k in stage)),
            'The stage needs one exact independent proof for every declared figure mirror')
    inventories=[('main',main),('mirror',mirror)]
    if third is not None:inventories.append(('mirror3',third))
    for name,rows in inventories:
        total=sum(r['bytes'] for r in rows.values())
        require(0<total<=MAX_SITE_BYTES and total==stage[f'{name}_candidate_bytes'] and
                len(rows)==stage[f'{name}_candidate_files'] and
                all(set(x)=={'bytes','sha256'} and type(x['bytes']) is int and x['bytes']>=0 and
                    SHA256.fullmatch(x['sha256']) for x in rows.values()),f'Invalid exact {name} Pages budget')
    exact_boundary(*main_boundary,main,'mattersyn-site',source)
    exact_boundary(*mirror_boundary,mirror,'mattersyn2',source)
    if third is not None:
        exact_boundary(*mirror3['boundary'],third,'mattersyn3',source)
        require(browser.get('mirror3_inventory_sha256')==inventory_digest(third),
                'Y4 preview must include the exact third host')
        for device in ('desktop','phone'):
            for repo, inventory in (('mattersyn2',mirror),('mattersyn3',third)):
                origin=MIRRORS[repo]
                require(any(r['device']==device and r.get('figure') is True and r.get('passed') is True and
                            (asset:=r.get('figure_asset','')).startswith(origin) and
                            urlsplit(asset).path[len(urlsplit(origin).path):] in inventory
                            for r in browser['route_checks']),
                        f'Y4 preview must open a verified {repo} figure with zoom and citation on {device}')
    exact_preview(browser,main,source)

    expected_assets=stage['download_assets']
    require(downloads.get('schema')=='nanoxtalsyn-pages-download-verification/1' and downloads.get('passed') is True and
            downloads.get('anonymous') is True and downloads['source_commit']==source and downloads['tag']=='data-'+source and
            downloads['assets']==expected_assets and expected_assets.keys()==DOWNLOAD_NAMES and
            all(value['url']==RELEASES+'data-'+source+'/'+name and 0<value['bytes']<2**31 and
                SHA256.fullmatch(value['sha256']) for name,value in expected_assets.items()),
            'The exact public downloads must match all three approved archives')

    host=mirror_verification
    timing=exact_mirror_receipt(mirror,source,host,mirror_jobs,mirror_run,mirror_attempt,'mattersyn2')
    extra={}
    if third is not None:
        proof=mirror3['verification']
        proof_timing=exact_mirror_receipt(third,source,proof,mirror3['jobs'],mirror3['run'],mirror3['attempt'],'mattersyn3')
        extra={'mirror3_commit':proof['mirror_commit'],'mirror3_timing':proof_timing,
               'mirror3_inventory_sha256':inventory_digest(third)}
    return {'source_commit':source,'mirror_commit':host['mirror_commit'],'mirror_timing':timing,
            'main_inventory_sha256':inventory_digest(main),'mirror_inventory_sha256':inventory_digest(mirror),
            'preview_and_dependencies_passed':True,'required_normal_primary_publisher_checks_still_apply':True,
            'publication_credit':0,**extra}
