"""Keep the normal new-paper verification payload byte-identical after Y2."""
from pathlib import PurePosixPath
import json
import re

from pages_figure_routes import PATH
from pages_release_downloads import require


SCHEMA='nanoxtalsyn-compact-intake-delivery-scope/1'
MAX_BYTES=125_000_000
MAX_ASSET_BYTES=8_000_000
MAX_PREVIEW_RECEIPT_BYTES=450_000
RECORD=re.compile(r'data/records/[A-Za-z0-9][A-Za-z0-9_-]*\.json')
DIGEST=re.compile(r'[a-f0-9]{64}')


def bind_checked_intake(scope, stock, families):
    """Return original figure pins required by the existing intake verifier.

    The caller must supply the *complete* normal intake preflight path
    projection, not a new selection. This does not grant intake admission or
    replace the final byte check, desktop/phone observations, or signed Source.
    """
    require(scope.get('schema')==SCHEMA and scope.get('source_commit')==stock.get('source_commit')
            and re.fullmatch('[a-f0-9]{40}',scope.get('source_commit','')),
            'Intake delivery scope does not bind the exact stock Source')
    rows=scope.get('files')
    require(isinstance(rows,list) and rows,'Missing complete intake delivery scope')
    checked={v['path']:v for v in stock['files']}
    require(len(checked)==len(stock['files']),'Checked stock has duplicate paths')
    seen=set()
    lower=set()
    records=0
    protected={}
    expected_rows=[]
    for row in rows:
        require(isinstance(row,dict) and set(row)=={'path','kind','bytes','sha256'},
                'Intake delivery scope may only contain public path pins')
        path=row['path']
        kind=row['kind']
        n=row['bytes']
        rel=PurePosixPath(path)
        require(path not in seen and path.casefold() not in lower and rel.as_posix()==path
                and '\\' not in path and '..' not in rel.parts and not rel.is_absolute()
                and type(n) is int and n>0 and DIGEST.fullmatch(row['sha256']) and path in checked
                and all(checked[path][k]==row[k] for k in ('bytes','sha256')),
                'Intake verifier must see the same exact unique checked primary bytes')
        seen.add(path)
        lower.add(path.casefold())
        if kind=='canonical_record':
            require(RECORD.fullmatch(path),'Intake Canonical JSON cannot be redirected')
            records+=1
        else:
            require(kind=='registered_asset' and path.startswith('assets/') and n<=MAX_ASSET_BYTES,
                    'Use only existing intake asset size and path scope')
            if (route:=PATH.fullmatch(path)) and route[1] in families:
                protected[path]={'bytes':n,'sha256':row['sha256']}
        expected_rows.append({**row,'http_status':200,'expected_sha256':row['sha256'],'pass':True})
    count=sum(x['bytes'] for x in rows)
    receipt=len(json.dumps({'files':expected_rows},ensure_ascii=False,indent=2).encode('utf-8'))
    require(records and records==scope.get('canonical_records') and
            len(rows)-records==scope.get('registered_assets') and count==scope.get('payload_bytes') and
            0<count<MAX_BYTES and 0<receipt<MAX_PREVIEW_RECEIPT_BYTES,
            'Intake paper or byte/receipt limit differs from the complete normal preflight')
    return protected
