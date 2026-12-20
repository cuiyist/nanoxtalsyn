"""N6: scan every allowlisted published text body; import/default invocation inert.

Candidate mode reads the existing CI build only. Published mode fetches every
selected public URL anonymously, verifies the approved bytes, and classifies the
actual response. Bodies are never saved. Existing release checks are unchanged.
"""
import argparse
import base64
import collections
from concurrent.futures import ThreadPoolExecutor
import datetime
import email.utils
import functools
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

NEW_BASE = 'https://cuiyist.github.io/nanoxtalsyn-site/'
AS_OF = '2026-11-09'
CATEGORIES = ('N4_identifiers', 'record_bytes', 'dated_history', 'anything_else')
TEXT_KINDS = {**dict.fromkeys(('.html', '.htm'), 'page'),
              **dict.fromkeys(('.js', '.mjs', '.cjs'), 'script'), '.css': 'style', '.svg': 'svg',
              **dict.fromkeys(('.json', '.jsonl', '.ndjson', '.csv', '.tsv', '.xml', '.map', '.xyz', '.sdf', '.mol', '.mol2', '.pdb', '.cif', '.cml', '.smi', '.smiles', '.yaml', '.yml', '.toml', '.ini', '.dat'), 'data'),
              **dict.fromkeys(('.md', '.txt', '.rst'), 'document')}
BINARY = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.ico', '.woff', '.woff2', '.ttf', '.otf', '.pdf', '.zip', '.gz', '.bz2', '.xz', '.7z', '.mp4', '.webm', '.mp3', '.wav', '.wasm', '.npy', '.npz'}
OLD = re.compile('mattersyn', re.I)
OLD_REPO_URL = re.compile(r'(?:https?://(?:github\.com/|api\.github\.com/repos/|raw\.githubusercontent\.com/)|git@github\.com:)cuiyist/mattersyn(?:-site|2)?(?:\.git)?(?=[/?#\s\"\'<>]|$)|https?://cuiyist\.github\.io/mattersyn-site(?=[/?#\s\"\'<>]|$)', re.I)
URL = re.compile(r'https?://[^\s\"\'<>]+')


PACKED_MARKER = b'id="record-sections-data"'
PACKED_HTML = re.compile(br'<script type="application/octet-stream" id="record-sections-data" '
                         br'data-record="([a-z0-9][a-z0-9._-]+)" data-sha256="([a-f0-9]{64})" '
                         br'data-length="([1-9][0-9]{0,5})">([A-Za-z0-9+/=]+)</script>')
MAX_PACKED_RECORD_SECTION = 750_000
PACKED_PAIR_MARKER = b'data-compact-pair-table='
PACKED_PAIR_ANCHOR = b'<details class="pair-row-browser">'
PACKED_PAIR_LOADER = b'<script type="module" src="compact-dataset-table.mjs?v=1"></script>'
PACKED_PAIR_SIZE = 3_100_000
PACKED_PAIR_HTML = re.compile(br'<tbody data-compact-pair-table="1" data-length="([1-9][0-9]{0,6})" '
    br'data-count="([1-9][0-9]{0,4})" data-sha256="([a-f0-9]{64})"><tr><td colspan="4"><span role="status"></span>'
    br'<noscript>The inline pair table needs JavaScript\. <a href="(https://github\.com/cuiyist/nanoxtalsyn-site/releases/'
    br'download/data-[a-f0-9]{40}/recipe-structure-pairs-and-training-exports\.zip)">Download the complete synthesis pairs and source links</a>\.'
    br'</noscript><script type="application/octet-stream">([A-Za-z0-9+/]+={0,2})</script></td></tr>(?=</tbody>)')
INVENTORY_MARK = b'data-compact-inventory-table='
INVENTORY_LOAD = b'<script type="module" src="compact-inventory-tables.mjs?v=1"></script>'
INVENTORY_ANCHORS = (b'<h2>Published material systems</h2>', b'<h2>Contributing papers</h2>')
INVENTORY_BOUNDS = (200_000, 1_600_000)
INVENTORY_FRAME = re.compile(br'<tbody data-compact-inventory-table="([01])" data-length="([1-9][0-9]{0,6})" '
    br'data-count="([1-9][0-9]{0,4})" data-sha256="([a-f0-9]{64})"><tr><td colspan="([47])"><span role="status"></span>'
    br'<noscript>The inline list needs JavaScript\. <a href="data/inventory-summary\.json">Open the complete inventory JSON</a>\.'
    br'</noscript><script type="application/octet-stream">([A-Za-z0-9+/]+={0,2})</script></td></tr></tbody>')
FIGURE_STRIPE_HEADER = b'// Fixed scoped figure router: same routes, compact digest stripe.\nconst groups='
FIGURE_STRIPE_SEPARATOR = b';\nconst stripe='
FIGURE_STRIPE_TRAILER_BYTES = 670
FIGURE_STRIPE_TRAILER_SHA = '1f5c7c766feee7299f55edb383bd952ed2a01d9dde80d6affc8ad2808d69b412'
FIGURE_AVIF_STRIPE_HEADER = b'// Fixed scoped figure router: mixed codecs, compact digest stripe.\nconst groups='
FIGURE_AVIF_STRIPE_TRAILER_BYTES = 691
FIGURE_AVIF_STRIPE_TRAILER_SHA = '1ea90c722257605a457ff6f6be0b37ff44565dae3f9e467bc95c3fecc854087f'
FIGURE_THREE_STRIPE_HEADER = b'// Fixed scoped figure router: three hosts, compact digest stripe.\nconst groups='
FIGURE_THREE_STRIPE_TRAILER_BYTES = 712
FIGURE_THREE_STRIPE_TRAILER_SHA = 'cb85b349804d0ca042e211997e8474cad6665e0ad4eccef8ada31e8e3c1f0864'
FIGURE_COPY_HEADER = b'// Fixed scoped figure router: exact copies, compact digest stripe.\nconst groups='
FIGURE_COPY_PATH = re.compile(r'assets/(?:chen2018ami|murray1993-figures|nak2017-figures|selected-evidence|paper-figures)/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.png',re.ASCII)
FIGURE_STRIPE_PATH = re.compile(r'assets/(?:paper-reviews|figures|source-figures)/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*'
                                r'[A-Za-z0-9_-][A-Za-z0-9._-]*\.(?:png|jpe?g|webp|svg)\Z',re.I|re.ASCII)
PACKED_READER_SCHEMA = 'nanoxtalsyn-reader-json-transport/1'
PACKED_INTERNAL_SCHEMA = 'nanoxtalsyn-internal-index-transport/1'
PACKED_INTERNAL_BUCKET_PATH = re.compile(r'data/reader/records/_shared-blocks-([a-f0-9])\.json\Z',re.ASCII)
PACKED_INTERNAL_MODEL_PATH = re.compile(r'assets/chemical-registry/models/[a-z0-9][a-z0-9_.-]*\.json\Z',re.ASCII)
PACKED_INTERNAL_PROTOCOL_PATH = re.compile(r'data/protocol-art-bindings/([A-Za-z0-9][A-Za-z0-9_.-]*)\.json\Z',re.ASCII)
PACKED_INTERNAL_LIMITS = {
    'assets/chemical-registry/registry.json':(15_000_000,'entries',list),
    'assets/chemical-registry/bindings.json':(13_000_000,'recordBindings',dict),
    'assets/chemical-registry/solution-components.json':(6_000_000,'contexts',list),
    'assets/chemical-registry/reader-3d-reference-overrides.json':(6_000_000,'entries',dict),
    'assets/chemical-registry/product-contexts.json':(4_000_000,'recordContexts',dict),
    'assets/crystal-references/registry.json':(3_000_000,'entries',list),
    'assets/crystal-references/models/pbse-illustrative-block.json':(3_000_000,'atoms',list),
    'data/library-index.json':(7_000_000,'papers',list),
    'data/reader-morphology-interpretations.json':(3_500_000,'entries',dict),
}
PACKED_READER_PATH = re.compile(r'data/(?:reader/(?:(?:records|chemicals)/[A-Za-z0-9][A-Za-z0-9._-]*|figure-citations/[a-z0-9][a-z0-9._-]?)|papers/paper-[a-f0-9]+)\.json\Z')
MAX_PACKED_READER_JSON = 1_000_000


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def pin(path):
    raw = Path(path).read_bytes()
    return {'path': str(path), 'bytes': len(raw), 'sha256': digest(raw)}


