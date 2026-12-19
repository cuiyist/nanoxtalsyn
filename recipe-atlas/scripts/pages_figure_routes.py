"""Plan exact Pages figure payloads without changing scientific references."""
from base64 import b64encode
import json
from pathlib import Path, PurePosixPath
import re

from pages_release_downloads import fingerprint, require


CAP = 900_000_000
MIRROR = 'https://cuiyist.github.io/nanoxtalsyn2/'
MIRROR3 = 'https://cuiyist.github.io/nanoxtalsyn3/'
HOSTS = {'main': '', 'mirror': MIRROR, 'mirror3': MIRROR3}
ROUTE_INDEX = 'figure-delivery-index.mjs'
PATH = re.compile(r'assets/(paper-reviews|figures|source-figures)/'
                  r'(?:[a-z0-9_-][a-z0-9._-]*/)*[a-z0-9_-][a-z0-9._-]*\.(?:png|jpe?g|webp|svg)',re.I|re.ASCII)
ROUTE_GROUP_HEADER = b'// Generated exact display routes (prefix groups).\nconst groups='
ROUTE_GROUP_BODY = b''';
const routes=Object.create(null);
for(const [prefix,entries] of groups){
 for(const [leaf,mirror,digest] of entries){
  const original=prefix+leaf;
  const suffixAt=original.lastIndexOf('.');
  const target=original.slice(suffixAt).toLowerCase()==='.svg'?original:original.slice(0,suffixAt)+'.webp';
  routes[original]=[mirror===1?'mirror':'main',target,digest];
 }
}
export default Object.freeze(routes);
'''
ROUTE_STRIPE_HEADER = b'// Fixed scoped figure router: same routes, compact digest stripe.\nconst groups='
ROUTE_STRIPE_SEPARATOR = b';\nconst stripe='
ROUTE_STRIPE_BODY = b''';
const routes=Object.create(null), digests=atob(stripe);
const hex=Array.from({length:256},(_,i)=>i.toString(16).padStart(2,'0'));
let i=0;
for(const [prefix,entries] of groups){
 for(const [leaf,mirror] of entries){
  const original=prefix+leaf, dot=original.lastIndexOf('.');
  const target=original.slice(dot).toLowerCase()==='.svg'?original:original.slice(0,dot)+'.webp';
  let digest='';
  for(let j=0;j<32;j++) digest+=hex[digests.charCodeAt(i++)];
  routes[original]=[mirror===1?'mirror':'main',target,digest];
 }
}
if(i!==digests.length||i!==32*Object.keys(routes).length) throw Error('Invalid exact figure route stripe');
export default Object.freeze(routes);
'''
ROUTE_AVIF_GROUP_HEADER = b'// Generated exact display routes (mixed codecs).\nconst groups='
ROUTE_AVIF_STRIPE_HEADER = b'// Fixed scoped figure router: mixed codecs, compact digest stripe.\nconst groups='


def mixed_body(body):
    return body.replace(b"original:original.slice(0,suffixAt)+'.webp'",
                        b"original:original.slice(0,suffixAt)+((mirror&2)?'.avif':'.webp')").replace(
        b"original:original.slice(0,dot)+'.webp'",
        b"original:original.slice(0,dot)+((mirror&2)?'.avif':'.webp')").replace(
        b"mirror===1?'mirror':'main'", b"(mirror&1)?'mirror':'main'")


ROUTE_AVIF_GROUP_BODY = mixed_body(ROUTE_GROUP_BODY)
ROUTE_AVIF_STRIPE_BODY = mixed_body(ROUTE_STRIPE_BODY)
ROUTE_THREE_GROUP_HEADER = b'// Generated exact display routes (three hosts).\nconst groups='
ROUTE_THREE_STRIPE_HEADER = b'// Fixed scoped figure router: three hosts, compact digest stripe.\nconst groups='
ROUTE_THREE_GROUP_BODY = ROUTE_AVIF_GROUP_BODY.replace(b"(mirror&1)?'mirror':'main'",
                                                      b"(mirror&4)?'mirror3':(mirror&1)?'mirror':'main'")
