"""Copy an independently reviewed presentation projection, without regenerating claims.

The previous builder mixed classification logic with build output as source input.
The reviewed sidecar is now an explicit immutable source input, including Chen's
exact record/figure scopes. New contributions update and audit that sidecar first.
"""
import hashlib,json
from pathlib import Path
from asset_display import display_view
from build_reader_shards import main as write_reader_shards
from reader_presentation_registry import load_reviewed_reader, source_paths
from public_reader_registry import public_parts
from route_labels import route_label
from reader_background import attach_background, load_active_library as load_library, library_digest
from reader_brand_projection import project_reader_branding
from figure_source_citations import attach_figure_citations, legacy_figure_citations, published_bibliography, published_exact_crop_bibliography, reader_figure_citation_parts
ROOT=Path(__file__).resolve().parents[1]

def validate_reader_view(rid,view):
    # The browser consumes per-record figure objects, not figures_by_source.
    # An explicit empty list is valid; a missing field otherwise silently hides
    # reviewed figures while the source-level gallery remains populated.
    if not isinstance(view.get('figures'),list):
        raise ValueError('Reader requires an explicit per-record figure list: '+rid)
    if any(not isinstance(f,dict) or not f.get('id') for f in view['figures']):
        raise ValueError('Reader figures must be complete objects, not ID references: '+rid)
    if not isinstance(view.get('scopeLabel'),str) or not view['scopeLabel'].strip():
        raise ValueError('Reader requires a visible source/sample scope: '+rid)

def main():
    source=ROOT/'data/reader-presentation-reviewed.json'
    if not source.is_file():raise SystemExit('Missing reviewed Reader sidecar; do not regenerate it from an older classification table.')
    data=load_reviewed_reader(source)
    records={p.stem:json.loads(p.read_text(encoding='utf-8-sig'))for p in (ROOT/'data/records').glob('*.json')}
    for rid,view in data['records'].items():
        if rid not in records:raise ValueError('Unknown Reader record: '+rid)
        if view['source_id']!=records[rid]['lineage']['source_group']:raise ValueError('Reader source mismatch: '+rid)
        validate_reader_view(rid,view)
    hubs={p.stem:json.loads(p.read_text(encoding='utf-8-sig'))for p in (ROOT/'dist/data/materials').glob('*.json')}
    if set(hubs)!=set(data['materials']):raise ValueError('Reviewed Reader material set differs from rebuilt atlas')
    for hid,view in data['materials'].items():
        if view['record_ids']!=hubs[hid]['record_ids']:raise ValueError('Reviewed Reader method scope differs: '+hid)
        if not set(view['record_ids']).issubset(data['records']):raise ValueError('Missing Reader method: '+hid)
    target=ROOT/'dist/data/reader-presentation.json';target.parent.mkdir(parents=True,exist_ok=True)
    view=display_view(data,ROOT,'reader-private-asset-provenance.json')
    # Records whose method is the generic extraction phrase get a route name derived
    # from their own steps and materials (route_labels.py); the record is unchanged.
    labels={rid:route_label(records[rid]) for rid,entry in view['records'].items() if not entry.get('method_label')}
    labels={rid:label for rid,label in labels.items() if label}
    # A labelled copy is a new object, so the unchanged-bytes shortcut below never applies to it.
    if labels:view={**view,'records':{rid:({**entry,'method_label':labels[rid]} if rid in labels else entry) for rid,entry in view['records'].items()}}
    # Authored general background is a display projection, not a source claim.
    view,background_coverage=attach_background(view,records,load_library(ROOT))
    background_coverage['library_sha256']=library_digest(ROOT)
    (target.parent/'reader-background-coverage.json').write_text(json.dumps(background_coverage,sort_keys=True)+'\n',encoding='utf-8',newline='\n')
    view=project_reader_branding(view)
    bibliography=published_bibliography(ROOT)
    assets, exact_bibliography, dates, origins=published_exact_crop_bibliography(ROOT)
    cited_view=attach_figure_citations(view,records,bibliography,assets,exact_bibliography,dates,origins)
    legacy=legacy_figure_citations(ROOT,bibliography,exact_bibliography,dates)
    (target.parent/'source-figure-display-bibliography-v1.json').write_text(
        json.dumps({'schema':'nanoxtalsyn-legacy-figure-citations/1','assets':legacy},
                   ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8',newline='\n')
    from ac1_protocol import projected
    projected(data['records'], view['records'])
    projected(data['records'], cited_view['records'])
    legacy_raw=source.read_bytes() if view is data and len(source_paths(source))==1 else (json.dumps(view,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
    payloads=public_parts(view,legacy_raw)
    for name,raw in payloads.items():(target.parent/name).write_bytes(raw)
    # Per-record and per-material files for the page loaders (build_reader_shards.py).
    write_reader_shards(ROOT)
    citation_dir=target.parent/'reader/figure-citations'
    citation_dir.mkdir()
    for prefix, payload in reader_figure_citation_parts(cited_view).items():
        (citation_dir/(prefix+'.json')).write_text(
            json.dumps(payload,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8',newline='\n')
    print(json.dumps({'reader_projection_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'records':len(data['records']),'materials':len(data['materials']),'route_labels_added':len(labels),'scientific_values_modified':False,'chemical_intuition':background_coverage}))
if __name__=='__main__':main()