def canonical(value):
    need(isinstance(value, str) and value and '\\' not in value and '\0' not in value
         and not PurePosixPath(value).is_absolute() and all(p not in {'', '.', '..'} for p in value.split('/')), 'Canonical manifest path required')
    return value


def inventory(root, manifest, phase):
    if phase == 'candidate':
        need(manifest.get('schema') == 'mattersyn-unapproved-build-candidate/1', 'Existing candidate manifest required')
    else:
        need(manifest.get('schema_version') == 'mattersyn-public-release-allowlist/1'
             and manifest.get('repo') == 'mattersyn-site', 'Exact normal Site allowlist required')
    rows = manifest.get('files'); need(isinstance(rows, list), 'Manifest files required')
    selected, excluded, seen = [], collections.Counter(), set()
    for row in rows:
        relative = canonical(row['path']); need(relative not in seen, 'Duplicate manifest path'); seen.add(relative)
        need(type(row.get('bytes')) is int and row['bytes'] >= 0 and re.fullmatch('[a-f0-9]{64}', str(row.get('sha256', ''))), 'Exact manifest bytes/SHA required')
        if phase == 'published':
            need(row.get('decision') == 'allow' and row.get('review_status') == 'approved', 'Every selected Site row must retain normal approval')
        file = root / relative
        need(file.resolve().is_relative_to(root.resolve()) and file.is_file() and not file.is_symlink(), 'Manifest leaf missing/unsafe in existing preview')
        suffix = file.suffix.lower(); kind = TEXT_KINDS.get(suffix)
        if kind is None and suffix not in BINARY:
            with file.open('rb') as stream:
                prefix = stream.read(4096)
            try:
                prefix.decode('utf8'); kind = 'other_text' if b'\0' not in prefix else None
            except UnicodeDecodeError:
                pass
        if kind is None:
            excluded[suffix or '[no suffix]'] += 1
        else:
            selected.append({**row, 'kind': kind})
    return selected, dict(excluded), len(rows)


def record_pins(blueprint):
    need(blueprint.get('schema') == 'mattersyn-build-input-blueprint/1', 'Normal Source blueprint required')
    prefix = 'recipe-atlas/data/records/'
    return {'data/records/' + row['path'][len(prefix):]: row for row in blueprint.get('input_files', [])
            if row.get('path', '').startswith(prefix) and row['path'].endswith('.json')}


def dated_spans(relative, text, identifiers):
    """Only pre-Nov9 date fields with exact pinned LF section bytes qualify."""
    if not relative.endswith('.md'):
        return []
    lines = text.splitlines(keepends=True); positions = []; offset = 0
    for line in lines:
        positions.append(offset); offset += len(line)
    headings = [(i, len(match[1]), match[2]) for i, line in enumerate(lines) if (match := re.match(r'^(#{1,6})\s+(.*)', line))]
    approved = {(row['date'], row['section_LF_sha256']) for row in identifiers.get('dated_history_sections', [])
                if row['path'] == relative and row['date'] < AS_OF}
    spans = []
    for index, (line, level, title) in enumerate(headings):
        dates = re.findall(r'\b(20\d{2}-\d{2}-\d{2})\b', title)
        if len(dates) != 1:
            continue
        try:
            date = datetime.date.fromisoformat(dates[0]).isoformat()
        except ValueError:
            continue
        end = next((other for other, depth, _ in headings[index + 1:] if depth <= level), len(lines))
        section = ''.join(lines[line:end]); section_hash = digest(section.replace('\r\n', '\n').replace('\r', '\n').encode())
        if (date, section_hash) in approved:
            spans.append((positions[line], positions[end] if end < len(positions) else len(text), {'date': date, 'section_LF_sha256': section_hash}))
    return spans


def technical_tokens(identifiers, published_paths):
    exact = set(identifiers.get('schema_tokens', [])) | set(identifiers.get('env_tokens', [])) | set(identifiers.get('global_tokens', [])) | set(identifiers.get('technical_folder_tokens', [])) | set(identifiers.get('schema_URIs', [])) | set(identifiers.get('internal_marker_tokens', []))
    for path in published_paths:
        if OLD.search(path):
            exact.add(path)
            if OLD.search(PurePosixPath(path).name):
                exact.add(PurePosixPath(path).name)
    return tuple(sorted(exact, key=len, reverse=True))


def token_spans(relative, text, identifiers, exact):
    spans = []
    for token in sorted(exact, key=len, reverse=True):
        need(isinstance(token, str) and token.casefold() != 'mattersyn' and OLD.search(token), 'No bare-brand N4 exemption')
        if token not in text: continue  # A missing literal cannot satisfy its exact-token regex.
        tail = (r'(?![A-Za-z0-9_./:-])' if token in identifiers.get('internal_marker_tokens', []) else
                r'(?![A-Za-z0-9_.-])' if token in identifiers.get('technical_folder_tokens', []) else r'(?![A-Za-z0-9_./-])')
        spans.extend((m.start(), m.end(), 'exact_technical_token') for m in re.finditer(r'(?<![A-Za-z0-9_])' + re.escape(token) + tail, text))
    for prefix in identifiers.get('artifact_prefixes', []):
        spans.extend((m.start(), m.end(), 'artifact_name') for m in re.finditer(re.escape(prefix) + r'[A-Za-z0-9_.$/{\}-]*', text))
    labels = '|'.join(re.escape(x) for x in identifiers.get('repo_labels', []))
    patterns = [r'[\"\'](?:repo|repo_kind|repo_label|repository_label)[\"\']\s*:\s*[\"\'](?P<label>' + labels + r')[\"\']',
                r'\brepo(?:_kind|_label)?\s*(?:==|!=)\s*[\"\'](?P<label>' + labels + r')[\"\']',
                r'--repo\s+(?P<label>' + labels + r')(?=[\s\"\']|$)']
    if relative.startswith('tools/mattersyn-release/') and relative.endswith('.py'):
        patterns.append(r'[\"\'](?P<label>' + labels + r')[\"\']')
    if relative.startswith('.release-control/'):
        patterns.append(r'[\"\'](?P<label>' + labels + r')[\"\']\s*:')
    for pattern in patterns:
        spans.extend((m.start('label'), m.end('label'), 'policy_repo_label') for m in re.finditer(pattern, text))
    return spans


EXPORT_TASKS = {'precursor_selection', 'partial_protocol', 'size_conditioned_recipe', 'exact_structure_recipe', 'success_prediction', 'optical_outcome'}


