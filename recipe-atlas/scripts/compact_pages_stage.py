"""Assemble private compact Pages candidates from the checked full build.

This is a second projection, not authorization. The full build checks, each
new candidate's boundary/branding/browser reviews, and exact anonymous checks
on the final public destinations are required independently.
"""
from hashlib import sha256
from html import escape, unescape
import json
from pathlib import Path
import re
from shutil import copyfile
from urllib.parse import urlencode, urljoin, urlsplit

from compact_generated_json import compact_generated
from compact_dataset_table import ANCHOR as PAIR_TABLE_ANCHOR, project as compact_dataset_table
from compact_internal_indexes import project as compact_internal_indexes
from compact_inventory_tables import ANCHORS as INVENTORY_ANCHORS, NAME as INVENTORY_PAGE, project as compact_inventory
from compact_pages_data import compact_content
from compact_reader_record_blocks import BUCKET_ROUTE, compact_record_views, pack_bucket_transports
from compact_reader_json_transport import project as compact_runtime_json
from pages_figure_routes import CAP, HOSTS, PATH, ROUTE_INDEX, ROUTE_STRIPE_HEADER, ROUTE_AVIF_STRIPE_HEADER, ROUTE_THREE_STRIPE_HEADER, ROUTE_COPY_HEADER, route_plan
from pages_release_downloads import fingerprint, require


SITE='https://cuiyist.github.io/nanoxtalsyn-site/'
_LINK = re.compile(rb'(\b(?:href|src|data-evidence-image)\s*=\s*)(["\'])(.*?)\2',re.I)
ROUTE_RUNTIME = {'figure-delivery.mjs','legacy-delivery.mjs'}
ROUTE_PLACEHOLDER = b'pages-figures-0000000000000000'
MODULE_REFERENCE = re.compile(rb'(?P<quote>[\x22\x27])(?P<path>(?:(?:\.\.?/)+|/nanoxtalsyn-site/|'
                              rb'https://cuiyist\.github\.io/nanoxtalsyn-site/)?(?P<name>[A-Za-z0-9][A-Za-z0-9_.-]+\.mjs))'
                              rb'(?:\?v=[A-Za-z0-9_.-]+)?(?P=quote)')


def links_for_page(raw, relative, figure_links):
    """Change only image/direct asset attributes with a bound old exact path."""
    base = SITE + relative
    changed = []

    def attr(m):
        v = unescape(m[3].decode('utf-8',errors='strict'))
        joined = urljoin(base,v)
        if not joined.startswith(SITE):
            return m[0]
        parsed = urlsplit(joined)
        key = parsed.path.removeprefix(urlsplit(SITE).path)
        if key not in figure_links:
            return m[0]
        host,target,digest = figure_links[key]
        uri = (HOSTS[host] or SITE)+target+'?'+urlencode({'sha':digest})
        if parsed.fragment:
            uri += '#'+parsed.fragment
        changed.append(key)
        return m[1]+m[2]+escape(uri,quote=True).encode('utf-8')+m[2]

    return _LINK.sub(attr,raw),changed


def compact_figure_citations(full, files, excluded=()):
    """Keep only the exact checked publication-time citation routes in scope."""
    replacements={}
    for key, metadata in files.items():
        if not re.fullmatch(r'data/reader/figure-citations/[a-z0-9][a-z0-9._-]?\.json',key):
            continue
        require(key not in excluded, 'Overlapping scoped figure citations')
        original=(full/key).read_bytes()
        require(len(original)==metadata['bytes'] and sha256(original).hexdigest()==metadata['sha256']
                and json.loads(original).get('schema')=='nanoxtalsyn-reader-figure-citations/1',
                'Only exact checked runtime citation sidecars')
        packed=compact_runtime_json(key,original)
        if packed!=original:
            replacements[key]=packed
    return replacements


