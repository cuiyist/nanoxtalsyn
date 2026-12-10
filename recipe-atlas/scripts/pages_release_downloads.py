"""Package large checked data exports for versioned GitHub Release attachments."""

from collections import Counter
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import shutil
from zipfile import ZIP_STORED, ZipFile, ZipInfo
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from public_reader_registry import BASE as READER, MARKER, load_public_parts, part_refs
from record_export import MANIFEST as RECORDS, read_export


RELEASES = 'https://github.com/cuiyist/nanoxtalsyn-site/releases/download/'
TASKS = ('precursor_selection','partial_protocol','size_conditioned_recipe','exact_structure_recipe',
         'success_prediction','optical_outcome')
ASSET_LIMIT = 2**31


def release_download_redirect(url):
    """Allow only HTTPS endpoints documented/used for GitHub Release binaries."""
    path = urlsplit(url)
    return (path.scheme=='https' and not path.username and not path.password and path.port in (None,443) and
            path.hostname in {'objects.githubusercontent.com','release-assets.githubusercontent.com'})


class ReleaseBinaryRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not release_download_redirect(newurl):
            raise ValueError('Unapproved GitHub Release attachment redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def require(value, why):
    if not value:
        raise ValueError(why)


def fingerprint(path):
    require(path.is_file() and not path.is_symlink(), f'Not a regular checked download file: {path.name}')
    with path.open('rb') as stream:
        digest = file_digest(stream,'sha256').hexdigest()
    return {'bytes':path.stat().st_size,'sha256':digest}


def archive_checked(root, out, names, approved):
    require(names and len(names)==len(set(names)), 'Missing or duplicate download entries')
    require(not out.exists() and not out.is_symlink(), 'A release attachment already exists')
    expected = {}
    for rel in names:
        src = root/rel
        require(src.resolve(strict=True).is_relative_to(root.resolve()) and not src.is_symlink(), 'Unsafe download entry')
        expected[rel] = fingerprint(src)
        require(approved.get(rel)==expected[rel], f'Archive member not in the exact checked build: {rel}')
    # The checked attachment is built on the workstation and independently
    # reproduced on GitHub. Avoid platform ZIP metadata and zlib-dependent bytes.
    # These attachments do not count toward the Pages payload limit.
    with ZipFile(out,'x',compression=ZIP_STORED) as bundle:
        for rel in names:
            info = ZipInfo(rel,date_time=(1980,1,1,0,0,0))
            info.create_system = 3
            info.compress_type = ZIP_STORED
            info.external_attr = 0o100644 << 16
            with (root/rel).open('rb') as src, bundle.open(info,'w',force_zip64=True) as target:
                shutil.copyfileobj(src,target,1024*1024)
    packed = fingerprint(out)
    require(0<packed['bytes']<ASSET_LIMIT, 'Attachment exceeds the GitHub Release per-file limit')
    with ZipFile(out,'r') as bundle:
        require(bundle.namelist()==names, 'Unexpected newly packaged members')
        for rel in names:
            with bundle.open(rel,'r') as stream:
                digest = file_digest(stream,'sha256').hexdigest()
            require({'bytes':bundle.getinfo(rel).file_size,'sha256':digest}==expected[rel], 'Archive did not round-trip')
    return {**packed,'members':expected}


def prepare_downloads(dist, manifest, output):
    """Collect only public, byte-bound data; do not delete or upload any file."""
    root = Path(dist).resolve(strict=True)
    output = Path(output).resolve()
    require(not output.exists() and not output.is_relative_to(root),'Use a new separate attachment directory')
    require(manifest.get('schema')=='mattersyn-reproducible-release/1' and
            manifest.get('status')=='BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL' and
            re.fullmatch(r'[a-f0-9]{64}',manifest.get('boundary_manifest_sha256','')) and
            not manifest.get('published'), 'Pack only the checked final release artifact')
    source = manifest['source_commit']
    require(re.fullmatch(r'[a-f0-9]{40}',source),'Use the exact reviewed Source commit')
    tag = 'data-'+source
    approved = {x['path']:{k:x[k] for k in ('sha256','bytes')} for x in manifest['files']}
    require(len(approved)==len(manifest['files']),'Duplicate final manifest path')
    data = root/'data'
    records = json.loads((data/RECORDS).read_bytes())
    restore = read_export(data)
    require(len(restore)==records['record_count'] and len(restore)>0,'Complete verified aggregate record export required')
    reader_raw = (data/READER).read_bytes()
    reader = json.loads(reader_raw)
    reader_names = [r['part'] for r in part_refs(reader[MARKER])] if MARKER in reader else []
    reader_loaded = load_public_parts(reader_raw,lambda name:(data/name).read_bytes())
    categories = {
        'synthesis-records.zip': [f'data/{RECORDS}',*[f"data/{p['path']}" for p in records['parts']]],
        'reader-presentation.zip': [f'data/{READER}',*[f'data/{n}' for n in reader_names]],
        'recipe-structure-pairs-and-training-exports.zip': [
            'data/reader-collection.json','data/synthesis-structure-pairs.json',
            *[f'data/exports/{t}.jsonl' for t in TASKS]],
    }
    output.mkdir(parents=True,exist_ok=False)
    assets = {}
    for name,members in categories.items():
        assets[name] = archive_checked(root,output/name,members,approved)
        assets[name]['url'] = RELEASES+tag+'/'+name
    report = {'schema':'nanoxtalsyn-pages-downloads/1','source_commit':source,'tag':tag,
              'record_count':records['record_count'],'reader_counts':dict(Counter(
                  {name:len(reader_loaded[name]) for name in ('records','materials','figures_by_source')})),
              'assets':assets,'outside_pages_bundle':True,'upload_performed':False,'publication_credit':0}
    (output/'download-index.json').write_text(json.dumps(report,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    return report


def verify_anonymous_downloads(index, opener=None):
    """Match every live attachment against its reviewed file, not just HTTP 200."""
    from catalog_view import release_download_urls
    urls = release_download_urls({'pages_downloads':index})
    opener = opener or build_opener(ReleaseBinaryRedirect()).open
    verified = {}
    for name,url in sorted(urls.items()):
        expected = index['assets'][name]
        request = Request(url,headers={'Accept':'application/octet-stream','Cache-Control':'no-cache',
                                        'User-Agent':'NanoXtalSyn-release-check'})
        digest,amount = sha256(),0
        with opener(request,timeout=90) as response:
            require(response.status==200 and (response.geturl()==url or release_download_redirect(response.geturl())),
                    'Public Release asset did not resolve to the expected binary host')
            while chunk:=response.read(1024*1024):
                amount += len(chunk)
                require(amount<=expected['bytes'], 'Public Release attachment exceeded its exact length')
                digest.update(chunk)
        require(amount==expected['bytes'] and digest.hexdigest()==expected['sha256'],
                f'Anonymous Release asset bytes differ for {name}')
        verified[name] = {'bytes':amount,'sha256':digest.hexdigest(),'url':url}
    return {'schema':'nanoxtalsyn-pages-download-verification/1','source_commit':index['source_commit'],
            'tag':index['tag'],'assets':verified,'passed':True,'anonymous':True}