def semantic_digest(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode())


def record_loader(root, records, manifest):
    """Reuse existing preview bytes in RAM, requiring BOTH Source and Site pins."""
    @functools.lru_cache(maxsize=None)
    def load(record_id):
        relative = 'data/records/' + record_id + '.json'
        canonical(relative)
        source = records.get(relative); approved = manifest.get(relative)
        need(source and approved and (source['bytes'], source['sha256']) == (approved['bytes'], approved['sha256']), 'Aggregate record Source/Site pin differs')
        raw = (root / relative).read_bytes()
        need((len(raw), digest(raw)) == (source['bytes'], source['sha256']), 'Aggregate record reference byte pin differs')
        value = json.loads(raw)
        need(value.get('record_id') == record_id, 'Aggregate record ID differs')
        return value, source
    return load


def record_export_spans(relative, text, load_record):
    """Exact exported record objects/fields, never a path-only JSON exemption.

    build_dataset writes records.jsonl as unchanged record objects; the six
    task exports carry record_id plus the canonical semantic record SHA. Only
    literal string VALUES copied from that pinned record may qualify there.
    """
    task = PurePosixPath(relative).stem
    full = relative == 'data/records.jsonl' or re.fullmatch(r'data/records\.part[0-9]{4,}\.jsonl', relative) is not None
    training = relative == 'data/exports/' + task + '.jsonl' and task in EXPORT_TASKS
    if load_record is None or not (full or training):
        return []
    spans = []; offset = 0
    for line in text.splitlines(keepends=True):
        if OLD.search(line):
            row = json.loads(line); rid = row.get('record_id')
            need(isinstance(rid, str), 'Record export provenance ID missing')
            original, source = load_record(rid)
            proof = {'record_id': rid, 'Source_record_sha256': source['sha256']}
            if full:
                need(row == original, 'Full record JSONL differs from pinned canonical record')
                spans.append((offset, offset + len(line), {**proof, 'basis': 'exact_record_object_in_JSONL'}))
            else:
                need(row.get('task') == task and row.get('record_sha256') == semantic_digest(original)
                     and set(row) <= {'record_id', 'task', 'input', 'output', 'provenance', 'group_id', 'split', 'record_sha256'}, 'Training export record/task/digest shape differs')
                leaves = {}
                def visit(value, pointer=''):
                    if isinstance(value, str) and OLD.search(value): leaves.setdefault(value, pointer)
                    elif isinstance(value, dict):
                        for key, child in value.items(): visit(child, pointer + '/' + str(key).replace('~', '~0').replace('/', '~1'))
                    elif isinstance(value, list):
                        for i, child in enumerate(value): visit(child, pointer + '/' + str(i))
                visit(original)
                for match in re.finditer(r'"(?:\\.|[^"\\])*"', line):
                    # A JSON key is never a copied record value.
                    if re.compile(r'\s*:').match(line, match.end()): continue
                    value = json.loads(match[0])
                    if value in leaves:
                        spans.append((offset + match.start(), offset + match.end(), {**proof, 'basis': 'exact_copied_record_string_field', 'Source_field': leaves[value]}))
        offset += len(line)
    return spans


def classify(relative,raw,records,identifiers,exact_tokens,load_record=None):
    text=raw.decode('utf-8-sig');matches=list(OLD.finditer(text))
    if not matches:return collections.Counter(),[]
    expected=records.get(relative)
    record_exact=expected is not None and(len(raw),digest(raw))==(expected['bytes'],expected['sha256'])
    histories=dated_spans(relative,text,identifiers)if not record_exact else[]
    exports=record_export_spans(relative,text,load_record)if not record_exact else[]
    if not record_exact:
        # Preserve every token/config/regex validation without scanning the body.
        token_spans(relative,'',identifiers,exact_tokens)
    tokens=None;old_urls=None;export_index=0
    counts=collections.Counter();evidence=[];cursor=0;line_number=1;line_start=0
    for match in matches:
        start=match.start();category='anything_else';proof='no_exact_N4_proof'
        while export_index<len(exports)and exports[export_index][1]<=start:export_index+=1
        field=(exports[export_index][2]if export_index<len(exports)and exports[export_index][0]<=start<exports[export_index][1]else None)
        if record_exact:category,proof='record_bytes','exact_Source_blueprint_bytes_SHA256'
        elif field:category,proof='record_bytes',field
        elif history:=next((p for a,z,p in histories if a<=start<z),None):category,proof='dated_history',history
        else:
            if old_urls is None:old_urls=[(m.start(),m.end())for m in OLD_REPO_URL.finditer(text)]
            if any(a<=start<z for a,z in old_urls):proof='current_old_repository_or_Pages_URL'
            else:
                if tokens is None:tokens=token_spans(relative,text,identifiers,exact_tokens)
                if token:=next((p for a,z,p in tokens if a<=start<z),None):category,proof='N4_identifiers',token
        line_number+=text.count('\n',cursor,start)
        previous_newline=text.rfind('\n',cursor,start)
        if previous_newline>=0:line_start=previous_newline+1
        cursor=start;counts[category]+=1
        evidence.append({'line':line_number,'column':start-line_start+1,'category':category,'proof':proof})
    return counts,evidence


def packed_record_markup(relative, raw):
    """Return the one typed, exact restored fragment, or fail closed."""
    if PACKED_MARKER not in raw:
        return None
    known_loader=sum(raw.count(b'src="../record-section-pilot.mjs'+version+b'"') for version in (
        b'',b'?v=0.56.0-index1',b'?v=0.56.0-index2',b'?v=0.56.0-index3'))
    need(raw.count(PACKED_MARKER) == 1 and known_loader == 1,
         'Expected only one bounded record section and its exact authored loader')
    found = PACKED_HTML.search(raw)
    need(found is not None, 'Malformed compact record section')
    record, expected, declared, value = found.groups()
    size = int(declared)
    need(relative == 'records/' + record.decode('ascii') + '.html' and size < MAX_PACKED_RECORD_SECTION,
         'Compact record section path or size differs')
    need(len(value) <= 4 * (size + 100) // 3 + 4,
         'Compact record section exceeds its external bound')
    stream = zlib.decompressobj(31)
    restored = stream.decompress(base64.b64decode(value, validate=True), size + 1)
    need(stream.eof and not stream.unused_data and not stream.unconsumed_tail and len(restored) == size,
         'Compact record must contain exactly the declared one gzip payload')
    need(digest(restored).encode('ascii') == expected and restored.startswith(b'<section id="precursors"'),
         'Expanded record section bytes differ from the typed digest')
    restored.decode('utf-8', errors='strict')
    return restored


