"""Factor identical scoped chemical entries without replacing evidence or aliases."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from build_reader_shards import CHEMICAL_REFS_SCHEMA, CHEMICAL_SCHEMA, encoded
from pages_release_downloads import require


SLICE='nanoxtalsyn-chemical-overlay-slice/1'
BUCKET='nanoxtalsyn-chemical-overlay-bucket/1'
PREFIX='data/reader/chemicals/'
PATH=re.compile(PREFIX+r'[A-Za-z0-9][A-Za-z0-9._-]*\.json\Z')
ID=re.compile(r'[a-f0-9]{32}\Z')


def resolve(doc,buckets,pins):
    if doc.get('schema')!=SLICE:
        return doc
    base=doc['slice']
    parts=doc['buckets']
    rows=[]
    for ref in doc['order']:
        if isinstance(ref,int) and not isinstance(ref,bool):
            rows.append(base['registry']['entries'][ref])
            continue
        require(isinstance(ref,str) and ID.fullmatch(ref) and
                parts.get(ref[0])==pins[ref[0]],'Invalid exact chemical scope reference')
        rows.append(buckets[ref[0]]['entries'][ref])
    return {**base,'registry':{**base['registry'],'entries':rows}}


def compact_overlays(root,pinned):
    """Measure identical whole entries, not just those with the same compound ID."""
    root=Path(root).resolve(strict=True)
    data,entry_bytes={},{}
    count=Counter()
    for key in sorted(pinned):
        if not PATH.fullmatch(key):
            continue
        p=(root/key).resolve(strict=True)
        require(p.is_relative_to(root),'Unbound scoped chemical path')
        raw=p.read_bytes()
        require(pinned[key]=={'bytes':len(raw),'sha256':sha256(raw).hexdigest()},
                'Chemistry inputs differ from exact approved candidate')
        value=json.loads(raw)
        require(value['schema'] in (CHEMICAL_SCHEMA,CHEMICAL_REFS_SCHEMA) and encoded(value)==raw,
                'Only original exact scoped chemistry JSON is supported')
        entries=value['registry']['entries']
        require(isinstance(entries,list) and len({e['id'] for e in entries})==len(entries),
                'Scoped chemical identities must be unique')
        IDs=[]
        for row in entries:
            b=encoded(row)
            ident=sha256(b).hexdigest()[:32]
            require(ident not in entry_bytes or entry_bytes[ident]==b,'Semantic entry digest collision')
            entry_bytes[ident]=b
            IDs.append(ident)
        count.update(IDs)
        data[key]=(raw,value,IDs)

    keep={key for key,n in count.items() if (n-1)*len(entry_bytes[key])>100*n+170}
    while keep:
        buckets={}
        for key in sorted(keep):
            buckets.setdefault(key[0],{'schema':BUCKET,'entries':{}})['entries'][key]=json.loads(entry_bytes[key])
        blobs={k:encoded(bucket) for k,bucket in buckets.items()}
        pins={k:sha256(raw).hexdigest() for k,raw in blobs.items()}
        overrides={}
        referenced=set()
        for path,(raw,stock,identities) in data.items():
            if not keep.intersection(identities):
                continue
            local=[]
            order=[]
            used=set()
            for v,iden in zip(stock['registry']['entries'],identities,strict=True):
                if iden in keep:
                    order.append(iden)
                    used.add(iden)
                    continue
                order.append(len(local))
                local.append(v)
            draft={'schema':SLICE,'slice':{**stock,'registry':{**stock['registry'],'entries':local}},
                   'order':order,'buckets':{k:pins[k] for k in sorted({i[0] for i in used})}}
            new=encoded(draft)
            if len(new)>=len(raw):
                continue
            require(encoded(resolve(draft,buckets,pins))==raw,'Exact scoped chemical JSON did not round-trip')
            referenced.update(used)
            overrides[path]=new
        if referenced!=keep:
            keep=referenced
            continue
        additions={PREFIX+'_enriched-'+k+'.json':v for k,v in blobs.items()}
        require(not (additions.keys()&pinned.keys()),'Must not overwrite any existing chemical URL')
        decrease=sum(len(data[k][0])-len(v) for k,v in overrides.items())-sum(map(len,blobs.values()))
        if decrease<=0:
            break
        return overrides,additions,{'examined':len(data),'reconstructed':len(overrides),
              'entry_objects':len(keep),'buckets':len(blobs),'largest_bucket_bytes':max(map(len,blobs.values())),
              'byte_saving':decrease,'original_scope_is_exact':True}
    return {},{},{'examined':len(data),'reconstructed':0,'entry_objects':0,
                   'buckets':0,'largest_bucket_bytes':0,'byte_saving':0,'original_scope_is_exact':True}
