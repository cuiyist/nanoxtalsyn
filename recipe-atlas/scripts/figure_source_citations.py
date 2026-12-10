"""Attach already-public bibliography to figures without changing source records."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import unicodedata

DOI = re.compile(r'10\.\d{4,9}/[!-~]+', re.ASCII)
V1_BIBLIOGRAPHY_SHA256 = 'ce33ec84f93d61e52b14b76a1ae8db97b27ee40b163c296e9fccf9cab3d355e7'
EXACT_BIBLIOGRAPHY_SHA256 = '16d5537c4e2fe0286f9c40cd4a866858200f81da3f62094bd5a1f05b9fb0a376'
EXACT_DATES_SHA256 = 'df4f966c9ed72a6416479f038adc0e65754db56a28975bfcbff562d1c72f440e'
EXACT_ORIGIN_SHA256 = '899f2e792271c32a6d23824669deb2889081ece6b232d5d838742f0dde734d8d'


@lru_cache(maxsize=1)
def _figure_asset_guard():
    path = Path(__file__).resolve().parents[2]/'tools/mattersyn-release/public_release_guard.py'
    spec = importlib.util.spec_from_file_location('_figure_citation_rights_decoder',path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard


def _figure_assets(raw):
    """Use the same exact decoding as release verification for packed Source controls."""
    plain = json.loads(raw)
    if plain.get('schema_version') == 'nanoxtalsyn-asset-rights-field-pool/1':
        plain = _figure_asset_guard().decode_asset_rights_registry(raw)
    return plain['assets']


def clean(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def title_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', clean(value)).casefold() if c.isalnum())


def citation_fields(source):
    authors = source.get('authors')
    if isinstance(authors, list):
        authors = '; '.join(text for a in authors if (text := clean(a)))
    fields = {'authors': clean(authors), 'title': clean(source.get('title')),
              'journal': clean(source.get('journal')), 'year': str(source.get('year') or '').strip(),
              'doi': clean(source.get('doi'))}
    return fields if (all(fields.values()) and DOI.fullmatch(fields['doi']) and
                      re.fullmatch(r'(?:18|19|20|21)\d{2}', fields['year'])) else None


def published_bibliography(root):
    """Index only public bibliographic fields; never use a PDF or an extracted quote."""
    result = defaultdict(list)
    base = Path(root) / 'data'
    for file in sorted((base / 'paper-reviews').glob('*.json')):
        d = json.loads(file.read_bytes())
        if isinstance(d.get('paper'), dict) and (
                not d.get('doi') or not d['paper'].get('doi') or
                d['doi'].casefold() == d['paper']['doi'].casefold()):
            row = {**d['paper'], 'doi': d['paper'].get('doi') or d.get('doi')}
            if entry := citation_fields(row):
                result[entry['doi'].casefold()].append(entry)
    for file in sorted((base / 'simple-pipeline-batches').glob('*.json')):
        for row in json.loads(file.read_bytes()):
            if entry := citation_fields(row):
                result[entry['doi'].casefold()].append(entry)
    recovered = base / 'source-figure-bibliography-v1.json'
    if recovered.is_file():
        contents = recovered.read_bytes()
        if sha256(contents).hexdigest() != V1_BIBLIOGRAPHY_SHA256:
            raise ValueError('The V1 figure bibliographic citation list has changed without review')
        rows = json.loads(contents)
        if rows.get('schema') != 'nanoxtalsyn-source-figure-bibliography/1' or not isinstance(rows.get('entries'), list):
            raise ValueError('Invalid V1 figure bibliography')
        seen = set()
        for row in rows['entries']:
            cited = citation_fields(row)
            if not cited or set(cited) != set(row) or (doi := cited['doi'].casefold()) in seen:
                raise ValueError('Invalid or duplicate V1 figure bibliography entry')
            seen.add(doi)
            if not result[doi]:
                result[doi].append(cited)
    return result


def bind_citation(source, bibliography):
    explicit = citation_fields(source)
    if explicit:
        return explicit
    doi = clean(source.get('doi')).casefold()
    title = title_key(source.get('title'))
    year = str(source.get('year') or '').strip()
    if not DOI.fullmatch(doi) or not title:
        return None
    same = [entry for entry in bibliography.get(doi, [])
            if title_key(entry['title']) == title and (not year or entry['year'] == year)]
    if not same or len({title_key(x['journal']) for x in same}) != 1:
        return None
    return same[0]


def published_exact_crop_bibliography(root):
    atlas = Path(root)
    input_path = atlas / 'data/source-figure-exact-asset-bibliography-v1.json'
    if not input_path.is_file():
        return {}, {}, {}, {}
    raw = input_path.read_bytes()
    if sha256(raw).hexdigest() != EXACT_BIBLIOGRAPHY_SHA256:
        raise ValueError('Unreviewed exact-asset citation bibliography')
    data = json.loads(raw)
    if data.get('schema') != 'nanoxtalsyn-exact-asset-figure-bibliography/1' or not isinstance(data.get('entries'), list):
        raise ValueError('Invalid exact-asset citation bibliography')
    selected = {}
    for row in data['entries']:
        citation = citation_fields(row)
        if not citation or set(citation) != set(row) or (doi := citation['doi'].casefold()) in selected:
            raise ValueError('Invalid or duplicate exact-asset bibliography entry')
        selected[doi] = citation
    date_input = atlas / 'data/source-figure-exact-asset-dates-v1.json'
    audited_dates = {}
    if date_input.is_file():
        content = date_input.read_bytes()
        if sha256(content).hexdigest() != EXACT_DATES_SHA256:
            raise ValueError('Unreviewed exact-asset figure dates')
        dates = json.loads(content)
        if dates.get('schema') != 'nanoxtalsyn-exact-asset-figure-dates/1':
            raise ValueError('Invalid exact-asset figure dates')
        for row in dates['entries']:
            citation = citation_fields(row['citation'])
            local = row['matched_existing_year_values']
            official = row['official_publication_years']
            if (not citation or not local or not all(y=='None' or re.fullmatch(r'\d{4}',y) for y in local)
                    or citation['year'] not in official.values()
                    or (doi := citation['doi'].casefold()) in audited_dates):
                raise ValueError('Unbound or ambiguous publication year authority')
            audited_dates[doi] = (set(local), citation)
    origin_input = atlas / 'data/source-figure-exact-origin-v1.json'
    audited_origins = {}
    if origin_input.is_file():
        content = origin_input.read_bytes()
        if sha256(content).hexdigest() != EXACT_ORIGIN_SHA256:
            raise ValueError('Unreviewed exact-origin figure citations')
        origin = json.loads(content)
        if origin.get('schema') != 'nanoxtalsyn-exact-figure-origin-citation/1':
            raise ValueError('Invalid exact-origin citation list')
        for row in origin['entries']:
            cite = citation_fields(row['citation'])
            path, digest = row['path'], row['sha256']
            if (not cite or not path.startswith('assets/') or '..' in path.split('/') or
                not re.fullmatch(r'[a-f0-9]{64}',digest) or (path,digest) in audited_origins):
                raise ValueError('Unbound or ambiguous figure origin')
            audited_origins[(path,digest)] = cite
    policy_path = atlas.parent / 'publication/public-release-policy.json'
    registry_path = policy_path.with_name('asset-rights-registry.json')
    registry_bytes = registry_path.read_bytes()
    if json.loads(policy_path.read_bytes())['asset_rights_registry_sha256'] != sha256(registry_bytes).hexdigest():
        raise ValueError('Cannot check exact figure crop DOI against unmatched rights registry')
    assets = defaultdict(set)
    needed = selected.keys() | audited_dates.keys() | {v['doi'].casefold() for v in audited_origins.values()}
    for r in _figure_assets(registry_bytes):
        if r.get('classification') != 'source_figure':
            continue
        dois = {clean(x.get('doi')).casefold() for x in r.get('source_bindings', []) if x.get('doi')}
        if not dois.intersection(needed):
            continue
        for v in r.get('delivery_paths', []):
            if v.get('repo') == 'mattersyn-site':
                assets[(v['path'], r['asset_hash'])].update(dois)
    return assets, selected, audited_dates, audited_origins


def exact_crop_citation(source, fig, assets, selected, audited_dates=None):
    path = fig.get('public_asset') or fig.get('asset')
    checksum = fig.get('public_asset_sha256') or fig.get('asset_sha256')
    doi = clean(source.get('doi')).casefold()
    if not path or not checksum or assets.get((path, checksum)) != {doi}:
        return None
    if not title_key(source.get('title')):
        return None
    current_year = str(source.get('year'))
    if found := selected.get(doi):
        if current_year == found['year']:
            return found
    if approved := (audited_dates or {}).get(doi):
        if current_year in approved[0]:
            return approved[1]
    return None


def exact_origin_citation(fig, assets, approved):
    candidate = (fig.get('public_asset') or fig.get('asset'),
                 fig.get('public_asset_sha256') or fig.get('asset_sha256'))
    selected = approved.get(candidate)
    return selected if selected and assets.get(candidate) == {selected['doi'].casefold()} else None


def legacy_figure_citations(root, bibliography, exact_bibliography, audited_dates):
    """Recover missing credit for previously published review assets without rewriting reviews."""
    atlas = Path(root)
    dist = atlas / 'dist/data'
    reviews = [p for folder in ('paper-reviews', 'recipe-figures')
               for p in sorted((dist / folder).glob('*.json'))]
    if not reviews:
        return {}
    policy = atlas.parent / 'publication/public-release-policy.json'
    raw = policy.with_name('asset-rights-registry.json').read_bytes()
    if json.loads(policy.read_bytes())['asset_rights_registry_sha256'] != sha256(raw).hexdigest():
        raise ValueError('Legacy figure citation lookup requires the exact asset rights inventory')
    sources = defaultdict(set)
    for row in _figure_assets(raw):
        if row['classification'] == 'source_figure':
            dois = {clean(x.get('doi')).casefold() for x in row['source_bindings'] if x.get('doi')}
            for delivery in row['delivery_paths']:
                if delivery['repo'] == 'mattersyn-site':
                    sources[(delivery['path'], row['asset_hash'])].update(dois)
    credits = {}
    for p in reviews:
        review = json.loads(p.read_bytes())
        paper = review.get('paper') or {}
        doi = clean(paper.get('doi') or review.get('doi')).casefold()
        explicit = [d for d in (paper.get('doi'), review.get('doi')) if d]
        if (not DOI.fullmatch(doi) or any(clean(d).casefold() != doi for d in explicit) or
                citation_fields({**paper, 'doi': doi})):
            continue
        year = str(paper.get('year') or review.get('year') or '').strip()
        audited = audited_dates.get(doi)
        candidates = list(bibliography.get(doi, []))
        if doi in exact_bibliography:
            candidates.append(exact_bibliography[doi])
        if audited:
            candidates.append(audited[1])
        compatible = {(title_key(x['title']), title_key(x['journal']), x['year']): x for x in candidates
                      if x['doi'].casefold() == doi and
                      (not year or x['year'] == year or (audited and year in audited[0] and x == audited[1]))}
        if len(compatible) != 1:
            continue
        cite, = compatible.values()
        assets = [x for kind in ('figures','tables','schemes','equations','source_notes','simulation_inventory')
                  for x in (review.get(kind) or []) if isinstance(x, dict)]
        assets.extend(a for s in review.get('reader_sections', []) for item in s.get('items', [])
                      for a in item.get('original_assets', []))
        for fig in assets:
            if fig.get('display_kind') == 'source_link':
                continue
            path = fig.get('public_asset')
            digest = fig.get('public_asset_sha256') or fig.get('display_asset_sha256') or fig.get('sha256')
            locator = fig.get('source_locator')
            declared = (fig.get('source_doi'), fig.get('doi'), locator.get('doi') if isinstance(locator, dict) else '')
            if sources.get((path, digest)) != {doi} or any(clean(d).casefold() != doi for d in declared if d):
                continue
            key = path + ':' + digest
            if key in credits and credits[key] != cite:
                raise ValueError('Conflicting bibliography for one exact legacy figure')
            credits[key] = cite
    return dict(sorted(credits.items()))


def attach_figure_citations(view, records, bibliography, exact_assets=None, exact_bibliography=None,
                            exact_dates=None, exact_origins=None):
    out = dict(view['records'])
    for rid, presentation in view['records'].items():
        r = records[rid]
        sources = defaultdict(list)
        for source in r.get('sources', []):
            sources[source.get('id')].append(source)
        primary = (r.get('lineage') or {}).get('source_group')
        citations = {}
        exact_citations = {}
        for fig in presentation.get('figures', []):
            if not (fig.get('asset') or fig.get('public_asset')):
                continue
            sid = fig.get('source_id') or primary
            bound = sources.get(sid, [])
            if sid and len(bound) == 1 and sid not in citations and (
                    entry := bind_citation(bound[0], bibliography)):
                citations[sid] = entry
            elif sid and sid not in citations:
                entry = (exact_crop_citation(bound[0],fig,exact_assets or {},exact_bibliography or {},exact_dates)
                         if len(bound)==1 else None)
                if not entry:
                    entry=exact_origin_citation(fig,exact_assets or {},exact_origins or {})
                if not entry:
                    continue
                path = fig.get('public_asset') or fig.get('asset')
                checksum = fig.get('public_asset_sha256') or fig.get('asset_sha256')
                exact_citations.setdefault(sid, {})[path+':'+checksum] = entry
        if citations or exact_citations:
            out[rid] = {**presentation}
        if citations:
            out[rid]['figure_citations'] = citations
        if exact_citations:
            out[rid]['figure_citations_by_exact_asset'] = exact_citations
    return {**view, 'records': out}


def reader_figure_citation_parts(view):
    """Put display-only credit in small sidecars; do not churn existing Reader payloads."""
    parts = defaultdict(dict)
    for rid, presentation in sorted(view['records'].items()):
        detail = {key:presentation[key] for key in ('figure_citations', 'figure_citations_by_exact_asset')
                  if presentation.get(key)}
        if not detail:
            continue
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', rid):
            raise ValueError('Unsafe Reader figure citation id')
        parts[rid[:2].lower()][rid] = detail
    return {prefix: {'schema':'nanoxtalsyn-reader-figure-citations/1','records':records}
            for prefix,records in sorted(parts.items())}