def packed_reader_json(relative, raw):
    """Independently expand a scoped Reader transport for N6 before classifying."""
    if not relative.endswith('.json') or not any(s.encode('ascii') in raw for s in (PACKED_READER_SCHEMA,PACKED_INTERNAL_SCHEMA)):
        return None
    def unique(items):
        scope={}
        for name,value in items:
            need(name not in scope,'Duplicate key in compact scoped Reader object')
            scope[name]=value
        return scope
    data=json.loads(raw,object_pairs_hook=unique)
    if isinstance(data,dict) and data.get('schema')==PACKED_INTERNAL_SCHEMA:
        n=data.get('length')
        bucket=PACKED_INTERNAL_BUCKET_PATH.fullmatch(relative)
        model=PACKED_INTERNAL_MODEL_PATH.fullmatch(relative)
        protocol=PACKED_INTERNAL_PROTOCOL_PATH.fullmatch(relative)
        limits=(2_000_000,'blocks',dict) if bucket else ((300_000,'atoms',list) if model else
            (300_000,'bindings',list) if protocol else PACKED_INTERNAL_LIMITS.get(relative))
        need(limits is not None and set(data)=={'schema','path','sha256','length','gzip'}
             and data['path']==relative and type(n) is int and 0<len(raw)<limits[0] and 0<n<limits[0]
             and isinstance(data['sha256'],str) and re.fullmatch('[a-f0-9]{64}',data['sha256'])
             and isinstance(data['gzip'],str) and 28<=len(data['gzip'])<n,'Invalid checked internal index header')
        encoded=base64.b64decode(data['gzip'],validate=True)
        need(base64.b64encode(encoded).decode('ascii')==data['gzip'],'Internal index encoding is not canonical')
        stream=zlib.decompressobj(31)
        plain=stream.decompress(encoded,n+1)
        need(stream.eof and not stream.unused_data and not stream.unconsumed_tail and len(plain)==n
             and digest(plain)==data['sha256'],'Fetched internal index byte pin differs')
        doc=json.loads(plain.decode('utf-8','strict'),object_pairs_hook=unique)
        _,field,kind=limits
        need(isinstance(doc,dict) and isinstance(doc.get(field),kind)
             and doc.get('schema') not in (PACKED_INTERNAL_SCHEMA,PACKED_READER_SCHEMA),'Unexpected nested internal index')
        if relative=='assets/chemical-registry/reader-3d-reference-overrides.json':
            need(doc.get('schema')=='MatterSyn-reader-chemical-reference-overlay/1' and all(
                isinstance(doc.get(key),str) and re.fullmatch('[a-f0-9]{64}',doc[key])
                for key in ('originalRegistrySha256','originalBindingsSha256')),
                'Wrong overlay schema or base-chemistry pins')
        if relative=='assets/chemical-registry/product-contexts.json':
            need(doc.get('schema')=='mattersyn-source-product-contexts/1' and isinstance(doc.get('sourceNotices'),dict),
                 'Wrong product context catalogue')
        if relative=='assets/crystal-references/registry.json':
            need(doc.get('schema_version')=='mattersyn-reference-registry/1' and isinstance(doc.get('excluded_materials'),list),
                 'Wrong crystal reference catalogue')
        if relative=='assets/crystal-references/models/pbse-illustrative-block.json':
            need(doc.get('id')=='sashchiuk-2004-pbse-ideal-reference-finite' and doc.get('formula')=='PbSe'
                 and doc.get('evidence_type')=='illustrative' and doc.get('representation')=='finite_illustrative_particle'
                 and all(doc.get(k) is False for k in ('periodic','training_eligible','measured_sample_structure')),
                 'This scoped illustrative finite model must not become a measured structure')
        if bucket:
            need(set(doc)=={'schema','blocks'} and doc['schema']=='nanoxtalsyn-reader-block-bucket/1' and all(
                re.fullmatch(bucket[1]+r'[a-f0-9]{31}',key) for key in doc['blocks']),
                'Expected exact scoped original Reader block bucket with matching prefixes')
        if model:
            need(isinstance(doc.get('id'),str) and isinstance(doc.get('bonds'),list)
                 and isinstance(doc.get('coordinateUnits'),str) and all(type(doc.get(k)) is bool for k in ('has3D','allowRotation')),
                 'Wrong original typed molecular coordinate model')
        if protocol:
            need(doc.get('record_id')==protocol[1] and isinstance(doc.get('source_record_sha256'),str)
                 and re.fullmatch('[a-f0-9]{64}',doc['source_record_sha256']),
                 'Wrong original protocol proof path or record digest')
        return plain
    if not isinstance(data,dict) or data.get('schema')!=PACKED_READER_SCHEMA:
        return None
    n=data.get('length')
    need(set(data)=={'schema','path','sha256','length','gzip'} and PACKED_READER_PATH.fullmatch(relative) and
         data['path']==relative and type(n) is int and 0<n<MAX_PACKED_READER_JSON and
         isinstance(data['sha256'],str) and re.fullmatch('[a-f0-9]{64}',data['sha256']) and
         isinstance(data['gzip'],str) and 0<len(data['gzip'])<n,'Invalid compact scoped Reader header')
    stream=zlib.decompressobj(31)
    plain=stream.decompress(base64.b64decode(data['gzip'],validate=True),n+1)
    need(len(plain)==n and digest(plain)==data['sha256'] and stream.eof and
         not stream.unused_data and not stream.unconsumed_tail,'Compact scoped Reader byte pin differs')
    doc=json.loads(plain.decode('utf-8',errors='strict'),object_pairs_hook=unique)
    need(isinstance(doc,dict) and doc.get('schema')!=PACKED_READER_SCHEMA,'Nested compact scoped Reader object')
    return plain


def packed_pair_table(relative, raw):
    """Independently expand the exact complete Data page for ordinary N6."""
    if PACKED_PAIR_MARKER not in raw and PACKED_PAIR_LOADER not in raw:
        return None
    need(relative=='dataset.html' and raw.count(PACKED_PAIR_MARKER)==raw.count(PACKED_PAIR_ANCHOR)==raw.count(PACKED_PAIR_LOADER)==1,
         'Compact pair table outside the normal candidate Data page')
    match=PACKED_PAIR_HTML.search(raw)
    need(match is not None and raw.index(PACKED_PAIR_ANCHOR)<match.start(), 'Invalid bounded compact Data table placement')
    length,count,expected,url,value=match.groups(); size,n=int(length),int(count)
    need(0<size<PACKED_PAIR_SIZE and 0<n<=10_000 and 28<=len(value)<size and
         b'<a class="data-download" href="'+url+b'">Download all counted pairs and source locators' in raw,
         'Compact Data table or no-script download binding differs')
    encoded=base64.b64decode(value,validate=True)
    need(base64.b64encode(encoded)==value,'Noncanonical compact Data table encoding')
    stream=zlib.decompressobj(31); body=stream.decompress(encoded,size+1)
    need(len(body)==size and stream.eof and not stream.unused_data and not stream.unconsumed_tail and
         digest(body).encode('ascii')==expected and body.startswith(b'<tr>') and body.endswith(b'</tr>') and
         body.count(b'<tr>')==body.count(b'</tr>')==n and PACKED_PAIR_MARKER not in body,
         'Compact Data table expands to incorrect or out-of-scope bytes')
    body.decode('utf-8','strict')
    return (raw[:match.start()]+b'<tbody>'+body+raw[match.end():]).replace(PACKED_PAIR_LOADER,b'',1)


