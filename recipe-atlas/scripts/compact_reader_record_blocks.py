"""Replace repeated Reader presentation objects with exact shared references."""
from collections import Counter
from base64 import b64encode
import gzip
from hashlib import sha256
import json
import re
import zlib

from build_reader_shards import encoded
from pages_release_downloads import require


REF='nanoxtalsyn-shared-reader-record/1'
BUCKET='nanoxtalsyn-reader-block-bucket/1'
PREFIX='data/reader/records/'
SCOPE=re.compile(r'data/reader/records/[A-Za-z0-9][A-Za-z0-9._-]*\.json')
ID=re.compile(r'[a-f0-9]{32}')
KEY='_shared_reader_block'
BUCKET_ROUTE=re.compile(r'data/reader/records/_shared-blocks-([a-f0-9])\.json\Z',re.ASCII)
BUCKET_TRANSPORT='nanoxtalsyn-internal-index-transport/1'
MAX_BUCKET_BYTES=2_000_000


def pack_bucket_transports(files):
    """Transport only browser-internal buckets while preserving every original shard pin."""
    output={}
    count=0
    saved=0
    for path,raw in sorted(files.items()):
        m=BUCKET_ROUTE.fullmatch(path)
        require(m is not None and isinstance(raw,bytes),'Only exact generated Reader value dictionaries')
        obj=json.loads(raw.decode('utf-8','strict'))
        require(isinstance(obj,dict) and set(obj)=={'schema','blocks'} and obj['schema']==BUCKET
                and isinstance(obj['blocks'],dict) and encoded(obj)==raw and all(
                    ID.fullmatch(k) and k[0]==m[1] and ref(encoded(v))==k for k,v in obj['blocks'].items()),
                'Every stable block identity must originate in this exact full Reader bucket')
        if not 4096<=len(raw)<MAX_BUCKET_BYTES:
            output[path]=raw
            continue
        compressed=gzip.compress(raw,compresslevel=9,mtime=0)
        decoder=zlib.decompressobj(31)
        require(decoder.decompress(compressed,len(raw)+1)==raw and decoder.eof and not decoder.unused_data
                and not decoder.unconsumed_tail,'Never vary a bucket with a Reader record reference')
        wire=encoded({'schema':BUCKET_TRANSPORT,'path':path,'length':len(raw),
                      'sha256':sha256(raw).hexdigest(),'gzip':b64encode(compressed).decode('ascii')})
        use=wire if len(wire)<len(raw) else raw
        output[path]=use
        if use!=raw:count+=1;saved+=len(raw)-len(use)
    return output,{'packed':count,'bytes_saved':saved}


def ref(raw):
    return sha256(raw).hexdigest()[:32]


def resolve_record(view, buckets, bucket_pins=None):
    if view.get('schema')!=REF:
        return view
    selected=view['blocks']
    bucket_pins=(bucket_pins if bucket_pins is not None else
                 {k:sha256(encoded(buckets[k])).hexdigest() for k in selected})
    result={}
    for k,v in view['view'].items():
        if isinstance(v,dict) and KEY in v:
            require(set(v)=={KEY} and ID.fullmatch(v[KEY]),'Malformed Reader value reference')
            ident=v[KEY]
            bucket=ident[0]
            require(bucket in selected and selected[bucket]==bucket_pins[bucket],
                    'Reader value has no exact compatible shard pin')
            result[k]=buckets[bucket]['blocks'][ident]
        else:
            result[k]=v
    return result


def compact_record_views(root, verified):
    """Check every original and require the reconstructed JSON bytes to be exact."""
    paths={}
    for k,pin in verified.items():
        if not SCOPE.fullmatch(k):
            continue
        raw=(root/k).read_bytes()
        require({'bytes':len(raw),'sha256':sha256(raw).hexdigest()}==pin,'Unbound Reader record shard')
        state=json.loads(raw)
        require(isinstance(state,dict) and state.get('schema')!=REF and encoded(state)==raw,
                'Only exact canonical stock Reader presentation shards may be compacted')
        paths[k]=(raw,state)
    objects={}
    counts=Counter()
    views={}
    for k,(_,doc) in paths.items():
        values={}
        for field,value in doc.items():
            if not isinstance(value,(dict,list)) or not value:
                continue
            require(not isinstance(value,dict) or KEY not in value,'Reserved Reader reference key')
            raw=encoded(value)
            if len(raw)<180:
                continue
            ident=ref(raw)
            require(ident not in objects or objects[ident]==raw,'Reader shared object identity collision')
            objects[ident]=raw
            values[field]=ident
        views[k]=values
        counts.update(values.values())
    used={i for i,n in counts.items() if (n-1)*len(objects[i])>n*58+160}
    while used:
        buckets={}
        for i in sorted(used):
            buckets.setdefault(i[0],{'schema':BUCKET,'blocks':{}})['blocks'][i]=json.loads(objects[i])
        files={PREFIX+'_shared-blocks-'+k+'.json':encoded(value) for k,value in buckets.items()}
        digests={k:sha256(files[PREFIX+'_shared-blocks-'+k+'.json']).hexdigest() for k in buckets}
        updates={}
        refs_used=set()
        for path,(raw,view) in paths.items():
            replace={k:i for k,i in views[path].items() if i in used}
            if not replace:
                continue
            subset={i[0]:digests[i[0]] for i in sorted(set(replace.values()))}
            trial={'schema':REF,'blocks':subset,'view':{
                k:{KEY:replace[k]} if k in replace else v for k,v in view.items()}}
            output=encoded(trial)
            if len(output)>=len(raw):
                continue
            require(encoded(resolve_record(trial,buckets,digests))==raw,'Reader view changed under exact reconstruction')
            updates[path]=output
            refs_used.update(replace.values())
        if refs_used==used:
            saving=sum(verified[k]['bytes']-len(raw) for k,raw in updates.items())-sum(map(len,files.values()))
            if saving<=0:
                break
            require(not files.keys()&verified.keys(),'Existing Reader paths may not be overwritten by a shared bucket')
            return updates,files,{'updated_reader_records':len(updates),'shared_buckets':len(files),
                                  'exact_reconstructions':len(updates),'net_reader_bytes_saved':saving}
        used=refs_used
    return {},{}, {'updated_reader_records':0,'shared_buckets':0,'exact_reconstructions':0,'net_reader_bytes_saved':0}
