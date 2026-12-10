"""A compact reader catalogue, backed by the unchanged scientific records."""
import re
from source_coverage import collection_metrics_html


_RELEASE_ROOT = 'https://github.com/cuiyist/nanoxtalsyn-site/releases/download/'
_DOWNLOADS = ('synthesis-records.zip', 'reader-presentation.zip', 'recipe-structure-pairs-and-training-exports.zip')


def release_download_urls(report):
    proof = report.get('pages_downloads')
    if proof is None:
        return None
    if (not isinstance(proof, dict) or proof.get('schema')!='nanoxtalsyn-pages-downloads/1' or
            not re.fullmatch(r'[a-f0-9]{40}',proof.get('source_commit','')) or
            proof.get('tag')!='data-'+proof['source_commit'] or set(proof.get('assets', {}))!=set(_DOWNLOADS)):
        raise ValueError('Unbound NanoXtalSyn download release manifest')
    for name in _DOWNLOADS:
        row = proof['assets'][name]
        url = _RELEASE_ROOT+proof['tag']+'/'+name
        if (row.get('url')!=url or not re.fullmatch(r'[a-f0-9]{64}',row.get('sha256','')) or
                type(row.get('bytes')) is not int or not 0<row['bytes']<2**31):
            raise ValueError('Unbound NanoXtalSyn download attachment')
    return {name:proof['assets'][name]['url'] for name in _DOWNLOADS}


def _outcome_text(value):
    if not isinstance(value, dict):
        return str(value)
    shown = value.get('value')
    if shown is None:
        shown = str(value.get('minimum') if value.get('minimum') is not None else '—') + '–' + str(value.get('maximum') if value.get('maximum') is not None else '—')
    return str(shown) + ((' ' + str(value['unit'])) if value.get('unit') else '')


def structure_coverage_html(report, esc, pair_rows=()):
    if 'reader_collection' not in report:
        return '<section class="record-section"><h2>Synthesis recipe–structure pairs</h2><p>Pair coverage has not been generated for this build. Unavailable counts are not zero.</p></section>'
    collection = report['reader_collection']
    result = '<section class="record-section" id="pairs"><h2>Synthesis recipe–structure pairs</h2>'
    result += '<p>Each row links a recipe or supporting procedure to its product information. Source-reviewed recipe/sample rows retain their established count; additional source-linked records contribute one row each. Several measurements enrich the same row. Missing fields remain blank.</p>'
    result += '<p class="pair-footnote"><strong>Information coverage.</strong> (a) ' + str(collection['more_comprehensive_pairs']) + ' pairs have a more comprehensive description: source-backed quantified synthesis inputs, ordered operations with temperature and duration, sample-linked phase, morphology and dimensions, and a reference unit cell. (b) ' + str(collection['partial_pairs']) + ' pairs have one or more of those categories not documented in the linked record. Each row lists its documentation gaps; this is not a claim that the original paper lacks the information. A reference cell is independently sourced and does not establish the measured atomic structure of the product. These categories do not imply a complete laboratory SOP.</p>'
    result += '<p class="pair-footnote">The exact count is of documented recipe/sample pairs. Cross-paper physical-sample deduplication is not complete; these are not necessarily independent batches. Missing source details and conflicting statements remain visible in each record.</p>'
    release = release_download_urls(report)
    pair_download = release[_DOWNLOADS[2]] if release else 'data/reader-collection.json'
    result += '<a class="data-download" href="'+esc(pair_download)+'">Download all counted pairs and source locators ↓</a> · <a class="data-download" href="'+esc(pair_download)+'">Download documentation coverage ↓</a>'
    result += '<details class="pair-row-browser"><summary>Browse all ' + str(collection['synthesis_structure_pairs']) + ' pairs</summary><div class="table-scroll"><table class="reagent-table"><thead><tr><th>Source and recipe</th><th>Product</th><th>Structural outcome</th><th>Documentation</th></tr></thead><tbody>'
    for row in pair_rows:
        facts = [f['kind'].replace('_', ' ') + ': ' + _outcome_text(f['value']) + (' (' + f['value'].get('status', '').replace('_', ' ') + ')' if f['value'].get('status') not in (None, 'reported') else '') for f in row.get('product_structure_fields', [])]
        facts += [m['property'].replace('_', ' ') + ': ' + _outcome_text(m['value']) + (' (' + m['value'].get('status', '').replace('_', ' ') + ')' if m['value'].get('status') not in (None, 'reported') else '') for m in row.get('structural_measurements', [])]
        documentation = row['documentation']
        gaps = ', '.join(k.replace('_', ' ') for k in documentation['missing_categories'])
        result += '<tr><td><a href="' + esc(row['record_page_path']) + '">' + esc(row['title']) + '</a><small>' + esc(str(row.get('year') or '')) + ' · ' + esc(row['source_group']) + '</small></td><td>' + esc(row.get('source_sample_label') or row['sample_id']) + '<small>' + esc(row.get('composition', {}).get('value') or ('' if row.get('display_pair_basis') == 'one_record' else 'Composition unspecified')) + '</small></td><td>' + esc('; '.join(facts)) + '</td><td>' + ('More comprehensive' if documentation['category'] == 'more_comprehensive' else 'Partial') + ('<small>Missing coverage: ' + esc(gaps) + '</small>' if gaps else '') + '</td></tr>'
    return result + '</tbody></table></div></details></section>'