def packed_inventory_tables(relative, raw):
    """Expand both complete published Inventory tables for the independent ordinary N6 scan."""
    if INVENTORY_MARK not in raw and INVENTORY_LOAD not in raw:
        return None
    matches = tuple(INVENTORY_FRAME.finditer(raw))
    need(relative=='inventory.html' and len(matches)==raw.count(INVENTORY_MARK)==2 and raw.count(INVENTORY_LOAD)==1 and
         all(raw.count(a)==1 for a in INVENTORY_ANCHORS) and raw.count(b'href="data/inventory-summary.json"')==3,
         'Unexpected Inventory transport scope or direct JSON fallback')
    limits=[raw.index(x) for x in INVENTORY_ANCHORS]+[raw.index(INVENTORY_LOAD)]
    frames=[]
    for slot,m in enumerate(matches):
        index,declared,rows,sha,colspan,text=m.groups(); length,count=int(declared),int(rows)
        need(index==str(slot).encode() and colspan==(b'7' if slot else b'4') and
             limits[slot]<m.start()<m.end()<limits[slot+1] and 0<length<INVENTORY_BOUNDS[slot] and
             0<count<=10_000 and 28<=len(text)<length, 'Invalid Inventory transport position or bound')
        wire=base64.b64decode(text,validate=True)
        need(base64.b64encode(wire)==text,'Noncanonical Inventory transport')
        zipper=zlib.decompressobj(31); value=zipper.decompress(wire,length+1)
        need(zipper.eof and not zipper.unused_data and not zipper.unconsumed_tail and len(value)==length and
             digest(value).encode()==sha and value.startswith(b'<tr>') and value.endswith(b'</tr>') and
             value.count(b'<tr>')==value.count(b'</tr>')==count and INVENTORY_MARK not in value,
             'Invalid restored Inventory byte length, digest or row count')
        value.decode('utf-8','strict'); frames.append((m.start(),m.end(),value))
    for start,end,value in reversed(frames):
        raw=raw[:start]+b'<tbody>'+value+b'</tbody>'+raw[end:]
    return raw.replace(INVENTORY_LOAD,b'',1)