ROUTE_THREE_STRIPE_BODY = ROUTE_AVIF_STRIPE_BODY.replace(b"(mirror&1)?'mirror':'main'",
                                                        b"(mirror&4)?'mirror3':(mirror&1)?'mirror':'main'")


ROUTE_COPY_HEADER = b'// Fixed scoped figure router: exact copies, compact digest stripe.\nconst groups='
ROUTE_COPY_BODY = ROUTE_THREE_STRIPE_BODY.replace(b"const target=original.slice(dot)",b"const file=(mirror&8)||original.slice(dot)").replace(
    b"let digest='';", b"const target=(mirror&16)?'assets/paper-reviews/source-mirror/'+file.slice(7):file;\n  let digest='';")
COPY_PREFIX = 'assets/paper-reviews/source-mirror/'
EXTRA = re.compile(r'assets/(chen2018ami|murray1993-figures|nak2017-figures|selected-evidence|paper-figures)/'
                   r'(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.png', re.ASCII)


def mirror_path(key):
    return key if key.startswith('assets/paper-reviews/') else COPY_PREFIX+key.removeprefix('assets/')


def display_route_target(path, codec='.webp'):
    suffix = PurePosixPath(path).suffix
    require(codec in {'.webp','.avif'},'Unknown checked raster codec')
    return path if suffix.lower()=='.svg' else str(PurePosixPath(path).with_suffix(codec))


def route_codec(original,target):
    for codec in ('.webp','.avif'):
        if target==display_route_target(original,codec):return codec
    return None


def valid_raster_signature(prefix,codec,size):
    if codec=='.webp':return prefix[:4]==b'RIFF' and prefix[8:12]==b'WEBP'
    return (codec=='.avif' and len(prefix)>=16 and prefix[4:12]==b'ftypavif'
            and 16<=int.from_bytes(prefix[:4],'big')<=size)


def route_index(routes, *, stripe=False):
    """Store each directory once, and derive only the already verified target."""
    groups = {}
    mixed = False
    three = False
    copies = False
    for path,(host,target,digest) in sorted(routes.items()):
        wrapped = host!='main' and not path.startswith('assets/paper-reviews/')
        dest = target
        if wrapped:
            require(target.startswith(COPY_PREFIX),'Unscoped paper figure target')
            dest='assets/'+target[len(COPY_PREFIX):]
            require(mirror_path(dest)==target,'Invalid mirror alias')
        exact = dest==path and path.endswith('.png')
        codec = '.png' if exact else route_codec(path,dest)
        require((PATH.fullmatch(path) or (exact and EXTRA.fullmatch(path))) and host in HOSTS
                and (not exact or host!='main') and not path.startswith(COPY_PREFIX)
                and re.fullmatch(r'[0-9a-f]{64}',digest) and codec is not None,
                'Cannot compact an invalid or nonstandard checked figure route')
        copies |= exact or wrapped
        mixed |= codec=='.avif'
        three |= host=='mirror3'
        directory,_,leaf = path.rpartition('/')
        flags=int(host=='mirror')+2*int(codec=='.avif')+4*int(host=='mirror3')+8*int(exact)+16*int(wrapped)
        groups.setdefault(directory+'/',[]).append([leaf,flags,digest])
    require(not copies or stripe,'Exact mirror routing needs the authenticated digest stripe')
    data = json.dumps(sorted(groups.items()),separators=(',',':'),ensure_ascii=True).encode('ascii')
    original=(ROUTE_THREE_GROUP_HEADER+data+ROUTE_THREE_GROUP_BODY if three else
              ROUTE_AVIF_GROUP_HEADER+data+ROUTE_AVIF_GROUP_BODY if mixed else ROUTE_GROUP_HEADER+data+ROUTE_GROUP_BODY)
    if not stripe or not routes:
        return original
    require(len(routes)<=50_000,'Exact digest stripe exceeds its independent decode bounds')
    seen=[]; keys=[]
    for prefix,entries in sorted(groups.items()):
        keys.append([prefix, [[name,flag] for name,flag,_ in entries]])
        seen.extend(bytes.fromhex(digest) for _,_,digest in entries)
    data=json.dumps(keys,separators=(',',':'),ensure_ascii=True).encode('ascii')
    joined=b'"'+b64encode(b''.join(seen))+b'"'
    return ((ROUTE_COPY_HEADER if copies else ROUTE_THREE_STRIPE_HEADER if three else ROUTE_AVIF_STRIPE_HEADER if mixed else ROUTE_STRIPE_HEADER)
            +data+ROUTE_STRIPE_SEPARATOR+joined
            +(ROUTE_COPY_BODY if copies else ROUTE_THREE_STRIPE_BODY if three else ROUTE_AVIF_STRIPE_BODY if mixed else ROUTE_STRIPE_BODY))


