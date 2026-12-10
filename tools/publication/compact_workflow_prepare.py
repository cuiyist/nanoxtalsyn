"""Reproduce the compact attachment inside the ordinary Source publisher."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Thread
from urllib.parse import unquote, urlsplit

from compact_pages_cutover_checks import COMMIT, require
from compact_pages_dependencies import collect
from compact_pages_transport import INTAKE_PINS


CONTROL_FILES={'figure-plan.json','artifact-index.json','mirror-deployments.json','browser-plan.json',
               'intake-pins.json','served-predecessor.json'}
PRIMARY_PART=re.compile(r'compact-primary-figures-[0-9]{2}\.zip')


def read(path):
    require(path.is_file() and not path.is_symlink() and path.resolve(strict=True)==path,'Expected a scoped regular control file')
    return json.loads(path.read_bytes())


def write(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f: json.dump(value,f,sort_keys=True,separators=(',',':'))


def run(*args):
    subprocess.run(tuple(map(str,args)),check=True)


def repo_origin(root):
    return subprocess.check_output(('git','-C',str(root),'remote','get-url','origin'),text=True).strip()


def serve(stack,root,mount):
    local=root.resolve(strict=True)
    class ReadOnly(SimpleHTTPRequestHandler):
        extensions_map={**SimpleHTTPRequestHandler.extensions_map,'.mjs':'text/javascript','.avif':'image/avif'}
        def translate_path(self,address):
            name=unquote(urlsplit(address).path,errors='strict')
            if not name.startswith(mount) or '\\' in name:return str(local/'.missing')
            target=(local/(name[len(mount):] or 'index.html')).resolve()
            return str(target if target.is_relative_to(local) and target.is_file() else local/'.missing')
        def log_message(self,*args):pass
    http=stack.enter_context(ThreadingHTTPServer(('127.0.0.1',0),ReadOnly))
    thread=Thread(target=http.serve_forever,daemon=True);thread.start()
    stack.callback(thread.join,3);stack.callback(http.shutdown)
    return f'http://127.0.0.1:{http.server_address[1]}{mount}'


def main():
    parser=ArgumentParser(description=__doc__)
    for label in ('source','work','inputs','mirror2','mirror3','playwright'):
        parser.add_argument('--'+label,type=Path,required=True)
    args=parser.parse_args()
    require(os.environ.get('GITHUB_ACTIONS')=='true','Run the ordinary publisher, not a disconnected local upload')
    src,work,bundle,m2,m3,playwright=(getattr(args,k).resolve(strict=True) for k in
                                     ('source','work','inputs','mirror2','mirror3','playwright'))
    require(all(not x.is_relative_to(src) for x in (work,bundle,m2,m3,playwright)) and
            repo_origin(m2) in ('https://github.com/cuiyist/nanoxtalsyn2','https://github.com/cuiyist/nanoxtalsyn2.git') and
            repo_origin(m3) in ('https://github.com/cuiyist/nanoxtalsyn3','https://github.com/cuiyist/nanoxtalsyn3.git'),
            'Only the owner-approved two auxiliary Git trees and isolated build roots')
    files={p.name for p in bundle.iterdir()}
    require(all((bundle/name).is_file() and not (bundle/name).is_symlink() for name in files) and
            all(n in CONTROL_FILES or PRIMARY_PART.fullmatch(n) for n in files) and
            {'figure-plan.json','artifact-index.json','mirror-deployments.json','browser-plan.json'}<=files,
            'The build inputs may contain only scoped JSON proofs and already-public derivative parts')
    normal=read(work/'build.json'); source=normal['source_commit']; plan=read(bundle/'figure-plan.json'); deploy=read(bundle/'mirror-deployments.json')
    require(COMMIT.fullmatch(source) and normal['final_tree_sha256']==normal['candidate_tree_sha256'] and
            plan['source_commit']==source and read(bundle/'browser-plan.json')['sourceCommit']==source and
            set(deploy)=={'mirror2','mirror3'},'Bind to a single normally reproduced exact Source candidate')
    for field,checkout in [('mirror2',m2),('mirror3',m3)]:
        pin=deploy[field]
        require(set(pin)=={'commit','run','attempt'} and COMMIT.fullmatch(pin['commit']) and
                subprocess.check_output(('git','-C',str(checkout),'rev-parse','HEAD'),text=True).strip()==pin['commit'],
                'Mount only the already identified figure-mirror commit')
    artifact_index=read(bundle/'artifact-index.json')
    require(set(artifact_index['artifacts'])=={f for f in files if PRIMARY_PART.fullmatch(f)},
            'Every exact compact input part must be explicitly checked, with no extras')
    runtime=src/'recipe-atlas/scripts';sys.path.insert(0,str(runtime))
    from compact_figure_inputs import assemble
    from pages_release_downloads import verify_anonymous_downloads
    derived=work/'compact-checked-derived-inputs'
    assemble(plan,artifact_index,bundle,m2,m3,derived)
    py=[sys.executable,'-B']; compact=work/'compact'
    command=[*py,runtime/'build_compact_pages_preview.py','--full-release',work/'final',
              '--source',src,'--figure-plan',bundle/'figure-plan.json','--derivatives-root',derived,'--output',compact]
    if 'intake-pins.json' in files:command+=['--intake-pins',bundle/'intake-pins.json']
    run(*command)
    control=compact/'control';control.mkdir()
    for name in ('intake-pins.json','served-predecessor.json'):
        if name in files:shutil.copyfile(bundle/name,control/name)
    stage_path=compact/'preview/compact-stage.private.json'; stage=read(stage_path)
    publication=src/'publication'
    native=src/'tools/mattersyn-release'
    boundary={}
    for alias,label in [('main','mattersyn-site'),('mirror','mattersyn2'),('mirror3','mattersyn3')]:
        area=compact/'preview'/alias; allowance=(control/'site-allowlist.json' if alias=='main' else control/f'{alias}-allowlist.json')
        run(*py,src/'tools/publication/prepare_allowlist.py','--root',area,'--guard',native/'public_release_guard.py',
            '--policy',publication/'public-release-policy.json','--registry',publication/'asset-rights-registry.json','--repo',label,
            '--source-commit',source,'--release-id',normal['release_id'],'--reviewer',normal['reviewer'],'--out',allowance)
        manifest=control/f'{alias}-native-manifest.json'; report=control/f'{alias}-native-boundary.json'
        run(*py,native/'export_release.py','--source-root',area,'--destination',compact/f'{alias}-checked','--repo',label,
            '--allowlist',allowance,'--policy',publication/'public-release-policy.json','--registry',publication/'asset-rights-registry.json',
            '--manifest-out',manifest,'--report-out',report)
        boundary[alias]=[read(manifest),read(report)]
    with ExitStack() as stack:
        base=serve(stack,compact/'preview/main','/nanoxtalsyn-site/')
        second=serve(stack,compact/'preview/mirror','/nanoxtalsyn2/')
        third=serve(stack,compact/'preview/mirror3','/nanoxtalsyn3/')
        screenshots=work/'receipts/compact-browser'
        subprocess.run(tuple(map(str,('node',src/'tools/ci/check_compact_release_routes.mjs',bundle/'browser-plan.json',
                       stage_path,base,second,screenshots,third))),
                       env={**os.environ,'PLAYWRIGHT_DIR':str(playwright)},check=True)
    two=deploy['mirror2']; archives=read(compact/'archives/download-index.json')
    proofs=collect(stage,archives,two['commit'],two['run'],two['attempt'],work/'receipts/compact-dependencies',
                   third=deploy['mirror3'],verify_archives=verify_anonymous_downloads)
    proofs['main_boundary']=boundary['main']; proofs['mirror_boundary']=boundary['mirror']
    proofs['mirror3']['boundary']=boundary['mirror3'];proofs['browser']=read(screenshots/'receipt.json')
    write(compact/'proofs.private.json',proofs)
    print(json.dumps({'source_commit':source,'prepared':str(compact),'publication_credit':0}))


if __name__=='__main__':main()
