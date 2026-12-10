"""Fetch only the exact pre-approved figure/control attachments of a Site Data release."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from compact_pages_cutover_checks import COMMIT, require
from compact_workflow_prepare import CONTROL_FILES, PRIMARY_PART

HEX=re.compile('[a-f0-9]{64}')
NAME='compact-building-inputs.json'
SCHEMA='nanoxtalsyn-compact-publisher-inputs/1'


def part(body,source):
    require(body.get('schema')==SCHEMA and body.get('source_commit')==source and
            set(body)=={'schema','source_commit','files'} and set(body['files'])<=set(CONTROL_FILES)|{
                name for name in body['files'] if PRIMARY_PART.fullmatch(name)} and set(CONTROL_FILES)-{'served-predecessor.json','intake-pins.json'}<=body['files'].keys(),
            'Only the exact named compact control and primary derivatives')
    require(0<len(body['files'])<=50 and all(isinstance(meta,dict) and set(meta)=={'bytes','sha256'} and
                type(meta['bytes']) is int and 0<meta['bytes']<=(65_000_000 if PRIMARY_PART.fullmatch(name) else 25_000_000) and
                HEX.fullmatch(meta['sha256']) for name,meta in body['files'].items()),'Invalid compact release input sizes or pins')
    return body['files']


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit',required=True);parser.add_argument('--authorization-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True); opt=parser.parse_args()
    require(COMMIT.fullmatch(opt.source_commit) and HEX.fullmatch(opt.authorization_sha256),
            'Full exact Source commit and explicit compact attachment approval are required')
    out=opt.output.resolve();out.mkdir(); tag='data-'+opt.source_commit

    def download(name):
        subprocess.run(('gh','release','download',tag,'--repo','cuiyist/nanoxtalsyn-site','--pattern',name,'--dir',str(out)),check=True)

    download(NAME); header=out/NAME
    require(header.is_file() and not header.is_symlink() and header.stat().st_size<=50_000,'Missing small approved compact input index')
    raw=header.read_bytes();require(sha256(raw).hexdigest()==opt.authorization_sha256,'Compact input authorization hash differs')
    planned=part(json.loads(raw),opt.source_commit)
    for key,pin in planned.items():
        download(key); path=out/key
        require(path.is_file() and not path.is_symlink() and path.stat().st_size==pin['bytes'] and
                sha256(path.read_bytes()).hexdigest()==pin['sha256'],'A named external build input has changed')
    require({p.name for p in out.iterdir()}==set(planned)|{NAME},'Do not trust unlisted attachments')
    # Keep the verified authorization attached to the receipts, not the set of
    # controlled build inputs which must name only the declared files exactly.
    header.rename(out.parent/'compact-input-authorization.json')
    print(json.dumps({'source_commit':opt.source_commit,'exact_external_inputs':len(planned),'publication_credit':0}))


if __name__=='__main__':main()
