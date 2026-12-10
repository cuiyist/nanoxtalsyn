"""Drop only JSON layout whitespace in selected generated, non-canonical files."""
import json
from hashlib import sha256
from pathlib import Path
import re


_TOKEN = re.compile(rb'"(?:[^"\\]|\\.)*"|[ \r\n\t]+', re.DOTALL)
_CATALOGUE = {
    'data/dataset-manifest.json', 'data/inventory-summary.json',
    'data/library-index.json', 'data/structure-recipe-coverage.json',
}
_PAPER_REVIEW = re.compile(r'data/paper-reviews/[a-zA-Z0-9][a-zA-Z0-9_.-]*\.json')
_PROTOCOL_BINDING = re.compile(r'data/protocol-art-bindings/[a-zA-Z0-9][a-zA-Z0-9_-]*\.json')
_SHA256 = re.compile(r'[a-f0-9]{64}')


def compact_json(raw):
    """Keep strings, numbers, key order and escapes byte-for-byte, not just values."""
    # Validate before and after: malformed input is never silently normalized.
    old = json.loads(raw.decode('utf-8', errors='strict'))
    compact = _TOKEN.sub(lambda m: m[0] if m[0].startswith(b'"') else b'', raw)+b'\n'
    if json.loads(compact)!=old:
        raise ValueError('Generated data changed during layout compaction')
    return compact if len(compact)<len(raw) else raw


def compact_generated(dist):
    """Return the replacements without mutating a full checked stage.

    Do not include canonical record JSON, externally pinned parts, figure
    bytes, chemical entry tables or manifests that identify their own bytes.
    The dataset manifest is separately rebound in generated release metadata.
    """
    root = Path(dist).resolve(strict=True)
    review = root/'data/paper-reviews'
    protocols = root/'data/protocol-art-bindings'
    files = ([root/path for path in sorted(_CATALOGUE)]+sorted(review.glob('*.json'))
             +sorted(protocols.glob('*.json')))
    result = {}
    for path in files:
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        protocol = bool(_PROTOCOL_BINDING.fullmatch(rel))
        if (not path.resolve(strict=True).is_relative_to(root) or path.is_symlink() or
                (rel not in _CATALOGUE and not _PAPER_REVIEW.fullmatch(rel) and not protocol)):
            raise ValueError(f'Unexpected generated data path: {rel}')
        raw = path.read_bytes()
        if protocol:
            body = json.loads(raw)
            # Only the native generated and record-bound edition. Older
            # authored schemas and their externally pinned bytes stay as-is.
            if not isinstance(body, dict) or body.keys() != {'bindings','record_id','source_record_sha256'}:
                continue
            record, digest, bindings = body['record_id'], body['source_record_sha256'], body['bindings']
            if (record != path.stem or not isinstance(digest,str) or not _SHA256.fullmatch(digest)
                    or not isinstance(bindings,list) or not all(isinstance(item,dict) for item in bindings)):
                raise ValueError(f'Malformed generated protocol bindings: {rel}')
            canonical = root/'data/records'/f'{record}.json'
            # A legacy digest that is no longer exact is untouched. This
            # projection never repairs or reassigns an old artwork binding.
            if (not canonical.is_file() or canonical.is_symlink()
                    or not canonical.resolve(strict=True).is_relative_to(root)
                    or sha256(canonical.read_bytes()).hexdigest()!=digest):
                continue
        smaller = compact_json(raw)
        if smaller!=raw:
            result[rel] = smaller
    return result
