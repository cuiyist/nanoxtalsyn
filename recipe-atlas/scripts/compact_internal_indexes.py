"""Pack internal indexes in a checked compact build, preserving their exact decoded bytes."""
from base64 import b64encode
import gzip
from hashlib import sha256
from html import unescape
import json
import re
from urllib.parse import unquote, urlsplit
import zlib

from pages_release_downloads import require


VERSION=b'0.56.0-index2'
LEAF_VERSION=b'0.56.0-index3'
SCHEMA='nanoxtalsyn-internal-index-transport/1'
LOADER='internal-catalog-transport.mjs'
ENTRY={'chemical-slice-references.mjs','chemical-viewer.mjs','reader-app.mjs','library-app.mjs','reader-particle.mjs',
       'crystal-viewer.mjs','reader-structures.mjs','reader-presentation-loader.mjs'}
MOLECULE_READER='coordinate-still-loader.mjs'
MODEL_INTERFACES={MOLECULE_READER,'chemical-viewer.mjs','chemical-reference-route.mjs','crystal-viewer.mjs',
                  'evans2010-products.mjs','material-guide.mjs'}
MOLECULE_MODEL=re.compile(r'assets/chemical-registry/models/[a-z0-9][a-z0-9_.-]*\.json')
PROTOCOL_BINDING=re.compile(r'data/protocol-art-bindings/([a-zA-Z0-9][a-zA-Z0-9_.-]*)\.json')
LEAF_LIMIT=300_000
PRODUCT_CONTEXT='assets/chemical-registry/product-contexts.json'
CRYSTAL_REGISTRY='assets/crystal-references/registry.json'
FINITE_PBSE='assets/crystal-references/models/pbse-illustrative-block.json'
LIMITS={
    'assets/chemical-registry/registry.json':(15_000_000,'entries',list),
    'assets/chemical-registry/bindings.json':(13_000_000,'recordBindings',dict),
    'assets/chemical-registry/solution-components.json':(6_000_000,'contexts',list),
    'assets/chemical-registry/reader-3d-reference-overrides.json':(6_000_000,'entries',dict),
    PRODUCT_CONTEXT:(4_000_000,'recordContexts',dict),
    CRYSTAL_REGISTRY:(3_000_000,'entries',list),
    FINITE_PBSE:(3_000_000,'atoms',list),
    'data/library-index.json':(7_000_000,'papers',list),
    'data/reader-morphology-interpretations.json':(3_500_000,'entries',dict)
}
OVERLAY='assets/chemical-registry/reader-3d-reference-overrides.json'
OVERLAY_SCHEMA='MatterSyn-reader-chemical-reference-overlay/1'
REF=re.compile(rb'(?P<quote>[\x22\x27])(?P<path>(?:(?:\.\.?/)+)?(?P<name>[a-zA-Z0-9][a-zA-Z0-9_.-]+\.mjs))'
               rb'(?:\?v=[a-zA-Z0-9_.-]+)?(?P=quote)')
HREF=re.compile(rb"""\bhref\s*=\s*([\"'])([^<>\"']+)\1""",re.I)
MODEL_LITERAL=re.compile(rb'assets/chemical-registry/models/[a-z0-9][a-z0-9_.-]*\.json')


def parse(raw):
    def unique(items):
        result={}
        for k,v in items:
            require(k not in result,'Duplicate key in fetched internal index')
            result[k]=v
        return result
    return json.loads(raw.decode('utf-8','strict'),object_pairs_hook=unique)


def binding(raw):
    return {'bytes':len(raw),'sha256':sha256(raw).hexdigest()}


def stock(root, files, rel):
    path=root/rel
    meta=files[rel]
    require(path.resolve(strict=True).is_relative_to(root) and not path.is_symlink(),'Out-of-tree fetched index or caller')
    body=path.read_bytes()
    require(binding(body)=={k:meta[k] for k in ('bytes','sha256')},'Fetched index or caller differs from original checked bytes')
    return body


def validate_scientific_role(name, doc):
    if name==PRODUCT_CONTEXT:
        require(doc.get('schema')=='mattersyn-source-product-contexts/1' and isinstance(doc.get('sourceNotices'),dict),
                'Wrong typed product context catalogue')
    if name==CRYSTAL_REGISTRY:
        require(doc.get('schema_version')=='mattersyn-reference-registry/1' and isinstance(doc.get('excluded_materials'),list),
                'Wrong typed crystal reference catalogue')
    if name==FINITE_PBSE:
        require(doc.get('id')=='sashchiuk-2004-pbse-ideal-reference-finite' and doc.get('formula')=='PbSe' and
                doc.get('representation')=='finite_illustrative_particle' and doc.get('evidence_type')=='illustrative' and
                all(doc.get(k) is False for k in ('periodic','training_eligible','measured_sample_structure')),
                'Only this authored finite illustration, not a measured or training structure')