def compact_paper_details(full, files, excluded=()):
    """Keep paper detail route, authoring values and exact downloadable files separate."""
    result={}
    for key, metadata in files.items():
        if not re.fullmatch(r'data/papers/paper-[a-f0-9]+\.json',key):
            continue
        require(key not in excluded, 'Overlapping scoped paper details')
        source=(full/key).read_bytes()
        require(len(source)==metadata['bytes'] and sha256(source).hexdigest()==metadata['sha256'],
                'Only exact checked paper detail inputs')
        parsed=json.loads(source)
        require(isinstance(parsed,dict) and parsed.get('id')==Path(key).stem
                and isinstance(parsed.get('coverage'),dict), 'Invalid paper detail source identity')
        packed=compact_runtime_json(key,source)
        if packed!=source:
            result[key]=packed
    return result


def version_figure_consumers(full, files, prepared, version):
    """Retarget only module cache keys, with the same bytes for unrelated code."""
    def raw(rel):
        candidate=full/rel; body=candidate.read_bytes()
        require(candidate.resolve(strict=True).is_relative_to(full) and not candidate.is_symlink() and
                len(body)==files[rel]['bytes'] and sha256(body).hexdigest()==files[rel]['sha256'],
                'Use only the exact checked runtime in the compact figure projection')
        return prepared.get(rel,body)
    modules={k:raw(k) for k in files if k.endswith('.mjs') and '/' not in k and k!=ROUTE_INDEX}
    if ROUTE_RUNTIME.isdisjoint(modules):
        return {},set()  # A minimal test or dry input may have no shared browser runtime.
    require(ROUTE_RUNTIME<=modules.keys() and ROUTE_INDEX in files,'Both exact figure runtime entry points are required')
    graph={key:{m['name'].decode('ascii') for m in MODULE_REFERENCE.finditer(body)} for key,body in modules.items()}
    require(all(ROUTE_INDEX in graph[name] for name in ROUTE_RUNTIME),'A normal figure consumer lost its checked router import')
    affected={ROUTE_INDEX}
    while (higher:={k for k,v in graph.items() if v&affected}-affected):
        affected.update(higher)

    def retarget(m):
        if m['name'].decode('ascii') not in affected:return m[0]
        # A drawing-only release can have precisely the previous figure index.
        # Only the five changed entry modules need a separate UI cache epoch.
        entry = m['name'] in {b'reader-app.mjs', b'material-guide.mjs', b'material-hub.mjs',
                              b'illustrated-record.mjs', b'paper-app.mjs'}
        suffix = b'-ui-0.56.2-0b833bb2626a' if entry and 'recipe-process-drawing.mjs' in modules else b''
        return m['quote']+m['path']+b'?v='+version+suffix+m['quote']

    out={}
    for key in (*modules,*(k for k in files if k.endswith('.html'))):
        src=modules[key] if key in modules else raw(key)
        result=MODULE_REFERENCE.sub(retarget,src)
        if result!=src:
            require(ROUTE_PLACEHOLDER not in src,'Existing cache version placeholder is ambiguous')
            out[key]=result
    return out,affected


