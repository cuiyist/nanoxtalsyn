"""Produce local primary/figure-mirror previews from one stock validated build.

Usage: build_compact_pages_preview.py --full-release checked/final
       --source source-checkout --figure-plan plan.json --derivatives-root figures
       --output fresh-private-work

No network or publication is performed. The archive index and both previews
still need separate boundary, browser and release receipts.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from compact_pages_stage import stage_projection
from pages_intake_compatibility import bind_checked_intake
from pages_release_downloads import prepare_downloads, require


ATLAS_DIST = 'project/recipe-atlas/dist'


def read(path):
    return json.loads(Path(path).read_bytes())


def checked_stock_release(root):
    proof=read(root/'release-manifest.json')
    boundary_raw=(root/'boundary-manifest.json').read_bytes()
    boundary=json.loads(boundary_raw)
    report=read(root/'boundary-report.json')
    source=proof.get('source_commit','')
    require(proof.get('schema')=='mattersyn-reproducible-release/1' and
            proof.get('status')=='BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL' and proof.get('published') is False and
            re.fullmatch('[a-f0-9]{40}',source) and sha256(boundary_raw).hexdigest()==proof.get('boundary_manifest_sha256') and
            boundary.get('schema_version')=='mattersyn-public-release-manifest/1' and
            report.get('schema_version')=='mattersyn-public-boundary-report/1' and report.get('status')=='passed' and
            boundary['source_commit']==source and boundary['repo']==report['repo']=='mattersyn-site' and
            report['failure_count']==0 and report['passed_files']==report['checked_files']==boundary['file_count'],
            'The actual stock boundary and release manifest are required')
    def rows_of(manifest):
        records=manifest['files']
        rows={x['path']:{k:x[k] for k in ('bytes','sha256')} for x in records}
        require(rows and len(rows)==len(records),'Duplicate or empty checked inventory')
        return rows
    require(rows_of(proof)==rows_of(boundary) and len(proof['files'])==boundary['file_count'],
            'Original stock boundary does not cover the exact checked inventory')
    return proof


def scoped_derivatives(plan, root):
    families=plan['families']
    declared=plan['derivative_folders']
    require(isinstance(families,list) and families and len(families)==len(set(families)) and
            set(families)==declared.keys(),'Each derivative family needs its own exact directory')
    result={}
    for k,name in declared.items():
        p=Path(name)
        require(not p.is_absolute() and '..' not in p.parts and not p.drive, 'Unscoped private derivative path')
        child=(root/p).resolve(strict=True)
        require(child.is_relative_to(root) and child.is_dir(),'Unscoped private derivative root')
        result[k]=child
    return result


def main():
    cli=ArgumentParser(description=__doc__)
    for label in ('full-release','source','figure-plan','derivatives-root','output'):
        cli.add_argument('--'+label,type=Path,required=True)
    cli.add_argument('--intake-pins',type=Path,help='Exact normal intake compatibility path pins if new papers ship')
    opts=cli.parse_args()
    source=opts.source.resolve(strict=True)
    full=opts.full_release.resolve(strict=True)
    require(source==Path(__file__).resolve().parents[2], 'Use the checked Source code to build its own preview')
    proof=checked_stock_release(full)
    head=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
    dirty=subprocess.check_output(['git','-C',str(source),'status','--porcelain','--untracked-files=all'],text=True)
    require(not dirty and head==proof['source_commit'],'No changed or mismatched Source checkout')
    output=opts.output.resolve()
    require(all(not output.is_relative_to(root) and not root.is_relative_to(output) for root in (source,full)) and not output.exists(),
            'Use a new location outside both Source and the checked full stage')
    plan=read(opts.figure_plan)
    require(plan.get('source_commit')==head and plan.get('schema')=='nanoxtalsyn-private-figure-route-plan/1', 'Exact Source required for figure plan')
    derivatives=scoped_derivatives(plan,opts.derivatives_root.resolve(strict=True))
    protection=(bind_checked_intake(read(opts.intake_pins),proof,set(plan['families']))
                if opts.intake_pins is not None else None)
    carries=source/'publication/live-reverification-scope.json'
    required=read(carries)['required_paths'] if carries.is_file() else []
    plan['required_reverification_paths']=required
    from build_dataset import catalog_html
    dist=full/ATLAS_DIST
    downloads=prepare_downloads(dist,proof,output/'archives')
    candidate=stage_projection(dist,proof,plan,derivatives,downloads,catalog_html,output/'preview',
                               protected_intake_originals=protection)
    print(json.dumps({k:candidate[k] for k in ('source_commit','main_candidate_bytes','mirror_candidate_bytes',
          'mirror3_candidate_bytes','main_candidate_files','mirror_candidate_files','mirror3_candidate_files',
          'verified_public_or_released','publication_credit') if k in candidate}))


if __name__=='__main__':
    main()
