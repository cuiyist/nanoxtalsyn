"""Read-only exact verification of a compact cutover's already-public dependencies."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

from compact_pages_cutover_checks import COMMIT, require
from pages_budget import deploy_seconds
from pages_mirror_verification import verify_mirror_inventory


MIRROR_REPO='cuiyist/nanoxtalsyn2'
MIRROR3_REPO='cuiyist/nanoxtalsyn3'
API='https://api.github.com/repos/'+MIRROR_REPO
RUNTIME=Path(__file__).resolve().parents[2]/'recipe-atlas'/'scripts'


def public_json(relative, *, repo=MIRROR_REPO):
    require(repo in (MIRROR_REPO,MIRROR3_REPO),'Only the owner-approved public figure repositories may be queried')
    url='https://api.github.com/repos/'+repo+relative
    req=Request(url,headers={'Accept':'application/vnd.github+json','User-Agent':'NanoXtalSyn-release-dependency-check'})
    with urlopen(req,timeout=45) as response:
        require(response.status==200 and response.geturl()==url,'Unexpected mirror metadata host or status')
        return json.load(response)


def exact_mirror_job(get, run_id, attempt, commit):
    require(type(run_id) is int and run_id>0 and type(attempt) is int and attempt>0 and COMMIT.fullmatch(commit),
            'Exact successful mirror commit, run and attempt required')
    branch=get('/branches/main')
    require(branch.get('commit',{}).get('sha')==commit,'Mirror main no longer names the intended Pages payload')
    base=f'/actions/runs/{run_id}'
    run=get(base)
    require(run.get('id')==run_id and run.get('run_attempt')==attempt and run.get('head_sha')==commit and
            run.get('head_branch')=='main' and run.get('status')=='completed' and run.get('conclusion')=='success' and
            run.get('path','').split('@')[0]=='.github/workflows/pages.yml',
            'A successful run of the actual mirror Pages workflow must match')
    jobs=get(base+f'/attempts/{attempt}/jobs?per_page=100')
    require(jobs.get('total_count')==len(jobs['jobs']) and jobs['total_count']<=100,
            'Require the complete exact attempt job list')
    timing=deploy_seconds(jobs['jobs'],run_id=run_id,attempt=attempt,site_commit=commit)
    return jobs['jobs'],timing


def staged_public_assets(stage,index):
    require(COMMIT.fullmatch(stage['source_commit']) and stage['archive_source']==stage['source_commit']==index['source_commit'] and
            stage.get('publication_credit')==0 and not stage.get('verified_public_or_released') and
            not stage.get('independent_local_runtime_experiment_not_stock_final') and
            index.get('outside_pages_bundle') is True and stage['download_assets']=={
                name:{k:v[k] for k in ('bytes','sha256','url')} for name,v in index['assets'].items()},
            'Do not use a detached runtime prototype or other Source archives for cutover')
    return index


def new_json(path, value):
    with path.open('x',encoding='utf-8',newline='\n') as out:
        json.dump(value,out,sort_keys=True,indent=2)


def collect(stage,index,commit,run,attempt,out,*,get=public_json,verify_mirror=verify_mirror_inventory,verify_archives=None,
            third=None,third_get=None):
    exact=staged_public_assets(stage,index)
    jobs,timing=exact_mirror_job(get,run,attempt,commit)
    third_inventory=stage.get('mirror3_inventory')
    require(bool(third_inventory)==bool(third) and (third is not None or third_get is None),
            'A third-host inventory requires an exact live commit, run, and attempt')
    if third is not None:
        third_get=third_get or (lambda relative: public_json(relative,repo=MIRROR3_REPO))
        third_jobs,third_timing=exact_mirror_job(third_get,third['run'],third['attempt'],third['commit'])
    if verify_archives is None:
        sys.path.insert(0,str(RUNTIME))
        from pages_release_downloads import verify_anonymous_downloads as verify_archives
    archives=verify_archives(exact)
    require(archives.get('passed') and archives.get('anonymous') and archives['assets']==stage['download_assets'],
            'Every exact public download must be independently verified first')
    # At normal publication pace this may take a long time. Preserve the one
    # exact dependency checkpoint rather than pretending the mirror has passed.
    out.mkdir(exist_ok=False)
    new_json(out/'anonymous-downloads.json',archives)
    new_json(out/'mirror-expected-timing.json',timing)
    mirror=verify_mirror(stage['mirror_inventory'],site_commit=commit,source_commit=stage['source_commit'])
    new_json(out/'anonymous-mirror.json',mirror)
    require(mirror.get('passed') and mirror.get('anonymous') and mirror.get('checked_files')==len(stage['mirror_inventory']),
            'The complete exact mirror inventory must pass anonymous byte comparison')
    _,fresh=exact_mirror_job(get,run,attempt,commit)
    require(fresh==timing,'Mirror deployment changed during verification')
    result={'downloads':archives,'mirror_verification':mirror,'mirror_jobs':jobs,'mirror_run':run,'mirror_attempt':attempt}
    if third is not None:
        new_json(out/'mirror3-expected-timing.json',third_timing)
        proof=verify_mirror(third_inventory,site_commit=third['commit'],source_commit=stage['source_commit'],mirror_repo='mattersyn3')
        new_json(out/'anonymous-mirror3.json',proof)
        require(proof.get('passed') and proof.get('anonymous') and proof.get('checked_files')==len(third_inventory),
                'The complete exact third-host inventory must pass anonymous byte comparison')
        _,fresh3=exact_mirror_job(third_get,third['run'],third['attempt'],third['commit'])
        _,fresh2=exact_mirror_job(get,run,attempt,commit)
        require(fresh3==third_timing and fresh2==timing,'An exact mirror deployment changed during verification')
        result['mirror3']={'verification':proof,'jobs':third_jobs,'run':third['run'],'attempt':third['attempt']}
    new_json(out/'compact-public-dependencies.json',result)
    return result


def main():
    a=ArgumentParser(description=__doc__)
    a.add_argument('--stage',type=Path,required=True)
    a.add_argument('--archives',type=Path,required=True)
    a.add_argument('--mirror-commit',required=True)
    a.add_argument('--mirror-run',type=int,required=True)
    a.add_argument('--attempt',type=int,required=True)
    a.add_argument('--mirror3-commit')
    a.add_argument('--mirror3-run',type=int)
    a.add_argument('--mirror3-attempt',type=int)
    a.add_argument('--out',type=Path,required=True)
    o=a.parse_args()
    root=o.stage.resolve(strict=True)
    dest=o.out.resolve()
    stage_bytes=root.read_bytes()
    archive_bytes=o.archives.resolve(strict=True).read_bytes()
    require(not dest.exists() and not dest.is_relative_to(root.parent),'Write a new receipt outside either Pages payload')
    third_values=(o.mirror3_commit,o.mirror3_run,o.mirror3_attempt)
    if any(value is not None for value in third_values) and not all(value is not None for value in third_values):
        a.error('the third mirror requires commit, run and attempt together')
    third=dict(zip(('commit','run','attempt'),third_values)) if o.mirror3_commit else None
    result=collect(json.loads(stage_bytes),json.loads(archive_bytes),o.mirror_commit,o.mirror_run,o.attempt,dest,third=third)
    new_json(dest/'inputs.json',{'stage_sha256':sha256(stage_bytes).hexdigest(),
        'download_index_sha256':sha256(archive_bytes).hexdigest(),'publication_credit':0})
    print(json.dumps({'mirror_verified_files':result['mirror_verification']['checked_files'],
                      'mirror3_verified_files':result.get('mirror3',{}).get('verification',{}).get('checked_files',0),
                      'download_assets':len(result['downloads']['assets']),'publication_credit':0}))


if __name__=='__main__':
    main()