def pbse_registry_binding(registry, payload):
    leaf=FINITE_PBSE.removeprefix('assets/crystal-references/')
    refs=[row for row in registry['entries'] if row.get('finiteModelPath')==leaf]
    def strings(value,path=()):
        if isinstance(value,dict):
            for k,v in value.items():yield from strings(v,path+(k,))
        elif isinstance(value,list):
            for i,v in enumerate(value):yield from strings(v,path+(i,))
        elif isinstance(value,str) and leaf in value and urlsplit(value).path.endswith(leaf):
            yield path
    all_refs=list(strings(registry))
    require(len(refs)==len(all_refs)==1 and all_refs[0][-1]=='finiteModelPath'
            and refs[0].get('finiteModelSha256')==payload['sha256'],
            'Finite model must have only the exact checked viewer reference, never a raw download')


def project(root,files,prepared,archived,*,generated_buckets=(),protected=()):
    """Only predeclared internal JSON routes; no canonical payload or ZIP is touched.

    The library index can already be compacted by the ordinary JSON writer, so
    preserve exactly those previously projected bytes. Chemistry keeps the raw
    digest shared by its consumer sidecars. A browser-internal index never
    replaces any link that was a direct JSON download.
    """
    out={}
    topology={}
    restored_indexes={}
    leaves={name:(LEAF_LIMIT,'atoms',list) if MOLECULE_MODEL.fullmatch(name) else (LEAF_LIMIT,'bindings',list)
            for name in files if MOLECULE_MODEL.fullmatch(name) or PROTOCOL_BINDING.fullmatch(name)}
    raw_links=set(); keep_opaque_namespaces=set()
    if leaves:
        # Inspect physical stock HTML too: a preceding packed section may no
        # longer expose the original download link as plain markup.
        for name in files:
            if name==LOADER or not name.endswith(('.html','.mjs','.js')):continue
            base=stock(root,files,name)
            bodies=(base,prepared[name]) if name in prepared and prepared[name]!=base else (base,)
            for body in bodies:
                if name.endswith(('.js','.mjs')):
                    raw_links.update(m.group().decode('ascii') for m in MODEL_LITERAL.finditer(body) if m.group().decode('ascii') in leaves)
                    if b'data/protocol-art-bindings/' in body:keep_opaque_namespaces.add('proof')
                    if name not in MODEL_INTERFACES and any(t in body for t in (b'model3dPath',b'component3dModels')):
                        keep_opaque_namespaces.add('model')
                    continue
                for match in HREF.finditer(body):
                    href=unescape(match[2].decode('utf-8','strict'))
                    href=unquote(urlsplit(href).path)
                    for ns in ('assets/chemical-registry/models/','data/protocol-art-bindings/'):
                        if ns in href:
                            key=href[href.index(ns):]
                            if key in leaves:raw_links.add(key)
    for name,(cap,field,kind) in {**LIMITS,**leaves}.items():
        if name not in files:
            continue
        require(name not in archived,'An archived download cannot be packed in place')
        original=stock(root,files,name)
        value=prepared.get(name,original)
        if name in leaves and (name in protected or name in raw_links or
                ('model' if MOLECULE_MODEL.fullmatch(name) else 'proof') in keep_opaque_namespaces):
            continue
        if not (650 if name in leaves else 4096)<=len(value)<cap:
            continue
        parsed=parse(value)
        shape=type(parsed) is dict and isinstance(parsed.get(field),kind) and parsed.get('schema')!=SCHEMA
        if name in leaves and not shape:
            continue
        require(shape,'Fetched internal index has the wrong shape')
        if MOLECULE_MODEL.fullmatch(name):
            if (not isinstance(parsed.get('id'),str) or not isinstance(parsed.get('bonds'),list)
                    or not isinstance(parsed.get('coordinateUnits'),str)
                    or any(type(parsed.get(k)) is not bool for k in ('has3D','allowRotation'))):
                continue
        elif bound:=PROTOCOL_BINDING.fullmatch(name):
            record='data/records/'+bound[1]+'.json'
            if (parsed.get('record_id')!=bound[1] or record not in files
                    or parsed.get('source_record_sha256')!=files[record]['sha256']):
                continue
        if name==OVERLAY:
            require(parsed.get('schema')==OVERLAY_SCHEMA and all(
                isinstance(parsed.get(key),str) and re.fullmatch('[a-f0-9]{64}',parsed[key])
                for key in ('originalRegistrySha256','originalBindingsSha256')),
                'Internal chemical overlay is not the checked registry edition')
        validate_scientific_role(name,parsed)
        require(value==original or (name=='data/library-index.json' or PROTOCOL_BINDING.fullmatch(name)) and parse(original)==parsed,
                'A preceding transformation changed checked internal data')
        packed=gzip.compress(value,compresslevel=9,mtime=0)
        check=zlib.decompressobj(31)
        restored=check.decompress(packed,len(value)+1)
        require(restored==value and check.eof and not check.unused_data and not check.unconsumed_tail,
                'Reversible fetched index transport required')
        plain=binding(value)
        result=json.dumps({'schema':SCHEMA,'path':name,'length':plain['bytes'],'sha256':plain['sha256'],
                          'gzip':b64encode(packed).decode('ascii')},separators=(',',':')).encode('ascii')
        if len(result)>=len(value):
            continue
        out[name]=result
        topology[name]={'expanded':plain,'transport':binding(result)}
        restored_indexes[name]=parsed
    if not out and not generated_buckets:
        return {},{'packed':{},'cache_entries':[]}
    entries=ENTRY|({MOLECULE_READER} if any(MOLECULE_MODEL.fullmatch(p) for p in topology) else set())
    version=LEAF_VERSION if leaves.keys() & topology.keys() else VERSION
    require(entries|{LOADER}<=files.keys(),'No packed indexes without the exact project runtime')
    if FINITE_PBSE in topology:
        require(CRYSTAL_REGISTRY in files,'The measured registry pin for this illustration is missing')
        crystal=restored_indexes.get(CRYSTAL_REGISTRY) or parse(stock(root,files,CRYSTAL_REGISTRY))
        validate_scientific_role(CRYSTAL_REGISTRY,crystal)
        pbse_registry_binding(crystal,topology[FINITE_PBSE]['expanded'])
    loader=stock(root,files,LOADER)
    require(SCHEMA.encode('ascii') in loader and all(p.encode('ascii') in loader for p in LIMITS),
            'Reader must declare and bound every packed index')
    packaged_names=set(topology)|set(generated_buckets)
    modules={k:stock(root,files,k) for k in files if '/' not in k and k.endswith('.mjs')}
    if OVERLAY in topology:
        leaf=OVERLAY.rsplit('/',1)[-1].encode('ascii')
        for name in files:
            if name==LOADER or not name.endswith(('.js','.mjs')):
                continue
            body=modules[name] if name in modules else stock(root,files,name)
            require(leaf not in prepared.get(name,body),
                    'A browser script references the raw build-only chemical overlay')
    require(all(LOADER.encode() in modules[k] for k in entries),'A checked direct consumer is not transport aware')
    graph={k:{m['name'].decode('ascii') for m in REF.finditer(v)} for k,v in modules.items()}
    affected=entries|{LOADER}
    while (higher:={k for k,v in graph.items() if v&affected}-affected):
        affected.update(higher)

    def retarget(m):
        if m['name'].decode('ascii') not in affected:
            return m[0]
        # A drawing-only release can have precisely the previous figure index.
        # Only the five changed entry modules need a separate UI cache epoch.
        entry = m['name'] in {b'reader-app.mjs', b'material-guide.mjs', b'material-hub.mjs',
                              b'illustrated-record.mjs', b'paper-app.mjs'}
        suffix = b'-ui-0.56.2-0ff5babf8536' if entry and 'recipe-process-drawing.mjs' in modules else b''
        return m['quote']+m['path']+b'?v='+version+suffix+m['quote']

    for name in files:
        if name in modules:
            body=prepared.get(name,modules[name])
        elif name.endswith('.html'):
            raw=stock(root,files,name)
            body=prepared.get(name,raw)
            for m in HREF.finditer(body):
                href=urlsplit(unescape(m[2].decode('utf-8','strict'))).path
                require(not any(href.endswith(k) for k in packaged_names),'Internal packing would change a linked raw JSON download')
        else:
            continue
        rewritten=REF.sub(retarget,body)
        if rewritten!=body:
            out[name]=rewritten
    return out,{'packed':topology,'cache_entries':sorted(affected),
                'checked_query_version':version.decode('ascii'),'raw_leaf_downloads_preserved':sorted(raw_links)}
