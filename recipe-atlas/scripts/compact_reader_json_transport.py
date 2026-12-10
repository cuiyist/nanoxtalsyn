"""Reversible bounded byte transport for same-address scoped Reader data."""
from base64 import b64decode,b64encode
import gzip
from hashlib import sha256
import json
import re
import zlib


SCHEMA='nanoxtalsyn-reader-json-transport/1'
MAX=1_000_000
SCOPE=re.compile(r'data/(?:reader/(?:(?:records|chemicals)/[A-Za-z0-9][A-Za-z0-9._-]*|figure-citations/[a-z0-9][a-z0-9._-]?)|papers/paper-[a-f0-9]+)\.json\Z')
HEX=re.compile(r'[a-f0-9]{64}\Z')


def need(ok,why):
    if not ok:
        raise ValueError(why)


def decode(path,raw):
    """Return unchanged bytes for old uncompressed payload or exact restored JSON."""
    doc=json.loads(raw)
    need(isinstance(doc,dict),'Scoped Reader data must be an object')
    if doc.get('schema')!=SCHEMA:
        return raw
    n=doc.get('length')
    need(set(doc)=={'schema','path','sha256','length','gzip'} and SCOPE.fullmatch(path) and
         doc['path']==path and type(n) is int and 0<n<MAX and
         isinstance(doc['sha256'],str) and HEX.fullmatch(doc['sha256']) and
         isinstance(doc['gzip'],str) and 0<len(doc['gzip'])<n, 'Invalid compact scoped Reader header')
    binary=b64decode(doc['gzip'],validate=True)
    worker=zlib.decompressobj(31)
    plain=worker.decompress(binary,n+1)
    need(len(plain)==n and worker.eof and not worker.unconsumed_tail and not worker.unused_data and
         sha256(plain).hexdigest()==doc['sha256'], 'Scoped Reader restored bytes do not match')
    recovered=json.loads(plain)
    need(isinstance(recovered,dict) and recovered.get('schema')!=SCHEMA,'Nested compact scoped Reader envelope')
    return plain


def project(path,raw):
    need(SCOPE.fullmatch(path) and isinstance(raw,bytes),'Unrecognized scoped Reader URL')
    original=decode(path,raw)
    need(original==raw,'Never double-pack a scoped Reader object')
    if len(raw)>=MAX:
        return raw
    capsule={'schema':SCHEMA,'path':path,'sha256':sha256(raw).hexdigest(),'length':len(raw),
             'gzip':b64encode(gzip.compress(raw,compresslevel=6,mtime=0)).decode('ascii')}
    encoded=(json.dumps(capsule,ensure_ascii=True,separators=(',',':'))+'\n').encode('ascii')
    if len(encoded)>=len(raw):
        return raw
    need(decode(path,encoded)==raw,'Full scoped view must be byte-reversible')
    return encoded