def route_plan(checked, rows, derivative_stage, *, routed_families, main_bytes,
               mirror_overhead, keep_originals=(), protected_intake_originals=None,
               exact_legacy_originals=None, master_limit=CAP, mirror_limit=CAP, compact_index=False,
               mirror3_overhead=None,mirror_originals=None):
    """Check exact figure coverage, rename collision and byte scope before staging.

    The derivative stage is private. Its passing plan is not a reuse, visual,
    release or anonymous-host receipt. `main_bytes` is the main tree AFTER
    any non-figure compaction but BEFORE the moves and index replacement.
    """
    approved = {x['path']:x for x in checked['files']}
    require(len(approved)==len(checked['files']) and ROUTE_INDEX in approved, 'Unbound checked inventory or router')
    require(type(main_bytes) is int and type(mirror_overhead) is int and main_bytes>0 and mirror_overhead>=0 and
            0<master_limit<=CAP and 0<mirror_limit<=CAP, 'Invalid exact Pages byte accounting limits')
    require(set(routed_families) and set(routed_families)<={'paper-reviews','figures','source-figures'}, 'Unknown figure family')
    roots = (derivative_stage if isinstance(derivative_stage,dict)
             else {family:derivative_stage for family in routed_families})
    require(roots.keys()==set(routed_families),'One derivative root per figure family required')
    roots = {k:Path(v).resolve(strict=True) for k,v in roots.items()}
    required = {k for k in approved if (m:=PATH.fullmatch(k)) and m[1] in routed_families}
    keep = set(keep_originals)
    require(keep<=required and not any(k.startswith('assets/paper-reviews/') for k in keep),
            'Only an approved non-mirror figure can retain its original bytes and address')
    # A newly admitted figure also has a mandatory installed-byte check at its
    # original primary URL. Never compare it to a derivative or a mirror file.
    protected = {} if protected_intake_originals is None else protected_intake_originals
    require(isinstance(protected,dict) and protected.keys()<=required and not (protected.keys()&keep)
            and all(v=={
                'bytes':approved[k]['bytes'],'sha256':approved[k]['sha256']} for k,v in protected.items()),
            'The protected intake figures must be actual checked primary originals')
    # U2 can retain an already-public exact original if no smaller checked
    # derivative is available. Do not convert it to a routed/mirror PNG or
    # treat it as an intake exception. Its original primary URL and all bytes
    # remain part of the ordinary size, rights and anonymous checks.
    legacy = {} if exact_legacy_originals is None else exact_legacy_originals
    require(isinstance(legacy,dict) and legacy.keys()<=required and not (legacy.keys()&(keep|protected.keys()))
            and all(isinstance(v,dict) and set(v)=={'bytes','sha256','visual_receipt_sha256'}
                    and v['bytes']==approved[k]['bytes'] and v['sha256']==approved[k]['sha256']
                    and isinstance(v['visual_receipt_sha256'],str)
                    and re.fullmatch(r'[a-f0-9]{64}',v['visual_receipt_sha256'])
                    and v['visual_receipt_sha256']!='0'*64 for k,v in legacy.items()),
            'Exact legacy fallbacks must keep the checked original and its visual comparison receipt')
    keep.update(protected)
    keep.update(legacy)
    routes, hosted = {}, {'main':{},'mirror':{}}
    if mirror3_overhead is not None:
        require(type(mirror3_overhead) is int and 0<=mirror3_overhead<CAP,'Invalid third-host control size')
        hosted['mirror3']={}
    moved = dict.fromkeys(hosted,0)
    main_delta = -approved[ROUTE_INDEX]['bytes']
    target_paths = set()
    for row in rows:
        key = row['current_site_path']
        p = PATH.fullmatch(key)
        require(p and key in required and key not in keep and key not in routes, 'Unapproved or duplicate figure route')
        target = row['derivative_path']
        ext = PurePosixPath(key).suffix
        host = row['host']
        delivery = mirror_path(target) if host!='main' else target
        codec = route_codec(key,target)
        require(codec is not None and host in hosted and (p[1]=='paper-reviews' or host=='main' or ext.lower()!='.svg')
                and (host,delivery.casefold()) not in target_paths,
                'Unexpected figure target or delivery path collision')
        target_paths.add((host,delivery.casefold()))
        original = approved[key]
        require(original['sha256']==row['private_original_sha256'] and original['bytes']==row['old_bytes'],
                'Derivative does not bind the checked original path and bytes')
        src = roots[p[1]]
        path = src/target
        require(path.resolve(strict=True).is_relative_to(src), 'Derivative stage escape')
        meta = fingerprint(path)
        require(meta=={'bytes':row['derivative_bytes'],'sha256':row['derivative_sha256']}, 'Derivative bytes changed')
        if ext.lower()=='.svg':
            require(meta=={'sha256':original['sha256'],'bytes':original['bytes']}, 'Keep registered SVG exact')
        else:
            with path.open('rb') as stream:
                signature = stream.read(16)
            require(valid_raster_signature(signature,codec,meta['bytes']), 'Derivative does not match WebP or AVIF signature')
        hosted[host][delivery] = meta
        routes[key] = [host,delivery,meta['sha256']]
        moved[host] += meta['bytes']
        main_delta -= original['bytes']
        if host=='main':
            main_delta += meta['bytes']

    copies={} if mirror_originals is None else mirror_originals
    require(type(copies) is dict,'Unbound exact routes')
    exact_routes={}
    for key,host in sorted(copies.items()):
        require(key in approved and key.endswith('.png') and host in ('mirror','mirror3') and host in hosted
                and (key in keep or EXTRA.fullmatch(key)) and key not in routes,'Invalid exact mirror source')
        target=mirror_path(key)
        require((host,target.casefold()) not in target_paths,'Exact mirror target collision')
        target_paths.add((host,target.casefold()))
        original=approved[key]
        dst={n:original[n] for n in ('bytes','sha256')}
        hosted[host][target]=dst
        routes[key]=exact_routes[key]=[host,target,dst['sha256']]
        main_delta-=dst['bytes']
        moved[host]+=dst['bytes']
        required.add(key)
        keep.discard(key)
    require(routes.keys()|keep==required, 'The selected figure families must cover every original exactly once')
    retained = {k.casefold() for k in approved.keys()-routes.keys()}
    require(not any(k.casefold() in retained for k in hosted['main']), 'Derivative would overwrite a retained Pages asset')
    index = route_index(routes,stripe=compact_index)
    main_size = main_bytes+main_delta+len(index)
    mirror_size = mirror_overhead+moved['mirror']
    require(0<main_size<=master_limit and 0<mirror_size<=mirror_limit,
            f'Figure layout exceeds capacity: main {main_size:,} bytes; mirror {mirror_size:,} bytes')
    third={}
    if mirror3_overhead is not None:
        size=mirror3_overhead+moved['mirror3']
        require(hosted['mirror3'] and 0<size<=CAP, f'Third figure host exceeds capacity: {size:,} bytes')
        third={'mirror3_planned_bytes':size}
    return {'index':index,'unique_originals':len(routes),'origins':hosted,'removed_originals':sorted(routes),
            'kept_originals':sorted(keep),
            'exact_mirror_routes':exact_routes,'routes':routes,
            'protected_intake_originals':sorted(protected),
            'exact_legacy_originals':sorted(legacy),
            'main_planned_bytes':main_size,'mirror_planned_bytes':mirror_size,**third,
            'visual_and_rights_checks_pending':True,'publication_credit':0}