def figure_route_stripe(relative, raw):
    """Independently unpack the bounded routing metadata for the ordinary complete N6 scan."""
    mixed=raw.startswith(FIGURE_AVIF_STRIPE_HEADER)
    three=raw.startswith(FIGURE_THREE_STRIPE_HEADER)
    copies=raw.startswith(FIGURE_COPY_HEADER)
    if not (copies or three or mixed or raw.startswith(FIGURE_STRIPE_HEADER)):
        return None
    start,trailer_length,trailer_sha=(FIGURE_AVIF_STRIPE_HEADER, FIGURE_AVIF_STRIPE_TRAILER_BYTES, FIGURE_AVIF_STRIPE_TRAILER_SHA
                                     ) if mixed else (FIGURE_STRIPE_HEADER, FIGURE_STRIPE_TRAILER_BYTES, FIGURE_STRIPE_TRAILER_SHA)
    if three:
        start,trailer_length,trailer_sha=FIGURE_THREE_STRIPE_HEADER,FIGURE_THREE_STRIPE_TRAILER_BYTES,FIGURE_THREE_STRIPE_TRAILER_SHA
    if copies:
        start,trailer_length,trailer_sha=FIGURE_COPY_HEADER,807,'38bb6a752c305dd9d14ee39de8aedd11be91216486d276d5848fe63cf142ebf9'
    need(relative=='figure-delivery-index.mjs' and len(raw)<5_000_000 and
         digest(raw[-trailer_length:])==trailer_sha and raw.count(FIGURE_STRIPE_SEPARATOR)==1,
         'Unknown figure route digest stripe scope, size or loader')
    groups_json, encoded=raw[len(start):-trailer_length].split(FIGURE_STRIPE_SEPARATOR,1)
    need(re.fullmatch(br'"[A-Za-z0-9+/]+={0,2}"',encoded) is not None,'Invalid figure route digest envelope')
    digests=base64.b64decode(encoded[1:-1],validate=True)
    need(base64.b64encode(digests)==encoded[1:-1] and 0<len(digests)<=32*50_000 and len(digests)%32==0,
         'Incomplete or noncanonical archive of figure route digests')
    groups=json.loads(groups_json.decode('ascii','strict')); out={}; i=0; last=''; avif=0; overflow=0
    need(type(groups) is list and 0<len(groups)<=len(digests)//32,'Invalid figure directory group count')
    for group in groups:
        need(type(group) is list and len(group)==2,'Invalid figure directory group shape')
        prefix, entries=group
        need(type(prefix) is str and prefix.endswith('/') and prefix>last and type(entries) is list and bool(entries),
             'Unsorted, duplicate or empty figure directory group')
        last=prefix
        prior_leaf=''
        for entry in entries:
            need(type(entry) is list and len(entry)==2,'Invalid scoped figure entry shape')
            leaf,flag=entry
            need(type(leaf) is str and leaf>prior_leaf and '/' not in leaf and type(flag) is int and
                 flag in ({0,1,2,3,4,6,9,12,17,19,20,22,25,28} if copies else range(4) if mixed else {0,1,2,3,4,6} if three else {0,1}) and i+32<=len(digests),
                 'Unsorted figure entry or invalid delivery destination')
            prior_leaf=leaf; original=prefix+leaf
            need(original not in out and (FIGURE_STRIPE_PATH.fullmatch(original) is not None or (flag&8 and FIGURE_COPY_PATH.fullmatch(original) is not None)),'Duplicate or out-of-scope exact figure path')
            if copies:
                need(not original.startswith('assets/paper-reviews/source-mirror/') and
                     bool(flag&16)==(bool(flag&5) and not original.startswith('assets/paper-reviews/')) and
                     (not flag&8 or original.endswith('.png')),'Invalid exact delivery alias')
            need(not flag&4 or flag&16 or original.startswith('assets/paper-reviews/'),'Third mirror only hosts paper-review figures')
            vector=original.lower().endswith('.svg')
            need(not (vector and flag&2),'An unchanged vector cannot request a raster codec')
            avif+=int(bool(flag&2))
            overflow+=int(bool(flag&4))
            dest=original if vector or flag&8 else original.rsplit('.',1)[0]+('.avif' if flag&2 else '.webp')
            if flag&16:dest='assets/paper-reviews/source-mirror/'+dest[7:]
            out[original]=['mirror3' if flag&4 else 'mirror' if flag&1 else 'main',dest,digests[i:i+32].hex()];i+=32
    need(i==len(digests),'Figure route digest count differs from route coverage')
    need(not mixed or avif>0,'Mixed scoped figure stripe must name an AVIF asset')
    need(not three or overflow>0,'Three-host figure stripe must name a third-host asset')
    return json.dumps(out,ensure_ascii=True,separators=(',',':')).encode('ascii')


def transient(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 429 or 500 <= error.code < 600
    return isinstance(error.reason if isinstance(error, urllib.error.URLError) else error,
                      (TimeoutError, ConnectionResetError, http.client.IncompleteRead))


def anonymous_bytes(url, expected_bytes):
    request = urllib.request.Request(url, headers={'User-Agent': 'NanoXtalSyn-N6-public-text-scan', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=60) as response:
        final = urllib.parse.urlsplit(response.geturl()); base = urllib.parse.urlsplit(NEW_BASE)
        need(response.status == 200 and final.scheme == base.scheme and final.netloc == base.netloc and final.path == urllib.parse.urlsplit(url).path, 'Unexpected public response/redirect')
        raw = response.read(expected_bytes + 1)
        # HTTPResponse.read(amt) can return a short body without raising when
        # EOF arrives before Content-Length. Treat only a proven transport
        # truncation as transient; complete wrong bytes still fail closed.
        length = response.headers.get('Content-Length', '')
        if (len(raw) < expected_bytes and re.fullmatch(r'[0-9]+', length)
                and int(length) == expected_bytes):
            raise http.client.IncompleteRead(raw, expected_bytes - len(raw))
        return raw


def retry_after_seconds(error, wall_time=time.time):
    """Respect an HTTP Retry-After without accepting nonfinite delay values."""
    value = error.headers.get('Retry-After', '').strip() if error.headers else ''
    if re.fullmatch(r'[0-9]+', value):
        # A response asking for hours of delay is not suitable for this bounded
        # CI job. Fail closed instead of retrying earlier than the server asks.
        seconds = int(value)
        need(seconds <= 3600, 'Retry-After exceeds the bounded publisher window')
        return float(seconds)
    if value:
        try:
            stamp = email.utils.parsedate_to_datetime(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=datetime.timezone.utc)
            seconds = max(0.0, stamp.timestamp() - wall_time())
        except (TypeError, ValueError, OverflowError):
            return 0.0
        need(seconds <= 3600, 'Retry-After exceeds the bounded publisher window')
        return seconds
    return 0.0


class PacedAnonymousFetch:
    """One shared request budget, including retries, across all scan workers.

    HTTP 429 pauses every worker, not only the worker that received it. The
    three-attempt limit, complete inventory and exact-byte checks stay intact.
    This does not rotate identities, bypass limits, cache bodies or skip URLs.
    """
    def __init__(self, fetch=anonymous_bytes, clock=time.monotonic,
                 sleep=time.sleep, wall_time=time.time, *, initial_rps=20, throttled_rps=10):
        need(type(initial_rps) is int and type(throttled_rps) is int
             and 0 < throttled_rps <= initial_rps <= 20, 'Invalid anonymous request budget')
        self.fetch, self.clock, self.sleep, self.wall_time = fetch, clock, sleep, wall_time
        self.lock = threading.Lock()
        self.initial_rps, self.throttled_rps = initial_rps, throttled_rps
        self.interval = 1 / initial_rps
        self.next_start = 0.0
        self.requests = self.rate_limits = 0
        self.longest_cooldown = 0.0
        self.blocked = False

    def __call__(self, url, expected_bytes):
        while True:
            with self.lock:
                need(not self.blocked, 'Retry-After exceeds the bounded publisher window')
                now = self.clock()
                delay = self.next_start - now
                if delay <= 0:
                    self.next_start = now + self.interval
                    self.requests += 1
                    break
            # Recheck after sleeping: another worker may have extended a shared
            # cooldown. Reserving a future start here would allow a stale burst.
            self.sleep(delay)
        try:
            return self.fetch(url, expected_bytes)
        except urllib.error.HTTPError as error:
            if error.code == 429:
                try:
                    delay = max(60.0, retry_after_seconds(error, self.wall_time))
                except ValueError:
                    with self.lock:
                        self.rate_limits += 1
                        self.blocked = True
                    raise
                with self.lock:
                    self.rate_limits += 1
                    self.interval = 1 / self.throttled_rps
                    self.longest_cooldown = max(self.longest_cooldown, delay)
                    self.next_start = max(self.next_start, self.clock() + delay)
            raise

    def receipt(self):
        return {'policy': f'shared-{self.initial_rps}rps-then-{self.throttled_rps}rps-429-cooldown/1',
                'maximum_initial_requests_per_second': self.initial_rps,
                'maximum_requests_per_second_after_429': self.throttled_rps,
                'minimum_429_cooldown_seconds': 60,
                'Retry_After_respected': True, 'requests_started': self.requests,
                'HTTP_429_responses': self.rate_limits,
                'longest_cooldown_seconds': self.longest_cooldown,
                'per_file_attempt_limit': 3, 'inventory_omissions': 0}


def read_live(row, source, fetch=anonymous_bytes, sleep=time.sleep):
    url = NEW_BASE + urllib.parse.quote(row['path'], safe='/._-~') + '?n_source=' + source
    failures = []
    for attempt in range(1, 4):
        try:
            raw = fetch(url, row['bytes'])
        except Exception as error:
            retryable = transient(error)
            failures.append({'attempt': attempt, 'outcome': 'fetch_error', 'error_class': type(error).__name__,
                             'http_status': error.code if isinstance(error, urllib.error.HTTPError) else None, 'retryable': retryable})
            if retryable and attempt < 3:
                sleep(attempt); continue
            return None, {'attempts': attempt, 'final_outcome': 'fetch_error', 'attempt_failures': failures}
        actual = digest(raw)
        if (len(raw), actual) != (row['bytes'], row['sha256']):
            failures.append({'attempt': attempt, 'outcome': 'bytes_or_SHA256_mismatch', 'actual_bytes': len(raw), 'actual_sha256': actual, 'retryable': False})
            return None, {'attempts': attempt, 'final_outcome': 'bytes_or_SHA256_mismatch', 'attempt_failures': failures}
        return raw, ({'attempts': attempt, 'final_outcome': 'exact_bytes_SHA256_match', 'attempt_failures': failures} if failures else None)


def scan(root, manifest, blueprint, identifiers, phase, source, fetch=anonymous_bytes, sleep=time.sleep, workers=8, event=lambda row: None, changed_paths=None):
    need(identifiers.get('schema') == 'NanoXtalSyn-N4-exact-identifier-pins/1' and identifiers.get('as_of') == AS_OF, 'Fixed owner-date identifier pins required')
    need(1 <= workers <= 8 and phase in {'candidate', 'published'}, 'Bounded phase/workers required')
    rows, excluded, total = inventory(root, manifest, phase)
    need(manifest.get('source_commit') == source, 'Manifest Source differs from explicit Source')
    scope = 'full'
    if changed_paths is not None:
        need(phase == 'published', 'Candidate inventory must remain complete')
        supplied = list(changed_paths)
        requested = {canonical(path) for path in supplied}
        need(len(supplied) == len(requested), 'Duplicate release scope paths')
        known = {row['path'] for row in manifest['files']}
        need(requested <= known, 'Release scope names paths outside the published manifest')
        rows = [row for row in rows if row['path'] in requested]
        selected_paths = {row['path'] for row in rows}
        excluded = dict(collections.Counter(PurePosixPath(p).suffix.lower() or '[no suffix]'
                                            for p in requested - selected_paths))
        scope = 'changed_plus_recovery'
    records = record_pins(blueprint); paths = {row['path'] for row in manifest['files']}
    exact_tokens = technical_tokens(identifiers, paths)
    load_record = record_loader(root, records, {row['path']: row for row in manifest['files']})
    selected_kinds = collections.Counter(row['kind'] for row in rows)
    totals = collections.Counter(); matched_files = collections.Counter(); scanned_kinds = collections.Counter(); http_kinds = collections.Counter()
    examples = {key: [] for key in CATEGORIES}; errors = []; retries = []; matched_unique = 0; anything_else_files = []
    expanded_record_count = 0
    expanded_reader_count = 0
    expanded_pair_table_count = 0
    expanded_inventory_table_count = 0
    expanded_figure_stripe_count = 0
    def one(row):
        try:
            if phase == 'published':
                raw, attempts = read_live(row, source, fetch, sleep)
                if raw is None: return row, None, None, attempts, None
            else:
                raw = (root / row['path']).read_bytes(); attempts = None
                need((len(raw), digest(raw)) == (row['bytes'], row['sha256']), 'Candidate manifest byte pin differs')
            counts, evidence = classify(row['path'], raw, records, identifiers, exact_tokens, load_record)
            section_type = None
            if row['kind']=='page':
                expanded=packed_record_markup(row['path'],raw)
                section_type='expanded_record_sections'
                pairs=packed_pair_table(row['path'],raw)
                if pairs is not None:
                    need(expanded is None,'A page must not combine record-section and Data table packing')
                    expanded=pairs
                    section_type='expanded_dataset_pair_table'
                inventory_tables=packed_inventory_tables(row['path'],raw)
                if inventory_tables is not None:
                    need(expanded is None,'A page must not combine Inventory and other transport')
                    expanded=inventory_tables
                    section_type='expanded_inventory_tables'
            elif row['kind']=='data':
                expanded=packed_reader_json(row['path'],raw)
                section_type='expanded_reader_json'
            elif row['kind']=='script':
                expanded=figure_route_stripe(row['path'],raw)
                section_type='expanded_figure_route_stripe'
            else:
                expanded=None
            if expanded is not None:
                more_counts, more_evidence = classify(row['path'], expanded, records, identifiers, exact_tokens, load_record)
                counts.update(more_counts)
                evidence.extend({**item, 'representation':section_type} for item in more_evidence)
                row = {**row, section_type+'_scanned':True}
            return row, counts, evidence, attempts, None
        except Exception as error:
            return row, None, None, None, {'error_class': type(error).__name__, 'message': str(error)[:160]}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, (row, counts, evidence, attempts, error) in enumerate(pool.map(one, rows), 1):
            if attempts:
                record = {'path': row['path'], **attempts}; retries.append(record); event({'kind': 'transport', **record})
            if error or counts is None:
                record = {'path': row['path'], 'kind': row['kind'], 'detail': error or attempts}; errors.append(record); event({'kind': 'scan_failure', **record}); continue
            scanned_kinds[row['kind']] += 1
            expanded_record_count += int(row.get('expanded_record_sections_scanned', False))
            expanded_reader_count += int(row.get('expanded_reader_json_scanned',False))
            expanded_pair_table_count += int(row.get('expanded_dataset_pair_table_scanned',False))
            expanded_inventory_table_count += int(row.get('expanded_inventory_tables_scanned',False))
            expanded_figure_stripe_count += int(row.get('expanded_figure_route_stripe_scanned',False))
            if phase == 'published': http_kinds[row['kind']] += 1
            if counts:
                matched_unique += 1; totals.update(counts); matched_files.update(counts.keys())
                for item in evidence:
                    if len(examples[item['category']]) < 20:
                        examples[item['category']].append({'path': row['path'], 'sha256': row['sha256'], **item})
                if counts['anything_else']:
                    anything_else_files.append({'path': row['path'], 'sha256': row['sha256'], 'kind': row['kind'], 'occurrences': counts['anything_else']})
                    event({'kind': 'anything_else', 'path': row['path'], 'sha256': row['sha256'], 'counts': dict(counts), 'positions': [x for x in evidence if x['category'] == 'anything_else']})
            if index % 500 == 0:
                print(json.dumps({'N6_selected_processed': index, 'selected_total': len(rows), 'failures': len(errors), 'anything_else': totals['anything_else']}), flush=True)
    return {'schema': ('NanoXtalSyn-N6-scoped-published-text-scan/1' if changed_paths is not None
                       else 'NanoXtalSyn-N6-full-published-text-scan/1'), 'phase': phase, 'passed': not errors and totals['anything_else'] == 0,
            'source_commit': source, 'site_url': NEW_BASE if phase == 'published' else None, 'owner_as_of': AS_OF,
            'allowlisted_file_count': total, 'selected_text_file_count': len(rows), 'selected_files_by_kind': dict(selected_kinds),
            'scanned_files_by_kind': dict(scanned_kinds), 'anonymous_HTTP_verified_files': sum(http_kinds.values()), 'HTTP_verified_by_kind': dict(http_kinds),
            'excluded_binary_or_nontext_files_by_suffix': excluded, 'matching_files_unique': matched_unique,
            'occurrences': {key: totals[key] for key in CATEGORIES}, 'files_with_category': {key: matched_files[key] for key in CATEGORIES},
            'file_category_counts_are_not_additive': True, 'evidence_samples_no_source_text': examples,
            'anything_else_files': anything_else_files,
            'failure_count': len(errors), 'failures': errors, 'transport_attempt_records': retries,
            'all_selected_HTTP_verified': phase == 'published' and sum(http_kinds.values()) == len(rows) and not errors,
            'record_byte_pin_count': len(records), 'bodies_saved': 0, 'Source_or_remote_mutations': 0,
            'expanded_record_sections_scanned': expanded_record_count,
            'expanded_reader_json_scanned': expanded_reader_count,
            'expanded_dataset_pair_tables_scanned': expanded_pair_table_count,
            'expanded_inventory_pages_scanned': expanded_inventory_table_count,
            'expanded_figure_route_stripes_scanned': expanded_figure_stripe_count,
            'scope': scope,
            'requested_paths': sorted(changed_paths) if changed_paths is not None else None}


def published_binding(args, manifest):
    values = {key: json.loads(getattr(args, key).read_bytes()) for key in ('build_receipt', 'stage_receipt', 'push_receipt', 'live_receipt')}
    build, stage, push, live = (values[key] for key in ('build_receipt', 'stage_receipt', 'push_receipt', 'live_receipt'))
    need(all(v.get('source_commit') == args.source_commit for v in values.values()), 'Existing publisher Source identities differ')
    need(push.get('pushed') is True and push.get('site_commit') == args.site_commit and push.get('site_base_commit') == stage.get('site_base_commit'), 'Actual push/stage identity differs')
    allow=pin(args.manifest)
    need(build.get('candidate_tree_sha256') == build.get('final_tree_sha256'), 'Exact gated stock build binding differs')
    compact=stage.get('compact_transport')
    if compact is None:
        need(build.get('allowlist_sha256') == allow['sha256'], 'Exact gated manifest/build binding differs')
    else:
        need(compact.get('schema')=='nanoxtalsyn-compact-pages-transport/1' and
             compact.get('source_commit')==args.source_commit and
             compact.get('site_base_commit')==stage.get('site_base_commit') and
             compact.get('release_id')==stage.get('release_id') and
             compact.get('stock_tree_sha256')==build.get('final_tree_sha256') and
             compact.get('stock_allowlist_sha256')==build.get('allowlist_sha256') and
             compact.get('allowlist')=={k:allow[k] for k in ('bytes','sha256')} and
             re.fullmatch('[a-f0-9]{64}',str(compact.get('independent_attachment_sha256'))) and
             compact.get('files')==len(manifest['files']) and
             compact.get('bytes')==sum(r['bytes'] for r in manifest['files']),
             'Exact independently gated compact allowlist binding differs')
        rows={r['path']:{k:r[k] for k in ('bytes','sha256')} for r in manifest['files']}
        snapshot=digest(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())
        need(len(rows)==compact['files'] and snapshot==compact.get('inventory_sha256')==
             push.get('compact_inventory_sha256')==live.get('compact_inventory_sha256'),
             'Published compact manifest differs from the staged, pushed or anonymously verified inventory')
        need(re.fullmatch('[a-f0-9]{64}',str(compact.get('complete_candidate_brand_sha256'))) is not None,
             'The native complete compact candidate branding check is required')
    need(manifest.get('source_commit') == args.source_commit and manifest.get('release_id') == build.get('release_id') == stage.get('release_id'), 'Published allowlist release binding differs')
    need(live.get('passed') is True and live.get('anonymous') is True and live.get('site_url') == NEW_BASE and not live.get('mismatched_files') and not live.get('failed_paper_routes') and not live.get('failed_material_routes'), 'Existing new-Pages anonymous checks must pass first')
    need(live.get('pages_runs') and all(row[1] == 'success' for row in live['pages_runs']), 'Existing Pages success required')
    return {key: pin(getattr(args, key)) for key in values}


def compact_intake_scope(stage, built):
    """Return the main-Site intake and, for a split delivery, its handoff digest.

    Transport counts every pin, including exact originals on the figure hosts.
    Only paths on the main Site belong in its HTTP request list. The ordinary
    verifier reopens the complete transport and rechecks that exact partition.
    """
    delivery = stage.get('compact_transport', {}).get('intake_delivery')
    paths = stage.get('compact_intake_verification_paths')
    if delivery is None:
        need(not paths, 'Unbound compact intake')
        return set(), None
    need(isinstance(delivery, dict) and isinstance(paths, list) and paths,
         'Compact intake needs the verified delivery scope')
    primary = {canonical(path) for path in paths}
    moved = delivery.get('verified_by_mirror', {})
    total = delivery.get('intake_files')
    need(isinstance(moved, dict) and type(total) is int and len(primary) == len(paths)
         and primary <= set(built) and len(primary) + len(moved) == total,
         'Compact intake paths differ from the native delivery binding')
    if 'verified_by_mirror' not in delivery:
        return primary, None
    need(moved and isinstance(delivery.get('sha256'), str) and re.fullmatch('[a-f0-9]{64}', delivery['sha256'])
         and all(host in ('mirror', 'mirror3') and re.fullmatch(
             r'assets/paper-reviews/(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)+[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.png',
             canonical(path)) for path, host in moved.items()),
         'Only bound original paper figures can be verified on a mirror')
    mirror_keys = {path.casefold() for path in moved}
    need(len(mirror_keys) == len(moved) and mirror_keys.isdisjoint(path.casefold() for path in built),
         'A mirror intake path overlaps the Site or another mirror path')
    # Includes the native intake-pins digest, ordered primary paths and exact
    # mirror destinations. Do not accept a path or host swap of the same size.
    scope = json.dumps([delivery, paths], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return primary, digest(scope.encode())


def release_paths(args, manifest):
    """Derive S1 scope from the actual staged and ordinarily verified release."""
    need(args.phase == 'published', 'S1 is published-only')
    stage = json.loads(args.stage_receipt.read_bytes())
    live = json.loads(args.live_receipt.read_bytes())
    built = {row['path'] for row in manifest['files']}
    # Site control files are not part of the published allowlist.
    staged = stage['files_added'] + stage['files_changed']
    staged_paths = {canonical(path) for path in staged}
    need(len(staged_paths)==len(staged), 'Duplicate changed path in stage receipt')
    controls = {'.git', '.github', '.release-control', 'tools', '.gitattributes'}
    changed = {path for path in staged_paths if path.split('/', 1)[0] not in controls}
    need(changed <= built, 'A changed non-control file is missing from the published allowlist')
    recovery = set()
    binding = stage.get('live_reverification_scope')
    if binding:
        need(args.recovery_receipt is not None, 'Recovery receipt required')
        pinned = pin(args.recovery_receipt)
        need(pinned['sha256']==binding['sha256'] and pinned['bytes']==binding['bytes'], 'Recovery scope binding mismatch')
        value = json.loads(args.recovery_receipt.read_bytes())
        paths = value['required_paths']
        recovery = {canonical(path) for path in paths}
        need(len(recovery) == len(paths) and recovery <= built, 'Invalid required recovery paths')
        proof = live['reverification_scope']
        need(proof['receipt_sha256']==binding['sha256'] and not proof['failed_required_paths']
             and proof['checked_required_files']==proof['required_files']==len(recovery),
             'Recovery paths not ordinarily verified')
    else:
        need(args.recovery_receipt is None, 'Unbound recovery scope receipt')
    # Compact intake has its own exact native delivery list, including
    # unchanged bytes from an earlier Site commit that Pages never served.
    # They are not in git's changed list but still need both live checks.
    intake, partition = compact_intake_scope(stage, built)
    need(partition == live.get('compact_intake_partition_sha256'),
         'Compact intake partition differs from anonymous verification')
    required = changed | recovery | intake
    checked = live['checked_changed_files']
    need(required and len(checked) == len(required) and set(checked) == required, 'S1 scope differs from ordinary exact-byte scope')
    return sorted(required)


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--scan', action='store_true')
    for name in ('root', 'manifest', 'source-blueprint', 'identifiers', 'out', 'build-receipt', 'stage-receipt', 'push-receipt', 'live-receipt'):
        parser.add_argument('--' + name, type=Path)
    parser.add_argument('--phase', choices=['candidate', 'published']); parser.add_argument('--source-commit'); parser.add_argument('--site-commit')
    parser.add_argument('--changed-plus-recovery', action='store_true')
    parser.add_argument('--recovery-receipt', type=Path)
    args = parser.parse_args()
    if not args.scan:
        print('DEFAULT_INERT_NO_SCAN_NETWORK_OR_FILES'); return 0
    need(os.environ.get('GITHUB_ACTIONS') == 'true', 'Full N6 scan runs in existing GitHub CI/publisher only')
    need(all(getattr(args, x) is not None for x in ('root', 'manifest', 'source_blueprint', 'identifiers', 'out', 'phase')) and re.fullmatch('[a-f0-9]{40}', args.source_commit or ''), 'Explicit scan inputs/full Source required')
    need(not args.out.resolve().is_relative_to(args.root.resolve()) and not args.out.exists(), 'Fresh scan receipt outside existing tree required')
    manifest = json.loads(args.manifest.read_bytes()); binding = None
    if args.phase == 'published':
        need(re.fullmatch('[a-f0-9]{40}', args.site_commit or '') and all(getattr(args, k) for k in ('build_receipt', 'stage_receipt', 'push_receipt', 'live_receipt')), 'Actual successful publisher binding required')
        binding = published_binding(args, manifest)
    scope_paths = release_paths(args, manifest) if args.changed_plus_recovery else None
    need(args.changed_plus_recovery or args.recovery_receipt is None, 'Scoped recovery input supplied without S1')
    args.out.parent.mkdir(parents=True, exist_ok=True); events = args.out.with_suffix(args.out.suffix + '.events.jsonl')
    with events.open('xb') as stream:
        def event(value):
            stream.write((json.dumps(value, ensure_ascii=False) + '\n').encode()); stream.flush()
        transport = PacedAnonymousFetch() if args.phase == 'published' else None
        result = scan(args.root, manifest, json.loads(args.source_blueprint.read_bytes()), json.loads(args.identifiers.read_bytes()), args.phase, args.source_commit, event=event,
                      fetch=transport if transport is not None else anonymous_bytes, changed_paths=scope_paths)
        if transport is not None:
            result['anonymous_transport'] = transport.receipt()
    result.update(at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), site_commit=args.site_commit,
                  manifest=pin(args.manifest), Source_record_blueprint=pin(args.source_blueprint), N4_identifier_pins=pin(args.identifiers),
                  publisher_binding=binding, failure_events=pin(events), existing_verify_live_route_bindings_are_separate=True)
    with args.out.open('xb') as stream: stream.write(encoded(result))
    print(json.dumps({'N6_receipt': pin(args.out), 'passed': result['passed'], 'selected': result['selected_text_file_count'], 'HTTP_verified': result['anonymous_HTTP_verified_files'], 'occurrences': result['occurrences'], 'failures': result['failure_count']}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
