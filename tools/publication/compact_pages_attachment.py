"""Bind a compact Pages candidate to the stock artifacts it would replace.

This preflight does not stage or publish. The normal publisher must still
export and check the exact primary projection, push, and verify it anonymously.
"""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path

from compact_pages_cutover_checks import (COMMIT, exact_boundary, require,
                                          validate_cutover_prerequisites)
from pages_mirror_verification import inventory_digest


def read(path):
    return json.loads(path.read_bytes())


def inventory(root):
    """Read exactly regular files below a non-aliased candidate root."""
    root = Path(os.path.abspath(root))
    require(root.is_dir() and root.resolve(strict=True) == root, 'Candidate root must be a real directory')
    result = {}
    for path in root.rglob('*'):
        require(not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)(),
                'Aliased files or directories are not allowed in the candidate')
        if path.is_dir():
            continue
        require(path.is_file(), 'Non-regular file in the Pages candidate')
        with path.open('rb') as src:
            before = os.fstat(src.fileno())
            digest = file_digest(src, 'sha256').hexdigest()
            after = os.fstat(src.fileno())
        require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                'Candidate file changed during fingerprinting')
        result[path.relative_to(root).as_posix()] = {'bytes': after.st_size, 'sha256': digest}
    return result


def stock_tree_digest(rows):
    """Match release_batch.tree_digest without reading the stock build twice."""
    return sha256(json.dumps({p: row['sha256'] for p, row in rows.items()},
                             sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def bind_attachment(*, build, stock, primary, previous_site, stage, proofs):
    source = stage['source_commit']
    require(COMMIT.fullmatch(previous_site) and build['source_commit'] == source and
            build['schema'] == 'mattersyn-ci-site-build/1' and
            build['final_tree_sha256'] == build['candidate_tree_sha256'],
            'Require the exact Source, independently reproduced stock build, and Site predecessor')
    boundary_raw = (stock / 'boundary-manifest.json').read_bytes()
    stock_manifest = read(stock / 'release-manifest.json')
    stock_rows = inventory(stock / 'project/recipe-atlas/dist')
    require(stock_tree_digest(stock_rows) == build['final_tree_sha256'],
            'The stock candidate bytes differ from the recorded final tree')
    exact_boundary(json.loads(boundary_raw), read(stock / 'boundary-report.json'), stock_rows,
                   'mattersyn-site', source)
    require(stock_manifest.get('schema') == 'mattersyn-reproducible-release/1' and
            stock_manifest.get('status') == 'BOUNDARY_GATE_PASSED_PENDING_PUBLICATION_APPROVAL' and
            stock_manifest.get('source_commit') == source and stock_manifest.get('published') is False and
            stock_manifest.get('boundary_manifest_sha256') == sha256(boundary_raw).hexdigest() and
            len(stock_manifest['files']) == len(stock_rows) and
            {r['path']: {k:r[k] for k in ('bytes', 'sha256')} for r in stock_manifest['files']} == stock_rows,
            'Require the reproducible release bound to the original stock boundary')

    pinned = validate_cutover_prerequisites(stage, **proofs)
    primary_rows = inventory(primary)
    require(primary_rows == stage['main_inventory'], 'Pinned primary bytes differ from the reviewed candidate')
    require(all(p in primary_rows for p in stock_rows if p.endswith('.html')),
            'A previously available HTML address was removed')
    require(all(primary_rows.get(p) == old for p, old in stock_rows.items() if p.startswith('data/records/')),
            'A canonical record was removed or changed')
    return {**pinned, 'schema': 'nanoxtalsyn-compact-pages-stage-attachment/1',
            'previous_site_commit': previous_site, 'release_id': build['release_id'],
            'stock_inventory_sha256': inventory_digest(stock_rows),
            'stock_boundary_sha256': sha256(boundary_raw).hexdigest(),
            'stock_build_tree_sha256': build['final_tree_sha256'],
            'primary_payload_bytes': stage['main_candidate_bytes'],
            'primary_payload_files': stage['main_candidate_files']}


def main():
    cli = ArgumentParser(description=__doc__)
    for arg in ('stock-work', 'primary', 'stage', 'proofs', 'output'):
        cli.add_argument('--'+arg, type=Path, required=True)
    cli.add_argument('--previous-site', required=True)
    a = cli.parse_args()
    work = a.stock_work.resolve(strict=True)
    output = a.output.resolve()
    require(not output.is_relative_to(a.primary.resolve()) and not output.is_relative_to(work/'final'),
            'The attachment must not modify either checked candidate')
    # The operator provides reconciliation input containing the original receipts,
    # not a schema or a boolean that could stand in for those receipts.
    attachment = bind_attachment(build=read(work/'build.json'), stock=work/'final', primary=a.primary,
                                 previous_site=a.previous_site, stage=read(a.stage), proofs=read(a.proofs))
    with output.open('x', encoding='utf-8', newline='\n') as out:
        json.dump(attachment, out, sort_keys=True, indent=2)
        out.write('\n')


if __name__ == '__main__':
    main()
