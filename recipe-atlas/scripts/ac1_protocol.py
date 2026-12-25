"""AC1 opt-in process drawings. These are not source figures."""
import ast
from functools import lru_cache
import hashlib
import json
import re
import unicodedata


def drawing_ref(record, view, read_bytes):
    """Validate the exact native files and return a sparse paper index entry."""
    if 'ac1_process_drawing' not in view:
        return None

    def check(ok):
        if not ok:
            raise ValueError('AC1 protocol drawing mismatch')

    rid, sid = record['record_id'], record['lineage']['source_group']
    check(re.fullmatch('[a-z0-9][a-z0-9-]*', rid) and type(record['revision']) is int
          and record['revision'] == 1 and 'figure_citations' not in view
          and 'figure_citations_by_exact_asset' not in view
          and isinstance(view.get('scopeLabel'), str) and view['scopeLabel'].strip()
          and record['quality']['review_status'] == 'source_extracted'
          and record['reader_role'] == 'synthesis_route' and len(record['sources']) == 1
          and record['sources'][0]['id'] == sid == view['source_id'] and view['figures'] == [])
    canonical = 'data/records/' + rid + '.json'
    raw = read_bytes(canonical)
    check(raw == (json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode())
    digest = hashlib.sha256(raw).hexdigest()
    check(view['source'] == dict(data_path=canonical, json_pointer='', input_sha256=digest))
    art = view['protocol_art']
    bindings = art['bindings']
    check(art == dict(record_id=rid, bindings=bindings) and type(bindings) is list and bindings and
          json.loads(read_bytes('static/data/protocol-art-bindings/' + rid + '.json')) ==
          dict(art, source_record_sha256=digest))
    steps, seen = [], set()
    for op, item in zip(record['operations'], bindings, strict=True):
        oid = op['id']
        check(re.fullmatch('[a-z0-9][a-z0-9-]*', oid) and oid not in seen)
        seen.add(oid)
        path = f'assets/protocol/{rid}-{oid}.svg'
        locator = item['source_locator']
        check(re.fullmatch(r'(Main PDF|Supporting information) p\.[1-9][0-9]*', locator)
              and op['evidence'] == [dict(source_id=sid, locator=locator)])
        h = hashlib.sha256(read_bytes('static/' + path)).hexdigest()
        check(isinstance(item['caption'], str) and item['caption'].strip()
              and item == dict(operation_id=oid, asset_path=path, asset_sha256=h,
                               caption=item['caption'], source_locator=locator))
        steps.append([oid, h, locator])
    check(view['ac1_process_drawing'] == dict(schema='nanoxtalsyn-ac1/1', record_id=rid,
                                           source_record_sha256=digest, steps=steps))
    return dict(record_id=rid, source_id=sid, source_record_sha256=digest)


def need(ok):
    if not ok:
        raise ValueError("AC1 drawing provenance mismatch")


def physical(item):
    label = re.fullmatch(r"(Main PDF|Supporting information) p\.([1-9][0-9]*)", item["source_locator"])
    need(label)
    return dict(id=item["operation_id"], page=int(label[2]),
                document_role="main" if label[1] == "Main PDF" else "si")


@lru_cache(maxsize=1)
def renderer(source):
    # The source builder already carries this snapshot-bound tool in the isolated build.
    # No pipeline imports or CLI. Execute only the exact native renderer and its two guards.
    need(hashlib.sha256(source).hexdigest() ==
         "ded239461cd8785ba395f8b44dd4c23d60d25054dcdf27f4688f70951bfdf82a")
    names = {"step_svg", "temperature_unit_compatible", "reactor_value_compatible"}
    nodes = [v for v in ast.parse(source).body if isinstance(v, ast.FunctionDef) and v.name in names]
    need(len(nodes) == len(names) and {v.name for v in nodes} == names)
    env = dict(re=re, unicodedata=unicodedata)
    exec(compile(ast.Module(nodes, []), "to_site.py", "exec", dont_inherit=True), env)
    return env["step_svg"], env["reactor_value_compatible"]


def checked_read(root, name):
    path = root / name
    need(path.resolve(strict=True) == path and path.is_relative_to(root)
         and ".." not in path.parts and path.is_file() and not path.is_symlink())
    return path.read_bytes()


def replay(record, view, read_bytes, native):
    ref = drawing_ref(record, view, read_bytes)
    need(ref and record["record_type"] == "literature_protocol"
         and record["collection"] == "reviewed_literature"
         and record["lineage"]["recipe_family"] == record["record_id"])
    draw, compatible = native
    product, = record["products"]
    need(product["sample_id"] == ref["record_id"] + "--product" and product["recipe_link"] == "explicit")
    notes = [n for n in product["notes"] if re.match(r"\s*reactor\b", n, re.I)]
    absent = "Reactor not reported in the extracted text." in record["quality"]["missing_fields"]
    need(len(notes) == int(not absent))
    vessel = None
    if notes:
        m = re.fullmatch(r"Reactor: (.+) \((?:Main PDF|Supporting information) p\.[1-9][0-9]*\)\.", notes[0])
        need(m and m[1] == m[1].strip() and compatible(m[1]))
        vessel = m[1]
    for op, item in zip(record["operations"], view["protocol_art"]["bindings"], strict=True):
        svg, caption = draw(op, vessel)
        need(svg.encode() == read_bytes("static/" + item["asset_path"]) and caption == item["caption"])
    return ref


def source_check(root, record, view):
    return replay(record, view, lambda name: checked_read(root.resolve(), name),
                  renderer(checked_read(root.resolve().parent, "tools/simple-pipeline/to_site.py")))


def rights_check(assets, required):
    # Exact authored assets only: no source-figure rights, aliases, stale or shared provenance.
    by_path = {}
    for path, (record, item, size) in required.items():
        for key in (("mattersyn", "recipe-atlas/static/" + path), ("mattersyn-site", path)):
            need(key not in by_path)
            by_path[key] = path
    seen = set()
    for asset in assets:
        deliveries = asset.get("delivery_paths", [])
        paths = {by_path[(d["repo"], d["path"])] for d in deliveries
                 if (d.get("repo"), d.get("path")) in by_path}
        if not paths:
            continue
        path, = paths
        record, item, size = required[path]
        doi = record["sources"][0]["doi"]
        need(path not in seen and 0 < size <= 8_000_000
             and asset["asset_hash"] == item["asset_sha256"]
             and asset["classification"] == "generated_artwork"
             and set(asset["rights"]) == {"status", "attribution"}
             and asset["rights"]["status"] == "not_source_derived"
             and asset["rights"]["attribution"] ==
             "NanoXtalSyn authored conceptual action diagram; no measured apparatus asserted.")
        need(len(deliveries) == 2 and all(type(d["bytes"]) is int and d["bytes"] == size for d in deliveries)
             and {(d["repo"], d["path"]) for d in deliveries} ==
             {("mattersyn", "recipe-atlas/static/" + path), ("mattersyn-site", path)})
        need(asset["source_bindings"] == [dict(doi=doi, url="https://doi.org/" + doi, locators=physical(item))]
             and type(asset["source_bindings"][0]["locators"]["page"]) is int)
        proof, = asset["provenance_bindings"]
        need(set(proof) == {"paper_id", "doi", "record_ids", "review_status", "source_record_sha256", "note"}
             and proof["note"] == "Source-extracted facts and page locators; no independent audit asserted."
             and proof["paper_id"] == record["lineage"]["source_group"] and proof["doi"] == doi
             and proof["review_status"] == "source_extracted" and proof["record_ids"] == [record["record_id"]]
             and proof["source_record_sha256"] == hashlib.sha256(
                 (json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()).hexdigest())
        seen.add(path)
    need(seen == required.keys())


def paper_check(paper, records, expected, seen):
    refs = paper.get("ac1Drawings", [])
    ids = paper.get("extractedRecordIds", [])
    wanted = [expected[rid] for rid in ids if rid in expected]
    if not wanted and "ac1Drawings" not in paper:
        return
    need(wanted and refs == wanted and not paper.get("fullDocumentReview"))
    for ref in refs:
        rid = ref["record_id"]
        need(rid not in seen and rid not in paper["reviewedRecordIds"]
             and rid not in paper["benchmarkRecordIds"] and
             records[rid]["sources"][0]["doi"].casefold() == paper["doi"].casefold())
        seen.add(rid)


def projected(source, emitted):
    # Preserve native branding and citation processing. Reject any change to the drawing scope.
    marked = {k for k, v in source.items() if "ac1_process_drawing" in v}
    need(marked == {k for k, v in emitted.items() if "ac1_process_drawing" in v})
    for key in marked:
        need(not {"figure_citations", "figure_citations_by_exact_asset"}.intersection(emitted[key]))
        need(all(source[key][k] == emitted[key][k] for k in
                 ("ac1_process_drawing", "source", "source_id", "figures", "protocol_art")))
    return marked


def audit_payload(records, source, emitted, read_bytes, native, papers, assets, encode_shard):
    marked = projected(source, emitted)
    expected, required, seen = {}, {}, set()
    for rid in sorted(marked):
        need(re.fullmatch("[a-z0-9][a-z0-9-]*", rid))
        record = records[rid]
        need(record["record_id"] == rid)
        expected[rid] = replay(record, source[rid], read_bytes, native)
        canonical = f"data/records/{rid}.json"
        side = f"data/protocol-art-bindings/{rid}.json"
        need(read_bytes("dist/" + canonical) == read_bytes(canonical)
             and read_bytes("dist/" + side) == read_bytes("static/" + side)
             and read_bytes(f"dist/data/reader/records/{rid}.json") == encode_shard(emitted[rid]))
        for item in source[rid]["protocol_art"]["bindings"]:
            path = item["asset_path"]
            svg = read_bytes("dist/" + path)
            need(path not in required and hashlib.sha256(svg).hexdigest() == item["asset_sha256"])
            required[path] = (record, item, len(svg))
    for paper in papers:
        paper_check(paper, records, expected, seen)
    need(seen == marked)
    rights_check(assets, required)
    return len(marked), len(required)


def audit_site(root, records):
    from reader_presentation_registry import load_reviewed_reader
    from build_reader_shards import encoded, load_public_view
    from figure_source_citations import _figure_assets
    source = load_reviewed_reader(root / "data/reader-presentation-reviewed.json")["records"]
    data = root / "dist/data"
    emitted = load_public_view(data)["records"]
    if not projected(source, emitted):
        return
    repo = root.parent
    policy = json.loads(checked_read(repo, "publication/public-release-policy.json"))
    raw = checked_read(repo, "publication/asset-rights-registry.json")
    need(hashlib.sha256(raw).hexdigest() == policy["asset_rights_registry_sha256"])
    papers = (json.loads(checked_read(root, p.relative_to(root))) for p in (data / "papers").glob("*.json"))
    return audit_payload({r["record_id"]: r for r in records}, source, emitted,
                         lambda name: checked_read(root, name),
                         renderer(checked_read(repo, "tools/simple-pipeline/to_site.py")),
                         papers, _figure_assets(raw), encoded)
