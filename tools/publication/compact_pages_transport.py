"""Select an exact, independently gated compact payload for the normal publisher."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re

from compact_pages_attachment import bind_attachment, inventory
from compact_pages_cutover_checks import require
from pages_budget import MAX_SITE_BYTES
from pages_mirror_verification import inventory_digest


SCHEMA='nanoxtalsyn-compact-pages-transport/1'
PAYLOAD=Path('compact/preview/main')
ASSEMBLY=Path('compact/preview/compact-stage.private.json')
PROOFS=Path('compact/proofs.private.json')
ALLOWLIST=Path('compact/control/site-allowlist.json')
INTAKE_PINS=Path('compact/control/intake-pins.json')
NEEDED={'index.html','404.html','.nojekyll','data/release-snapshot.json',
        'dataset.html','data/dataset-manifest.json','figure-delivery-index.mjs'}


def read_file(work,relative):
    p=Path(work)/relative
    require(p.is_file() and p.resolve(strict=True)==p,'Missing or aliased compact control')
    return p.read_bytes()


def validate_payload(rows, controls, recovery):
    require(NEEDED<=rows.keys() and set(recovery)<=rows.keys(),
            'Compact payload cannot omit a normal primary or recovery route')
    folded=set()
    for key in rows:
        p=PurePosixPath(key)
        require(p.as_posix()==key and not p.is_absolute() and '..' not in p.parts and
                '\\' not in key and ':' not in key and not any(ord(c)<32 for c in key) and
                p.parts and p.parts[0].casefold() not in controls and key.casefold() not in folded,
                'Unsafe, aliased or controlled compact payload path')
        folded.add(key.casefold())
    total=sum(r['bytes'] for r in rows.values())
    require(0<total<=MAX_SITE_BYTES,'Compact payload exceeds the Pages size limit')
    return {'bytes':total,'files':len(rows),'inventory_sha256':inventory_digest(rows)}


def checked_allowlist(work,source,build,rows):
    raw=read_file(work,ALLOWLIST)
    value=json.loads(raw)
    pub=source/'publication'
    require(value.get('schema_version')=='mattersyn-public-release-allowlist/1' and
            value.get('repo')=='mattersyn-site' and value.get('source_commit')==build['source_commit'] and
            value.get('release_id')==build['release_id'] and
            value.get('policy_sha256')==sha256((pub/'public-release-policy.json').read_bytes()).hexdigest() and
            value.get('asset_rights_registry_sha256')==sha256((pub/'asset-rights-registry.json').read_bytes()).hexdigest(),
            'Independent compact allowlist does not match current Source policy and registry bytes')
    entries=value['files']
    require(len(entries)==len(rows) and rows=={
        v['path']:{'bytes':v['bytes'],'sha256':v['sha256']} for v in entries} and
        all(v.get('decision')=='allow' and v.get('review_status')=='approved' for v in entries),
        'Compact allowlist does not cover precisely the checked compact file tree')
    return {'bytes':len(raw),'sha256':sha256(raw).hexdigest()}


def intake_binding(work, build, stage, expected_ids):
    path=work/INTAKE_PINS
    if not expected_ids and not path.exists():
        require(not stage.get('protected_intake_originals'),'An intake protection list has no bound release')
        return None
    raw=read_file(work,INTAKE_PINS)
    doc=json.loads(raw)
    require(doc.get('schema')=='nanoxtalsyn-compact-intake-delivery-scope/1' and
            doc.get('source_commit')==build['source_commit'],'New papers require the complete exact normal intake pins')
    entries=doc['files']
    records={f'data/records/{rid}.json' for rid in expected_ids}
    recorded={row['path'] for row in entries if row['kind']=='canonical_record'}
    names={row['path'] for row in entries}
    main=stage['main_inventory']
    require(records==recorded and len(names)==len(entries) and
            len(records)==doc['canonical_records'] and len(entries)-len(records)==doc['registered_assets'],
            'The compact intake scope must cover all actual new canonical records')
    exact=stage.get('exact_mirror_routes',{})
    moved={}
    for row in entries:
        key=row['path']
        origin=main
        if key in exact:
            host,target,digest=exact[key]
            require(host in ('mirror','mirror3') and key==target and digest==row['sha256'] and
                    key in stage['protected_intake_originals'] and
                    re.fullmatch(r'assets/paper-reviews/(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)+[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.png',key)
                    and key not in main and key not in stage.get(('mirror3' if host=='mirror' else 'mirror3')+'_inventory',{}),
                    'Not an exact one-host delivery of a registered paper figure')
            origin=stage[host+'_inventory']
            moved[key]=host
        require(set(row)=={'path','bytes','sha256','kind'} and key in origin and
                type(row['bytes']) is int and row['bytes']>0 and
                origin[key]=={k:row[k] for k in ('bytes','sha256')} and
                (key in records or row['kind']=='registered_asset' and key.startswith('assets/') and
                 row['bytes']<=8_000_000 and re.fullmatch('[a-f0-9]{64}',row['sha256'])),
                'An ordinary intake verification byte changed, moved or exceeds its size bound')
    total=sum(v['bytes'] for v in entries)
    receipt=len(json.dumps({'files':[{**r,'http_status':200,'expected_sha256':r['sha256'],'pass':True}
                                    for r in entries]},ensure_ascii=False,indent=2).encode())
    require(total==doc['payload_bytes'] and 0<total<125_000_000 and 0<receipt<450_000 and
            set(stage['protected_intake_originals'])<=names,
            'The normal intake byte/receipt bounds and complete scope still apply')
    return {'sha256':sha256(raw).hexdigest(),'bytes':len(raw),'intake_files':len(entries),
            'intake_verification_payload_bytes':total, **({'verified_by_mirror':moved} if moved else {})}


def select_at_stage(work,source,build,site_base,control_paths,recovery,expected_ids=()):
    work,source=Path(work).resolve(strict=True),Path(source).resolve(strict=True)
    primary=work/PAYLOAD
    require(primary.is_dir() and primary.resolve(strict=True)==primary,'Exact compact payload must already exist')
    stage=json.loads(read_file(work,ASSEMBLY))
    proofs=json.loads(read_file(work,PROOFS))
    intake=intake_binding(work,build,stage,expected_ids)
    attachment=bind_attachment(build=build,stock=work/'final',primary=primary,
                               previous_site=site_base,stage=stage,proofs=proofs)
    rows=stage['main_inventory']
    report=validate_payload(rows,{v.casefold() for v in control_paths},recovery)
    require(attachment['preview_and_dependencies_passed'] is True and attachment['publication_credit']==0 and
            attachment['main_inventory_sha256']==report['inventory_sha256'] and
            attachment['primary_payload_bytes']==report['bytes'] and
            attachment['primary_payload_files']==report['files'],'Exact compact attachment does not match stage')
    binding={'schema':SCHEMA,'source_commit':build['source_commit'],'release_id':build['release_id'],
             'site_base_commit':site_base,'stock_tree_sha256':build['final_tree_sha256'],
             'stock_allowlist_sha256':build['allowlist_sha256'],
             'independent_attachment_sha256':sha256(json.dumps(attachment,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
             'allowlist':checked_allowlist(work,source,build,rows),'intake_delivery':intake,**report}
    return primary,binding


def reopen_for_verify(work,source,build,stage,control_paths,recovery):
    work,source=Path(work).resolve(strict=True),Path(source).resolve(strict=True)
    primary=work/PAYLOAD
    binding=stage['compact_transport']
    require(binding.get('schema')==SCHEMA and
            binding.get('source_commit')==stage['source_commit']==build['source_commit'] and
            binding.get('release_id')==stage['release_id']==build['release_id'] and
            binding.get('site_base_commit')==stage['site_base_commit'] and
            binding.get('stock_tree_sha256')==build['candidate_tree_sha256']==build['final_tree_sha256'] and
            binding.get('stock_allowlist_sha256')==build['allowlist_sha256'] and primary.resolve(strict=True)==primary,
            'The staged compact publication binding belongs to a different exact build')
    rows=inventory(primary)
    summary=validate_payload(rows,{v.casefold() for v in control_paths},recovery)
    assembly=json.loads(read_file(work,ASSEMBLY))
    require(assembly['main_inventory']==rows,'The compact assembly changed after staging')
    ids={rid for records in stage['new_papers'].values() for rid in records}
    require(all(k in binding and binding[k]==v for k,v in summary.items()) and
            binding.get('allowlist')==checked_allowlist(work,source,build,rows) and
            binding.get('intake_delivery')==intake_binding(work,build,assembly,ids),
            'Compact bytes or exact allowlist changed since the normal publisher staged them')
    return primary
