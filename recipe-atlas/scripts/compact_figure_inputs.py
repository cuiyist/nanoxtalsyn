"""Assemble only verified public figure derivatives for a compact CI build."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from zipfile import ZIP_STORED, ZipFile

from pages_figure_routes import CAP, HOSTS, PATH, COPY_PREFIX, mirror_path, route_codec, valid_raster_signature
from pages_release_downloads import require


SCHEMA='nanoxtalsyn-compact-primary-figure-transport/1'
PART_LIMIT=65_000_000
COMMIT=re.compile('[a-f0-9]{40}')
DIGEST=re.compile('[a-f0-9]{64}')
ARCHIVE=re.compile(r'compact-primary-figures-[0-9]{2}\.zip')


def checked_pin(pin, size_limit):
    require(isinstance(pin,dict) and set(pin)=={'bytes','sha256'} and type(pin['bytes']) is int and
            0<pin['bytes']<=size_limit and DIGEST.fullmatch(pin['sha256']), 'Invalid exact asset pin')
    return pin


def identified_figure_plan(plan):
    require(plan.get('schema')=='nanoxtalsyn-private-figure-route-plan/1' and COMMIT.fullmatch(plan['source_commit']),
            'Only the exact checked Source figure plan can supply transport input')
    scope=set(); destinations=set(); staged=set(); hosts={k:{} for k in HOSTS}
    for row in plan['assets']:
        src=row['current_site_path']; dest=row['derivative_path']; host=row['host']; origin=PATH.fullmatch(src)
        # Keep ordinary derivative keys for the build. Only approved raster families
        # may use an authenticated paper-review alias on the second host.
        require(origin and origin[1] in ('paper-reviews','figures','source-figures')
                and src.startswith('assets/') and src.casefold() not in scope
                and not src.casefold().startswith(COPY_PREFIX) and host in hosts
                and route_codec(src,dest), 'Unexpected figure host/path or duplicate source')
        delivery = dest if host=='main' else mirror_path(dest)
        alias = (host=='mirror' and origin[1] in ('figures','source-figures')
                 and dest.endswith(('.webp','.avif')) and delivery==COPY_PREFIX+dest[7:])
        # Even on separate hosts two names may collide when assembled into the
        # same derivative tree. Do not deduplicate on byte identity.
        require((host=='main' or origin[1]=='paper-reviews' or alias)
                and dest.casefold() not in staged and (host,delivery.casefold()) not in destinations,
                'No duplicate, unexpected derivative or nonapproved host/path')
        destinations.add((host,delivery.casefold()))
        staged.add(dest.casefold())
        scope.add(src.casefold())
        hosts[host][dest]=(origin[1],checked_pin({'bytes':row['derivative_bytes'],'sha256':row['derivative_sha256']},CAP))
    require(hosts['mirror'] and hosts['mirror3'], 'Both checked auxiliary origins are required')
    if not hosts['main']:
        # Only the AO5 layout may omit primary figure archives. Bind all assets,
        # original pins, placement and exact fallbacks, independently of the
        # varying commit ID checked by the surrounding workflow.
        data={k:v for k,v in plan.items() if k!='source_commit'}
        content=json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=False).encode()
        require(sha256(content).hexdigest()=='3b848b7aaaaad71c10615028edef12b09ea7eba2ea1db88db8379ed8a1745cb9',
                'Unverified all-mirror layout')
    return hosts


def read_regular(root, name, expected):
    root=Path(root).resolve(strict=True); path=root/PurePosixPath(name)
    require(path.is_file() and not path.is_symlink() and path.resolve(strict=True)==path and path.is_relative_to(root) and
            path.stat().st_size==expected['bytes'],'Exact contained regular input is missing, aliased or the wrong size')
    data=path.read_bytes()
    require(len(data)==expected['bytes'] and sha256(data).hexdigest()==expected['sha256'],'Input does not match its SHA-256 proof')
    return data


def assemble(plan,bundle,local_artifacts,mirror2,mirror3,destination):
    hosts=identified_figure_plan(plan)
    require(bundle.get('schema')==SCHEMA and bundle.get('no_unreleased_figures') is True and
            bundle.get('includes_no_papers_quotes_model_receipts_or_records') is True and
            bundle.get('publication_credit')==0 and COMMIT.fullmatch(bundle['already_public_predecessor']),
            'Transport can contain only independently bound already-public figure derivatives')
    archived={}
    wanted={f'{family}/{target}':meta for target,(family,meta) in hosts['main'].items()}
    for name,part in bundle['artifacts'].items():
        require(ARCHIVE.fullmatch(name) and set(part)=={'archive','files'} and part['files'], 'Noncanonical local figure part')
        checked_pin(part['archive'],PART_LIMIT)
        for file,entry in part['files'].items():
            require(file not in archived and file in wanted and checked_pin(entry,PART_LIMIT)==wanted[file],
                    'Unexpected or mismatched primary figure in the transport pack')
            archived[file]=name
    require(archived.keys()==wanted.keys() and len(archived)==bundle['figures'], 'Incomplete exact primary coverage')
    dest=Path(destination).resolve(); inputs=[Path(r).resolve(strict=True) for r in (local_artifacts,mirror2,mirror3)]
    require(not dest.exists() and all(not dest.is_relative_to(r) and not r.is_relative_to(dest) for r in inputs),
            'Use a fresh isolated output tree')
    dest.mkdir()
    written={}

    def store(name,body,meta):
        require(len(body)==meta['bytes'] and sha256(body).hexdigest()==meta['sha256'],'Exact staged figure differs')
        suffix=PurePosixPath(name).suffix
        require(suffix=='.svg' or valid_raster_signature(body[:16],suffix,len(body)),'Unexpected figure encoding')
        if name in written:
            require(written[name]==meta,'Two deliveries cannot disagree about the same checked derivative')
            return
        path=dest/name;path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('xb') as output:output.write(body)
        written[name]=meta

    for name,part in bundle['artifacts'].items():
        data=read_regular(inputs[0],name,part['archive'])
        from io import BytesIO
        with ZipFile(BytesIO(data)) as archive:
            infos=archive.infolist()
            require(len(infos)==len(part['files']) and {m.filename for m in infos}==part['files'].keys(),
                    'Exact declared member names only')
            for m in infos:
                p=part['files'][m.filename]
                require(m.compress_type==ZIP_STORED and m.file_size==m.compress_size==p['bytes'] and
                        (m.external_attr>>16)&0o170000==0o100000 and not m.flag_bits&1,
                        'No compressed, linked or encrypted member in the approved media transport')
                store(m.filename,archive.read(m),p)
    for label,root in zip(('mirror','mirror3'),inputs[1:],strict=True):
        for target,(family,meta) in hosts[label].items():
            store(f'{family}/{target}', read_regular(root,mirror_path(target),meta),meta)
    return {'source_commit':plan['source_commit'],'derivative_routes':sum(len(x) for x in hosts.values()),
            'unique_staged_assets':len(written),'published':False}


def main():
    p=ArgumentParser(description=__doc__)
    for name in ('plan','index','archives','mirror2','mirror3','output'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();print(json.dumps(assemble(json.loads(a.plan.read_bytes()),json.loads(a.index.read_bytes()),
          a.archives,a.mirror2,a.mirror3,a.output)))


if __name__=='__main__':main()