def silver_catalog_html(catalog_url=None):
    """Only the release builder may enable an admitted, public-only silver manifest."""
    if catalog_url not in (None, 'data/silver-reader-catalog.json'):
        raise ValueError('Unexpected silver Reader manifest path')
    data_url = ' data-catalog-url="' + catalog_url + '"' if catalog_url else ''
    return '<section id="silver-catalog" class="record-section silver-reader" data-hide-empty="true"' + data_url + ' hidden></section>'


def record_download_html(report):
    release = release_download_urls(report)
    if release:
        return '<a href="'+release[_DOWNLOADS[0]]+'"><strong>All synthesis and evidence records ↓</strong><span>ZIP of verified JSONL parts and SHA-256 manifest</span></a>'
    export = report.get('record_export')
    if not export or [p['path'] for p in export['parts']] == ['records.jsonl']:
        return '<a href="data/records.jsonl" download><strong>All synthesis and evidence records ↓</strong><span>Canonical JSONL, including experimental series</span></a>'
    links = ' · '.join('<a href="data/' + p['path'] + '" download>Part ' + str(i) + ' (' + str(p['record_count']) + ' records)</a>' for i, p in enumerate(export['parts'], 1))
    return '<div><a id="record-export-download" href="data/records-manifest.json"><strong>All synthesis and evidence records ↓</strong><span>Complete JSONL · ' + str(export['record_count']) + ' records · assembled from verified parts</span></a><p id="record-export-status" role="status" aria-live="polite"></p><details><summary>Individual parts and checksums</summary><p>' + links + '</p><p><a href="data/records-manifest.json" download>Ordered manifest and SHA-256 checksums</a>. Concatenate every part in listed order to reproduce the full records.jsonl. No records are omitted.</p></details></div>'


def render(report, manifest, head, header, esc, human, pair_rows=(), silver_catalog_url=None):
    collection = report['reader_collection']
    release = release_download_urls(report)
    page_head = head('Synthesis records').replace('</head>', '<link rel="stylesheet" href="silver-reader.css?v=1"></head>')
    s = page_head + '<body>' + header() + '<main class="dataset-main"><div class="dataset-heading"><span class="eyebrow">MATERIALS SYNTHESIS DATASET</span><h1>Synthesis records</h1><p>Source-linked recipes, product structures and measured properties.</p></div>'
    s += collection_metrics_html(collection, 'dataset-summary reader-collection-summary')
    s += '<p class="coverage-note">Material families are distinct directly synthesized material systems. Component-only pages point to the same records and add no families or pairs. The catalogue below contains published records with their individual source scopes.</p>'
    s += structure_coverage_html(report, esc, pair_rows)
    s += '<section class="record-section"><h2>Explore synthesis and evidence records</h2><p>Recipes, experimental series, supporting procedures and observations share one catalogue. Available product and structural fields are shown in each linked record.</p><div class="dataset-filters"><label>Search<input id="record-search" type="search" placeholder="Material, paper or method"></label><label>Material system<select id="family-filter"><option value="">All materials</option>'
    formulas = sorted({r['formula'] for r in manifest['records'] if r['record_type'] != 'procedure'})
    s += ''.join('<option>' + esc(f) + '</option>' for f in formulas)
    s += '</select></label><label>Record type<select id="type-filter"><option value="recipes">Recipes and experimental series</option><option value="pairs">Records with structure pairs</option><option value="procedure">Supporting procedures</option><option value="observation">Contextual observations</option><option value="all">All records</option></select></label></div><p id="record-count" class="record-count" aria-live="polite"></p><div id="catalog-results" class="record-list"></div><div class="catalog-pagination"><button id="page-prev" type="button">← Previous</button><span id="page-label"></span><button id="page-next" type="button">Next →</button></div></section>'
    s += silver_catalog_html(silver_catalog_url)
    pair_download = release[_DOWNLOADS[2]] if release else 'data/reader-collection.json'
    presentation_archive = ('<a href="'+esc(release[_DOWNLOADS[1]])+'"><strong>Reader presentation ↓</strong><span>Complete display data and evidence links</span></a>') if release else ''
    s += '<section id="exports" class="record-section"><h2>Dataset downloads</h2><div class="export-grid"><a href="'+esc(pair_download)+'" download><strong>Recipe–structure pairs ↓</strong><span>Product descriptors, recipe links and evidence</span></a>' + record_download_html(report) + presentation_archive + '<a href="data/record.schema.json" download><strong>Record schema ↓</strong><span>Quantities, sample identities and missing information</span></a><a href="data/dataset-manifest.json" download><strong>Dataset manifest ↓</strong><span>Versions, sources and record identifiers</span></a></div>'
    s += '<details><summary>Provenance and reuse</summary><p>Literature records are not independent laboratory reproductions. Supporting procedures and contextual observations remain linked to their sources. An illustrative morphology or a bulk reference cell does not become a measured product label. Machine-readable task eligibility is retained in the downloads.</p><p>The 100 selected PbS experimental rows are incorporated in this catalogue: 95 optical outcomes and five flagged failures. They come from Voznyy et al. (2019), <a href="https://doi.org/10.1021/acsnano.9b03864.s002">official dataset</a>, under <a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a>. Changes comprise named columns and units, row IDs, selected subset, derived cohort labels and null continuous targets for failure placeholders. Attribution and noncommercial restrictions accompany the exports. These rows do not supply particle structures. Article and figure rights remain separate.</p></details></section></main><script type="module" src="dataset-app.mjs?v=0.41.6"></script><script type="module" src="silver-reader-boot.mjs?v=2"></script></body></html>'
    return s if release else s.replace('</body>', '<script type="module" src="record-export-boot.mjs?v=1"></script></body>')
