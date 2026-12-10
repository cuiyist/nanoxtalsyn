"""Preview a compact runtime projection; keep exact archive and record identities."""

from hashlib import sha256
import json
from pathlib import Path
import re

from build_reader_shards import compact_chemical_slice, encoded as encode_reader, shards
from catalog_view import release_download_urls
from pages_release_downloads import fingerprint, require
from public_reader_registry import BASE as READER, load_public_parts


def compact_content(dist, checked_manifest, downloads, dataset_renderer):
    """Return only typed replacements/omissions for a separate, subsequently gated stage.

    Inputs are the stock checked full build. Never unlink a file, alter a record,
    or treat a locally built Release attachment as proof it is anonymously live.
    """
    root = Path(dist).resolve(strict=True)
    data = root/'data'
    approved = {x['path']:{k:x[k] for k in ('sha256','bytes')} for x in checked_manifest['files']}
    require(len(approved)==len(checked_manifest['files']) and
            checked_manifest['source_commit']==downloads['source_commit'], 'Archive is not from this exact checked build')
    release_urls = release_download_urls({'pages_downloads':downloads})
    require(release_urls, 'Pinned public Release download addresses required')
    omit = set()
    archive_map = {}
    allowed_archive = re.compile(r'data/(records-manifest\.json|records(?:\.part\d{4,})?\.jsonl|'
                                 r'reader-presentation(?:\.part\d+)?\.json|reader-collection\.json|'
                                 r'synthesis-structure-pairs\.json|exports/[a-z_]+\.jsonl)')
    for asset,item in downloads['assets'].items():
        for path,digest in item['members'].items():
            require(path not in omit and allowed_archive.fullmatch(path) and approved.get(path)==digest and
                    (root/path).resolve(strict=True).is_relative_to(data) and fingerprint(root/path)==digest,
                    'Each compacted export must have one exact archived copy')
            require(not path.startswith('data/records/'), 'Individual canonical record URL cannot be removed')
            omit.add(path)
            archive_map[path] = release_urls[asset]
    # Make old catalogue lookup URLs resolve as indexes, not as duplicate data copies.
    # Scoped Reader clients read one original view. The complete old representation
    # (including all figure groups and metadata) is preserved verbatim in its ZIP.
    reader = load_public_parts((data/READER).read_bytes(),lambda name:(data/name).read_bytes())
    expected_shards = shards(reader)
    for key,raw in expected_shards.items():
        relative = f'data/reader/{key}'
        path = root/relative
        require(fingerprint(path)==approved.get(relative) and json.loads(path.read_bytes())==json.loads(raw),
                'Reader shard differs from the original public projection')
    alias = {**{key:value for key,value in reader.items() if key not in {'records','materials','figures_by_source'}},
             'records':{rid:{} for rid in reader['records']},
             'materials':{mid:{'record_ids':view['record_ids']} for mid,view in reader['materials'].items()},
             'figures_by_source':{},'archive_download':release_urls['reader-presentation.zip'],
             'representation':'record_and_material_reader_shards'}
    updates = {f'data/{READER}':encode_reader(alias)}
    omit.remove(f'data/{READER}')
    # Active catalogue links point directly to the verified assets. A browser
    # arriving at an old, now-absent asset path can still find the exact bundle.
    updates['legacy-download-index.mjs'] = (
        '// Generated exact historical download locations.\nexport default Object.freeze('+
        json.dumps({path:archive_map[path] for path in sorted(omit)},separators=(',',':'),ensure_ascii=True)+');\n'
    ).encode('ascii')

    shared_path = 'assets/chemical-registry/registry.json'
    original_registry = (root/shared_path).read_bytes()
    shared_digest = sha256(original_registry).hexdigest()
    require(approved[shared_path]['sha256']==shared_digest, 'Unbound shared chemical entry table')
    shared_rows = json.loads(original_registry)['entries']
    shared = {entry['id']:entry for entry in shared_rows}
    require(len(shared)==len(shared_rows), 'Duplicate shared chemical identity')
    for key,meta in approved.items():
        if not (key.startswith('data/reader/chemicals/') and key.endswith('.json')):
            continue
        path = root/key
        require(fingerprint(path)==meta, 'Unbound chemical reader slice')
        raw = json.loads(path.read_bytes())
        smaller = compact_chemical_slice(raw,shared,shared_digest)
        if smaller is not raw:
            projected = encode_reader(smaller)
            if len(projected)<meta['bytes']:
                updates[key] = projected

    report = json.loads((data/'validation-report.json').read_bytes())
    dataset = json.loads((data/'dataset-manifest.json').read_bytes())
    collection = json.loads((data/'reader-collection.json').read_bytes())
    require(report['records']==dataset['record_count']==downloads['record_count'], 'Catalogue record counts moved')
    rendered = dataset_renderer({**report,'pages_downloads':downloads},dataset,collection['pairs']).encode('utf-8')
    require(all(url.encode() in rendered for url in release_urls.values()) and b'images/private' not in rendered,
            'Rendered Data page is missing a bound Release link')
    updates['dataset.html'] = rendered
    require(not (omit & updates.keys()) and all(k in approved for k in updates) and
            not any(k.startswith(('records/','data/records/')) for k in updates), 'No canonical record or recipe page rewritten')
    saved = sum(approved[k]['bytes'] for k in omit) + sum(approved[k]['bytes']-len(v) for k,v in updates.items())
    report = {'source_commit':downloads['source_commit'],'runtime_data_bytes_saved':saved,
              'archived_paths':sorted(omit),'changed_data_paths':sorted(updates),
              'checked_reader_shards':len(expected_shards),'release_attachments_must_be_verified':True,
              'requires_fresh_compact_boundary_and_browser_check':True,'publication_credit':0}
    return updates, omit, report
