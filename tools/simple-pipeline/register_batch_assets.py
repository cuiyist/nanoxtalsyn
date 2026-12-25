#!/usr/bin/env python3
"""Append exact source_extracted crop/artwork rights; retain all prior registry rows/rules.

Uses canonical record identities and public Reader sidecars, never pass/pair files.
Default is a dry run. Normal source preparation, allowlist and release gates follow.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'recipe-atlas/scripts'))
from reader_presentation_registry import load_reviewed_reader
from figure_source_citations import bind_citation, citation_fields, published_bibliography

COMPACT_RIGHTS_THRESHOLD = 80 * 2**20
RIGHTS_BLOB_LIMIT = 100 * 2**20
DECEMBER_5_FIGURE_DIRECTION = 'owner-2026-12-05-V1'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def serialized(path, data, *, guard=None):
    path = Path(path)
    before = path.read_bytes()
    suffix = '\n' if before.endswith(b'\n') else ''

    def encode(text):
        if b'\r\n' in before:
            text = text.replace('\n', '\r\n')
        return text.encode('utf-8')

    raw = encode(json.dumps(data, ensure_ascii=False, indent=2) + suffix)
    if path.name == 'asset-rights-registry.json':
        if len(raw) > COMPACT_RIGHTS_THRESHOLD:
            raw = encode(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + suffix)
        if guard is not None and (len(raw) >= RIGHTS_BLOB_LIMIT or
                json.loads(before).get('schema_version') == guard.RIGHTS_POOL_SCHEMA):
            raw = guard.encode_asset_rights_pool(data) + encode(suffix)
        if len(raw) >= RIGHTS_BLOB_LIMIT:
            raise ValueError('asset rights registry exceeds the bounded Git blob size; retain all entries and stop before writing')
    return raw


def public_asset(atlas, path, expected):
    if not isinstance(path, str) or '\\' in path or not path.startswith('assets/') or any(p in ('', '.', '..') for p in path.split('/')):
        raise ValueError('invalid public asset path')
    target = atlas / 'static' / path
    target.resolve().relative_to((atlas / 'static').resolve())
    raw = target.read_bytes()
    if digest(raw) != expected: raise ValueError(f'asset checksum differs: {path}')
    return raw


def _si_data(atlas, proof, doi):
    """Read the one pinned, quote-free batch export, never a private CHECK file."""
    name = proof['batch_file']
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]*\.json', name):
        raise ValueError('invalid SI batch name')
    base = atlas.resolve() / 'data/simple-pipeline-batches'
    path = base / name
    if path.resolve() != path:
        raise ValueError('redirected SI batch')
    raw = path.read_bytes()
    if digest(raw) != proof['batch_sha256']:
        raise ValueError('SI batch checksum differs')
    rows = json.loads(raw)
    [article] = [a for a in rows if a['doi'].casefold() == doi.casefold()]
    return article


def _typed(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _si_origin(atlas, proof, record, source, record_hash, side, fig, binding, citation):
    """Project only the verified public locator fields, never the private proof."""
    rid, sid, doi = record['record_id'], source['id'], source['doi']
    loc = binding['locators']
    page, slug, pdf = loc['page'], loc['id'], loc['source_sha256']
    label, path, asset = fig['source_locator']['figure'], fig['public_asset'], fig['public_asset_sha256']
    if (not isinstance(proof, dict) or 'si_origin' in proof or proof['source_id'] != sid or proof['record_id'] != rid or proof['record_sha256'] != record_hash
            or proof['asset_sha256'] != asset or not re.fullmatch('[a-f0-9]{64}', asset)
            or type(proof['asset_bytes']) is not int or proof['asset_bytes'] <= 0
            or proof['locators'] != loc or type(proof['locators']['page']) is not int
            or source['url'] != binding['url'] or source['url'] != 'https://doi.org/' + doi
            or source['si_status'] != 'supporting information text included in local extraction'
            or sum(s.get('id') == sid for s in record['sources']) != 1):
        raise ValueError('SI proof differs from record or asset')
    article = _si_data(atlas, proof, doi)
    if (not citation or citation['doi'] != doi or citation_fields(citation) != citation
            or proof['citation'] != citation or citation_fields(article) != citation
            or citation_fields({'journal': citation['journal'], **source}) != citation):
        raise ValueError('SI requires a complete matching primary citation')

    # Data indexes the saved concatenation. Find the physical volume by its
    # independently bound digest, not by the label, a page guess or SI order.
    spans, documents = article['document_spans'], proof['documents']
    combined = proof['combined_page']
    if (type(combined) is not int or type(article['page_count']) is not int
            or not isinstance(spans, list) or not isinstance(documents, list)
            or len(spans) < 2 or article['page_count'] != spans[0]['pages']):
        raise ValueError('SI document map missing')
    seen, offset, found = set(), 0, False
    volumes = []
    for i, (span, doc) in enumerate(zip(spans, documents, strict=True)):
        role, count, sha = ('si' if i else 'main'), span['pages'], doc['sha256']
        if (type(count) is not int or count < 1 or type(span['offset']) is not int
                or span != dict(role=role, pages=count, offset=offset)
                or type(doc['pages']) is not int or type(doc['offset']) is not int
                or doc != dict(span, sha256=sha) or sha in seen or not re.fullmatch('[a-f0-9]{64}', sha)):
            raise ValueError('SI document map differs')
        volumes.append(dict(role=role, pages=count, offset=offset, source_sha256=sha))
        seen.add(sha)
        if sha == pdf:
            found = role == 'si' and page <= count and offset + page == combined
        offset += count
    read_pages = article['pages_read']
    if (not found or asset in seen or not isinstance(read_pages, list) or combined not in read_pages
            or any(type(n) is not int or not 1 <= n <= offset for n in read_pages)
            or read_pages != sorted(set(read_pages)) or offset > 20000
            or any(not any(s['offset'] < n <= s['offset'] + s['pages'] for n in read_pages) for s in spans)):
        raise ValueError('SI physical source differs')

    [data] = [f for f in article['figures'] if f.get('asset_sha256') == asset
              or f.get('file') == slug + '.png' or f.get('figure') == label]
    [show] = [f for f in side['figures_by_source'][sid] if f.get('public_asset') == path
              or f.get('public_asset_sha256') == asset or f.get('id') == sid + '-' + slug]
    prov = fig['provenance']
    categories = data['categories']
    if (not isinstance(categories, list) or not categories or categories != fig['categories']
            or not all(k in ('structure', 'property', 'other') for k in categories)
            or not re.fullmatch(r'[A-Za-z0-9 .-]+', label)):
        raise ValueError('invalid SI caption fields')
    fallback = (f'{label}; cited Supporting Information, PDF page {page}. '
                f'Automatic caption-based category: {" and ".join(categories)}. '
                'Paper-level evidence; no sample match is asserted.')
    pointer = dict(data_path=f'data/records/{rid}.json', json_pointer='/products', input_sha256=record_hash)
    if (_typed(show) != _typed(fig) or fig['source_id'] != sid or fig['id'] != sid + '-' + slug
            or path != f'assets/paper-reviews/{sid}/{slug}.png' or fig['source'] != pointer
            or fig['record_links'] != [rid] or fig['title'] != label or not fig['public_caption'].strip()
            or fig['source_locator'] != dict(document_role='si', page=page, figure=label)
            or type(show['source_locator']['page']) is not int or type(show['provenance']['pdf_page']) is not int
            or type(prov['pdf_page']) is not int or prov['pdf_page'] != page
            or fig['copyright_permission_verified'] is not False
            or prov['license_statement'] != 'permission_not_established'
            or prov['resampled'] is not False or prov['source_pixels_redrawn'] is not False
            or prov['render_tool'] != 'PyMuPDF automatic PDF figure-region crop'):
        raise ValueError('SI Reader binding differs')
    geometry = ('render_dpi', 'page_size_pdf_points', 'crop_box_pdf_points', 'pixel_size')
    if (set(data) != {'source_pdf_sha256', 'asset_sha256', 'figure', 'file', 'page',
                      'categories', 'caption', 'render_tool', *geometry}
            or data['source_pdf_sha256'] != pdf or data['asset_sha256'] != asset
            or data['figure'] != label or data['file'] != slug + '.png'
            or type(data['page']) is not int or data['page'] != combined
            or data['caption'] != fallback or fig['caption'] != fallback
            or data['render_tool'] != 'PyMuPDF' or type(prov['render_dpi']) is not int
            or prov['render_dpi'] <= 0 or any(_typed(data[k]) != _typed(prov[k]) for k in geometry)):
        raise ValueError('SI Data binding differs')
    w, h = prov['page_size_pdf_points']
    x0, y0, x1, y1 = prov['crop_box_pdf_points']
    px, py = prov['pixel_size']
    if (not all(type(n) in (int, float) and math.isfinite(n) for n in (w, h, x0, y0, x1, y1))
            or not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h)
            or not all(type(n) is int and n > 0 for n in (px, py))):
        raise ValueError('invalid SI crop geometry')

    # Cross-check independent primary/crop pins against the selected document
    # map, canonical record, Reader and Data. Do not synthesize missing evidence.
    primary = dict(id=sid, doi=doi, url=source['url'], source_sha256=volumes[0]['source_sha256'])
    original = dict(document_role=loc['document_role'], physical_page=page,
                    combined_saved_pair_page=data['page'], label=data['figure'],
                    source_sha256=data['source_pdf_sha256'], asset_sha256=data['asset_sha256'])
    if _typed(proof['primary']) != _typed(primary) or _typed(proof['original']) != _typed(original):
        raise ValueError('SI original or primary does not match independent evidence')

    # source and source_locator were checked as exact dictionaries above.
    # Exclude captions, crop_includes, paths to PDF files and any other extras.
    reader = {k: fig[k] for k in ('id', 'source_id', 'title', 'record_links', 'public_asset',
                                  'public_asset_sha256', 'copyright_permission_verified',
                                  'source', 'source_locator')}
    reader['provenance'] = {k: prov[k] for k in (
        'asset_sha256', 'render_tool', *geometry, 'source_pdf_sha256', 'pdf_page',
        'resampled', 'source_pixels_redrawn', 'license_statement')}
    return copy.deepcopy(dict(documents=volumes, primary=primary, original=original,
                              citation=citation, reader=reader))


def register(repo, record_ids, recorded_at, direction_id, reviewer, guard, apply=False, new_name_card_paths=None,
             *, si_proofs=None):
    """Optional SI proof map keyed by exact public path, supplied only by the checked caller.

    Build from an independently verified plan p and its exact saved documents,
    primary citation, final record and quote-free Data export. Example:

        si_proofs = {p.path: dict(
            source_id=p.source_id, record_id=p.record_id, record_sha256=record_sha256,
            asset_sha256=p.asset_sha256, asset_bytes=p.asset_bytes, locators=p.registry_locators,
            combined_page=p.combined_page, citation=citation_fields(approved_citation),
            primary=dict(id=p.source_id, doi=approved_citation['doi'], url=approved_citation['url'],
                         source_sha256=locator['exact_main_citation']['sha256']),
            original=dict(document_role=locator['document_role'], physical_page=locator['physical_page'],
                          combined_saved_pair_page=locator['combined_saved_pair_page'], label=locator['label'],
                          source_sha256=locator['exact_crop_source']['sha256'], asset_sha256=crop['sha256']),
            documents=[dict(s, sha256=d['binding']['sha256'])
                       for s, d in zip(p.data_spans, documents, strict=True)],
            batch_file=batch_basename, batch_sha256=batch_sha256)}

    Never derive proof from the Reader itself. This checks consistency, not
    approval. All independent evidence checks and the release guard still apply.
    """
    if si_proofs is None:
        si_proofs = {}
    if not isinstance(si_proofs, dict) or (si_proofs and (
            new_name_card_paths is not None or direction_id != DECEMBER_5_FIGURE_DIRECTION)):
        raise ValueError('SI proofs require ordinary V1 figure registration')
    si_seen = set()
    # Revision-only extension: unchanged, already-approved figures/apparatus do
    # not need new provenance rows. An explicit nonempty set can register only
    # newly generated, canonically bound name-card assets through the same gate.
    if new_name_card_paths is not None:
        if (not isinstance(new_name_card_paths,set) or not new_name_card_paths
            or any(not isinstance(p,str) or not re.fullmatch(r'assets/chemical-registry/svg/name-card-[a-z0-9-]+\.svg',p)
                   for p in new_name_card_paths)):
            raise ValueError('Revision asset selection must name exact generated name-card paths')
    repo = Path(repo); atlas = repo / 'recipe-atlas'
    registry_path = repo / 'publication/asset-rights-registry.json'
    policy_path = repo / 'publication/public-release-policy.json'
    current_bytes = registry_path.read_bytes()
    policy = read(policy_path)
    if policy.get('asset_rights_registry_sha256') != digest(current_bytes):
        raise ValueError('existing registry checksum is not pinned')
    registry = guard.decode_asset_rights_registry(current_bytes)
    original_assets, original_rules = copy.deepcopy(registry['assets']), copy.deepcopy(policy['path_rules'])
    guard._registry_assets(registry)
    side = load_reviewed_reader(atlas / 'data/reader-presentation-reviewed.json')
    figure_bibliography = published_bibliography(atlas) if direction_id == DECEMBER_5_FIGURE_DIRECTION else None
    chemical_base = atlas / 'static/assets/chemical-registry'
    chemistry = {e['id']: e for e in read(chemical_base / 'registry.json')['entries']}
    chemical_bindings = read(chemical_base / 'bindings.json')['recordBindings']
    candidates = {}
    ac1_paths = set()

    def add(path, expected, classification, binding, provenance, rights, record_status=None):
        raw = public_asset(atlas, path, expected)
        key = (path, digest(raw))
        if key not in candidates:
            asset = {'asset_hash': digest(raw), 'classification': classification,
                     'delivery_paths': [{'repo': 'mattersyn', 'path': 'recipe-atlas/static/' + path, 'bytes': len(raw)},
                                        {'repo': 'mattersyn-site', 'path': path, 'bytes': len(raw)}],
                     'source_bindings': [], 'provenance_bindings': [], 'rights': rights}
            if record_status: asset['record_status'] = record_status
            candidates[key] = (asset, raw)
        asset, _ = candidates[key]
        if binding not in asset['source_bindings']: asset['source_bindings'].append(binding)
        if provenance not in asset['provenance_bindings']: asset['provenance_bindings'].append(provenance)

    for rid in sorted(set(record_ids)):
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', rid): raise ValueError('invalid record id')
        record_path = atlas / 'data/records' / (rid + '.json'); record = read(record_path)
        if record.get('record_id') != rid or (record.get('quality') or {}).get('review_status') != 'source_extracted':
            raise ValueError(f'not an extracted record: {rid}')
        sid = (record.get('lineage') or {}).get('source_group')
        source = next((s for s in record.get('sources') or [] if s.get('id') == sid), {})
        doi = source.get('doi')
        if not re.fullmatch(r'10\.\d{4,9}/\S+', str(doi or '')): raise ValueError(f'DOI missing: {rid}')
        meta = side['records'].get(rid, {})
        ac1 = 'ac1_process_drawing' in meta and new_name_card_paths is None
        if ac1:
            from ac1_protocol import physical, source_check
            source_check(atlas, record, meta)
        if meta.get('source_id') != sid: raise ValueError(f'Reader source differs: {rid}')
        provenance = {'paper_id': sid, 'doi': doi, 'record_ids': [rid], 'review_status': 'source_extracted',
                      'source_record_sha256': digest(record_path.read_bytes()), 'note': 'Source-extracted facts and page locators; no independent audit asserted.'}
        base_binding = {'doi': doi, 'url': 'https://doi.org/' + doi}
        for fig in (meta.get('figures') or []) if new_name_card_paths is None else []:
            path, expected = fig.get('public_asset'), fig.get('public_asset_sha256')
            locator = fig.get('source_locator') or {}
            match = re.fullmatch(r'assets/paper-reviews/([a-z0-9][a-z0-9_-]*)/((?:figure|table|scheme|chart)-s?[1-9][0-9]*[a-z]?)\.(?:png|jpe?g|webp)', path or '')
            printed = re.sub(r'\W+', '-', str(locator.get('figure') or '').lower()).strip('-')
            role = locator.get('document_role')
            if (not match or match[1] != sid or printed != match[2] or role not in ('main', 'si')
                    or type(locator.get('page')) is not int or locator['page'] < 1):
                raise ValueError(f'figure locator differs: {rid}')
            fig_provenance = fig.get('provenance') or {}
            if fig_provenance.get('asset_sha256') != expected or not fig_provenance.get('render_tool'):
                raise ValueError(f'figure provenance missing: {rid}')
            if (role == 'si') != (path in si_proofs) or path in si_seen:
                raise ValueError('missing, duplicate or misapplied SI proof')
            if role == 'si' and figure_bibliography is None:
                raise ValueError('SI requires V1 bibliography')
            binding = dict(base_binding, locators={'document_role': role, 'page': locator['page'], 'id': match[2]},
                           crop={'asset_sha256': expected, 'render_tool': fig_provenance['render_tool']})
            if fig_provenance.get('source_pdf_sha256'):
                binding['locators']['source_sha256'] = fig_provenance['source_pdf_sha256']
            for key in ('render_dpi', 'page_size_pdf_points', 'crop_box_pdf_points', 'pixel_size'):
                if key in fig_provenance: binding['crop'][key] = fig_provenance[key]
            volume = 'SI' if role == 'si' else 'main'
            rights = {'status': 'user_directed_display', 'copyright_permission_verified': False,
                      'license_id': None, 'license_evidence': [], 'permission_status': 'permission_not_established',
                      'attribution': f'DOI {doi}, {locator["figure"]}, {volume} PDF page {locator["page"]}.',
                      'user_direction': {'record_id': direction_id, 'recorded_at': recorded_at,
                                         'scope': 'display_source_figures_for_source_extracted_papers',
                                         'paper_id': sid, 'doi': doi, 'asset_hash': expected, 'previous_delivery': []}}
            if figure_bibliography is not None:
                citation = bind_citation(source, figure_bibliography)
                if not citation or citation['doi'].casefold() != doi.casefold():
                    raise ValueError(f'V1 requires complete source-bound figure citation: {rid}')
                if role == 'si':
                    try:
                        origin = _si_origin(atlas, si_proofs[path], record, source,
                                            provenance['source_record_sha256'], side, fig, binding, citation)
                    except (KeyError, TypeError, IndexError, AttributeError, ValueError, OverflowError):
                        raise ValueError('invalid SI registration proof') from None
                    si_seen.add(path)
                rights['attribution'] = (
                    f'{citation["authors"]} ({citation["year"]}). {citation["title"]}. '
                    f'{citation["journal"]}. https://doi.org/{citation["doi"]}; '
                    f'{locator["figure"]}, {volume} PDF page {locator["page"]}.')
            # The shared record provenance is also used by main figures and artwork.
            figure_provenance = dict(provenance, si_origin=origin) if role == 'si' else provenance
            add(path, expected, 'source_figure', binding, figure_provenance, rights, 'source_extracted')
        art = meta.get('protocol_art') or {}
        operations = {o['id']: o for o in record.get('operations') or []}
        for item in (art.get('bindings') or []) if new_name_card_paths is None else []:
            opid = item.get('operation_id')
            if art.get('record_id') != rid or opid not in operations: raise ValueError(f'diagram operation differs: {rid}')
            path = item.get('asset_path')
            if path != f'assets/protocol/{rid}-{opid}.svg': raise ValueError(f'diagram path differs: {rid}')
            page_match = re.fullmatch(r'Main PDF p\.(\d+)', str(item.get('source_locator') or ''))
            locators = {'document_role': 'main', 'id': opid}
            if page_match: locators['page'] = int(page_match[1])
            if ac1:
                locators = physical(item)
                ac1_paths.add(path)
            add(path, item.get('asset_sha256'), 'generated_artwork', dict(base_binding, locators=locators), provenance,
                {'status': 'not_source_derived', 'attribution': 'NanoXtalSyn authored conceptual action diagram; no measured apparatus asserted.'})
        for eid in set((chemical_bindings.get(rid) or {}).values()):
            if not eid.startswith('name-card-'): continue
            entry = chemistry.get(eid)
            if not entry or entry.get('depictionKind') != 'formula' or entry.get('model3dPath'):
                raise ValueError(f'name card differs: {rid}')
            path = 'assets/chemical-registry/' + entry['svgPath']
            if new_name_card_paths is not None and path not in new_name_card_paths:continue
            add(path, entry['assetHashes']['svgPath'], 'generated_artwork', base_binding, provenance,
                {'status': 'not_source_derived', 'attribution': 'NanoXtalSyn authored chemical name card; no molecular connectivity asserted.'})

    if new_name_card_paths is not None and {p for p,h in candidates}!=new_name_card_paths:
        raise ValueError('Requested name card lacks a selected canonical chemical binding')
    if si_seen != set(si_proofs):
        raise ValueError('unconsumed SI proof')
    by_path, index = guard._build_asset_indexes(registry)
    added_assets = added_rules = 0
    for (path, asset_hash), (asset, raw) in sorted(candidates.items()):
        matches = [index.get((asset_hash, d['repo'], d['path']), []) for d in asset['delivery_paths']]
        if path in ac1_paths:
            for delivery in asset['delivery_paths']:
                prior = by_path.get((delivery['repo'], delivery['path']), [])
                if prior and _typed(prior) != _typed([asset]):
                    raise ValueError('Conflicting prior AC1 delivery')
        if path in si_seen:
            # Never merge a new SI claim into a historical main binding or
            # append a second delivery at an already occupied path.
            if len(raw) != si_proofs[path]['asset_bytes']:
                raise ValueError('SI byte count differs')
            if not guard._extracted_si_matches(asset, path):
                raise ValueError('SI origin rejected by release guard')
            for delivery in asset['delivery_paths']:
                prior = by_path.get((delivery['repo'], delivery['path']), [])
                if prior and _typed(prior) != _typed([asset]):
                    raise ValueError('conflicting prior SI delivery')
        if any(matches):
            if not all(len(m) == 1 and m[0] is matches[0][0] for m in matches):
                raise ValueError(f'ambiguous or incomplete prior delivery: {path}')
            existing = matches[0][0]
            for key in ('source_bindings', 'provenance_bindings'):
                for binding in asset[key]:
                    if binding not in existing.setdefault(key, []):
                        existing[key].append(copy.deepcopy(binding))
        else:
            registry['assets'].append(asset); added_assets += 1
        for delivery in asset['delivery_paths']:
            _, reason = guard._approved_rule(delivery['repo'], delivery['path'], policy)
            if reason == 'path_not_allowlisted':
                policy['path_rules'].append({'rule_id': 'simple-extracted-asset-' + digest((delivery['repo'] + ':' + delivery['path']).encode())[:16],
                                            'repo': delivery['repo'], 'path_glob': delivery['path'], 'content_class': 'site_asset',
                                            'decision': 'allow', 'review_status': 'approved', 'reviewer': reviewer,
                                            'requires_source_refs': True})
                added_rules += 1
            elif reason: raise ValueError(f'existing path rule blocks {delivery["path"]}: {reason}')
    assert len(registry['assets']) >= len(original_assets)
    binding_keys = ('source_bindings', 'provenance_bindings')
    for before, after in zip(original_assets, registry['assets']):
        assert {k: v for k, v in before.items() if k not in binding_keys} == {k: v for k, v in after.items() if k not in binding_keys}
        for key in binding_keys:
            assert after.get(key, [])[:len(before.get(key, []))] == before.get(key, [])
    assert policy['path_rules'][:len(original_rules)] == original_rules
    config = dict(policy, asset_rights_registry=registry)
    for (path, _), (asset, raw) in candidates.items():
        for delivery in asset['delivery_paths']:
            result = guard.history_project(delivery['repo'], delivery['path'], raw, config)
            if result.get('action') != 'allow' or result.get('content') != raw:
                raise ValueError(f'unchanged release guard rejects {delivery["path"]}: {result.get("reason")}')
    registry_bytes = serialized(registry_path, registry, guard=guard)
    policy['asset_rights_registry_sha256'] = digest(registry_bytes)
    policy_bytes = serialized(policy_path, policy)
    if apply:
        if registry_bytes != registry_path.read_bytes(): registry_path.write_bytes(registry_bytes)
        if policy_bytes != policy_path.read_bytes(): policy_path.write_bytes(policy_bytes)
    refs = {'recipe-atlas/static/' + path: [{'url': b['url']} for b in asset['source_bindings'] if b.get('url')]
            for (path, _), (asset, _) in candidates.items()}
    return {'records': len(set(record_ids)), 'assets_checked': len(candidates), 'new_assets': added_assets,
            'new_exact_path_rules': added_rules, 'asset_rights_registry_sha256': digest(registry_bytes),
            'source_refs_by_source_path': refs, 'applied': apply}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True); parser.add_argument('--record-id', action='append', required=True)
    parser.add_argument('--recorded-at', required=True); parser.add_argument('--direction-id', required=True)
    parser.add_argument('--reviewer', required=True); parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    guard_path = Path(args.repo) / 'tools/mattersyn-release/public_release_guard.py'
    spec = importlib.util.spec_from_file_location('batch_asset_guard', guard_path)
    guard = importlib.util.module_from_spec(spec); spec.loader.exec_module(guard)
    print(json.dumps(register(args.repo, args.record_id, args.recorded_at, args.direction_id, args.reviewer, guard, args.apply), indent=2))


if __name__ == '__main__':
    main()