def stage_projection(full, checked, spec, derivative_roots, downloads, dataset_renderer, output,
                     *, protected_intake_originals=None):
    """Write separate unapproved byte-exact candidates and return their sizes."""
    full = Path(full).resolve(strict=True)
    out = Path(output).resolve()
    require(not out.exists() and not out.is_relative_to(full) and not full.is_relative_to(out),
            'Use a new separate candidate directory')
    require(checked.get('schema')=='mattersyn-reproducible-release/1' and
            checked.get('status')=='BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL' and not checked.get('published') and
            re.fullmatch(r'[a-f0-9]{64}',checked.get('boundary_manifest_sha256','')), 'Only stock checked full build')
    files = {r['path']:r for r in checked['files']}
    require(len(files)==len(checked['files']) and len(files)>0, 'Exact unique full tree required')
    physical = {p.relative_to(full).as_posix() for p in full.rglob('*') if p.is_file()}
    require(physical==files.keys(), 'Full tree differs from its checked inventory')
    legacy_fallbacks=spec.get('exact_legacy_originals',{})
    require(isinstance(legacy_fallbacks,dict),'Exact legacy original fallbacks must be individually hash-bound')
    exact_figure_paths=set(protected_intake_originals or ())|legacy_fallbacks.keys()
    data, archived, summary = compact_content(full,checked,downloads,dataset_renderer)
    format_only = {p:b for p,b in compact_generated(full).items() if p not in exact_figure_paths}
    require(not (format_only.keys() & (archived|data.keys())), 'Overlapping data projection')
    data.update(format_only)
    record_changes, shared_reader_files, reader_summary = compact_record_views(full,{
        k:{n:v[n] for n in ('bytes','sha256')} for k,v in files.items()})
    require(not (record_changes.keys() & (archived|data.keys())), 'Overlapping exact Reader record projection')
    data.update(record_changes)
    exact_shared_reader_files=shared_reader_files
    shared_reader_files,bucket_summary=pack_bucket_transports(exact_shared_reader_files)
    generated_buckets={n for n,p in shared_reader_files.items() if p!=exact_shared_reader_files[n]}
    summary['record_blocks']=reader_summary
    summary['reader_block_transport']=bucket_summary

    # These are internal citation sidecars, not the canonical records, original
    # paper-review downloads, or archived member bytes. Keep their exact URL
    # and restore the original byte stream before the client consumes a cite.
    cite_transports=compact_figure_citations(full,files,data.keys()|archived)
    data.update(cite_transports)
    summary['figure_citation_transport']={'packed':len(cite_transports),
        'bytes_saved':sum(files[k]['bytes']-len(v) for k,v in cite_transports.items())}
    paper_transports=compact_paper_details(full,files,data.keys()|archived)
    data.update(paper_transports)
    summary['paper_detail_transport']={'packed':len(paper_transports),
        'bytes_saved':sum(files[k]['bytes']-len(v) for k,v in paper_transports.items())}

    manifest_key,snapshot_key = 'data/dataset-manifest.json','data/release-snapshot.json'
    if manifest_key in format_only:
        snap = json.loads((full/snapshot_key).read_bytes())
        require(snap['manifest_sha256']==files[manifest_key]['sha256'] and snap['source_commit']==checked['source_commit'],
                'Original snapshot not bound to the generated catalogue')
        snap['manifest_sha256'] = sha256(data[manifest_key]).hexdigest()
        data[snapshot_key] = (json.dumps(snap,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')

    # Use the same raw science after exact client-side restoration. The new
    # runtime version is applied to all dependent compact entrypoints here.
    packed_indexes, index_metadata = compact_internal_indexes(full,files,data,archived,generated_buckets=generated_buckets,
        protected=exact_figure_paths)
    data.update(packed_indexes)
    summary['fetched_internal_index_transport']=index_metadata
    if PAIR_TABLE_ANCHOR in data['dataset.html']:
        # Only the generated table is derived on load. Canonical record
        # HTML / JSON and the archive stay on their original transport.
        data['dataset.html'], summary['dataset_pair_table_transport'] = compact_dataset_table(data['dataset.html'],files)
    if INVENTORY_PAGE in files:
        raw_inventory = data.get(INVENTORY_PAGE)
        if raw_inventory is None:
            raw_inventory = (full/INVENTORY_PAGE).read_bytes()
        if any(anchor in raw_inventory for anchor in INVENTORY_ANCHORS):
            data[INVENTORY_PAGE], summary['inventory_table_transport'] = compact_inventory(raw_inventory,files)
    figure_cache, figure_consumers=version_figure_consumers(full,files,data,ROUTE_PLACEHOLDER)
    data.update(figure_cache)
    net = sum(x['bytes'] for x in files.values())-sum(files[k]['bytes'] for k in archived)
    net += sum(len(raw)-files[k]['bytes'] for k,raw in data.items())
    net += sum(map(len,shared_reader_files.values()))
    mirror_control = {'index.html':b'<!doctype html><meta charset="utf-8"><title>NanoXtalSyn figure assets</title>\n',
                      '.nojekyll':b''}
    control_size=sum(map(len,mirror_control.values()))
    copies=spec.get('mirror_originals',{})
    extra=any(row['host']=='mirror3' for row in spec['assets']) or 'mirror3'in copies.values()
    plan = route_plan(checked,spec['assets'],derivative_roots,routed_families=spec['families'],
                      keep_originals=spec.get('keep_originals',()),main_bytes=net,
                      protected_intake_originals=protected_intake_originals,exact_legacy_originals=legacy_fallbacks,
                      mirror_overhead=control_size,compact_index=bool(figure_consumers),
                      mirror3_overhead=control_size if extra else None,mirror_originals=copies)
    if figure_consumers:
        version=b'pages-figures-'+sha256(plan['index']).hexdigest()[:16].encode('ascii')
        require(len(version)==len(ROUTE_PLACEHOLDER),'Exact precomputed cache-key byte budget')
        for key in figure_cache:
            data[key]=data[key].replace(b'?v='+ROUTE_PLACEHOLDER,b'?v='+version)
        summary['figure_route_wire']={'stripe':plan['index'].startswith((ROUTE_STRIPE_HEADER,ROUTE_AVIF_STRIPE_HEADER,ROUTE_THREE_STRIPE_HEADER,ROUTE_COPY_HEADER)),
            'cache_version':version.decode('ascii'),'versioned_modules':sorted(figure_consumers),'rewritten_paths':len(figure_cache)}
    data[ROUTE_INDEX] = plan['index']
    removed = archived|set(plan['removed_originals'])
    recovery = set(spec.get('required_reverification_paths',()))
    # The failed deployment was compact. Shared Reader blocks exist only in
    # that projection, never in the original full release. Require the exact
    # bucket to be regenerated by this build, not just a matching filename.
    regenerated = recovery - files.keys()
    require(all(BUCKET_ROUTE.fullmatch(k) and k in exact_shared_reader_files and
                k in shared_reader_files for k in regenerated),
            'Unknown mandatory recovery path in original release or compact Reader output')
    require(not (recovery & removed), 'Complete normal anonymous reverification before moving a required recovery path')
    routes = {k:tuple(v) for k,v in plan['routes'].items()}
    main, mirror = out/'main', out/'mirror'
    main.mkdir(parents=True)
    mirror.mkdir()
    mirror3=out/'mirror3'
    if extra:mirror3.mkdir()

    def store(root, rel, body):
        target = root/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as write:
            write.write(body)
        return fingerprint(target)

    main_sizes, mirror_sizes, rewired = {}, {}, set()
    mirror3_sizes={}
    for key in sorted(files.keys()-removed):
        p = full/key
        original = {'bytes':files[key]['bytes'],'sha256':files[key]['sha256']}
        require(fingerprint(p)==original and p.resolve(strict=True).is_relative_to(full), 'Full candidate changed before projection')
        body = data.get(key)
        if key.endswith('.html'):
            body, seen = links_for_page(p.read_bytes() if body is None else body,key,routes)
            rewired.update(seen)
        if body is None:
            dest = main/key
            dest.parent.mkdir(parents=True,exist_ok=True)
            copyfile(p,dest)
            actual = fingerprint(dest)
            require(actual==original, 'Unexpected output change copying a kept asset')
        else:
            actual = store(main,key,body)
        main_sizes[key] = actual
    for key,body in shared_reader_files.items():
        main_sizes[key] = store(main,key,body)
    origins=[('main',main,main_sizes),('mirror',mirror,mirror_sizes)]
    if extra:origins.append(('mirror3',mirror3,mirror3_sizes))
    # The path grammar for the checked originals deliberately excludes AVIF.
    # route_plan separately validates delivery codecs, names, scopes and hashes.
    sources={}
    for row in spec['assets']:
        name=row['current_site_path']
        family=PATH.fullmatch(name)[1]
        host,dest,_=routes[name]
        sources[host,dest]=Path(derivative_roots[family])/row['derivative_path']
    for name,(host,dest,_) in plan['exact_mirror_routes'].items():
        source=full/name
        require(source.resolve(strict=True)==source and source.is_relative_to(full),'Unbound original')
        sources[host,dest]=source
    for origin,root,out_sizes in origins:
        for key,meta in plan['origins'][origin].items():
            source = sources[origin,key]
            actual = store(root,key,source.read_bytes())
            require(actual==meta, 'Optimized figure changed after checking')
            out_sizes[key] = actual
    for key,body in mirror_control.items():
        mirror_sizes[key] = store(mirror,key,body)
        if extra:mirror3_sizes[key] = store(mirror3,key,body)

    require(recovery <= main_sizes.keys(), 'Missing mandatory recovery path in primary projection')
    for key in regenerated:
        expected = shared_reader_files[key]
        require(main_sizes[key] == fingerprint(main/key) ==
                {'bytes':len(expected),'sha256':sha256(expected).hexdigest()} and
                key not in mirror_sizes and key not in mirror3_sizes,
                'Regenerated Reader recovery path must match the checked primary bytes')
    main_bytes = sum(x['bytes'] for x in main_sizes.values())
    mirror_bytes = sum(x['bytes'] for x in mirror_sizes.values())
    require(0<main_bytes<=CAP and 0<mirror_bytes<=CAP, 'Materialized publish candidates exceed the Pages byte cap')
    mirror3_bytes=sum(x['bytes'] for x in mirror3_sizes.values())
    if extra:
        require(0<mirror3_bytes<=CAP and mirror3_bytes==plan['mirror3_planned_bytes'],
                'Materialized third figure host does not match the exact capped plan')
    require(all(main_sizes[k]['sha256']==files[k]['sha256'] for k in files if k.startswith('data/records/')) and
            all(k in main_sizes for k in files if k.endswith('.html')), 'A record byte or page address went missing')
    def delivered(k):
        row=plan['exact_mirror_routes'].get(k)
        if row is None:
            require(k not in mirror_sizes and k not in mirror3_sizes,'Original placed twice')
            return main_sizes.get(k)
        host,target,digest=row
        own,other=(mirror_sizes,mirror3_sizes) if host=='mirror' else (mirror3_sizes,mirror_sizes)
        require(k not in main_sizes and target not in other and target in own and own[target]['sha256']==digest,
                'An exact mirrored figure is missing, duplicated or changed')
        return own[target]
    require(all(delivered(k)=={a:files[k][a] for a in ('bytes','sha256')} for k in copies),'Mirror copy mismatch')
    require(all(delivered(k)==(protected_intake_originals or {})[k]
                for k in plan['protected_intake_originals']),
            'Protected intake asset must retain its registered original bytes')
    require(all(delivered(k)=={n:v[n] for n in ('bytes','sha256')}
                for k,v in legacy_fallbacks.items()),
            'An exact legacy fallback must remain byte-exact at its legacy primary address')
    result = {'source_commit':checked['source_commit'],'archive_source':downloads['source_commit'],
              'download_assets':{name:{k:row[k] for k in ('bytes','sha256','url')}
                                 for name,row in downloads['assets'].items()},
              'main_candidate_bytes':main_bytes,'mirror_candidate_bytes':mirror_bytes,
              'main_candidate_files':len(main_sizes),'mirror_candidate_files':len(mirror_sizes),
              'verified_public_or_released':False,'publication_credit':0,
              'must_pass_independent_boundaries_browser_and_anonymous_checks':True,
              'protected_intake_originals':plan['protected_intake_originals'],
              'exact_legacy_originals':plan['exact_legacy_originals'],
              'links_relocated_in_html':sorted(rewired),'archived_files':sorted(archived),
              'data':summary,'main_inventory':main_sizes,'mirror_inventory':mirror_sizes}
    if copies:result['exact_mirror_routes']=plan['exact_mirror_routes']
    if extra:
        result.update(mirror3_candidate_bytes=mirror3_bytes, mirror3_candidate_files=len(mirror3_sizes),
                      mirror3_inventory=mirror3_sizes)
    with (out/'compact-stage.private.json').open('x',encoding='utf-8',newline='\n') as f:
        json.dump(result,f,sort_keys=True,indent=2)
    return result
