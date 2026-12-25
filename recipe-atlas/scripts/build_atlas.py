"""Aggregate source-level reader hubs; never promote indexed papers to training records."""
import json,re,hashlib
from pathlib import Path
from review_scope import source_review_scope, reviewed_page_count, pending_variants
from route_labels import route_label, completeness, reader_sort_key
from method_families import build_method_families
from method_search_projection import method_search
from method_family_projection import compact_method_families
from reader_presentation_registry import load_reviewed_reader
from material_names import common_name
ROOT=Path(__file__).resolve().parents[1]
SYMBOLS=set('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og'.split())
NAMES={'CdSe/ZnS':'Cadmium selenide / zinc sulfide core/shell','ZnS':'Zinc sulfide · shell-component context','CdSe/ZnSe':'Cadmium selenide / zinc selenide · coated dots and composite films','Si/SiOx':'Surface-oxidized silicon nanocrystal colloids','Si':'Silicon · cores and substrates','Ge/Si':'Germanium quantum dots on silicon','Ge':'Germanium · source-specific particles and component contexts','SiOx':'Silicon oxide surface layer · stoichiometry unresolved','CdSe':'Cadmium selenide','CdS':'Cadmium sulfide','CoFe2O4':'Cobalt ferrite','CoO':'Cobalt(II) oxide','CoO/CoFe2O4':'Cobalt oxide / cobalt ferrite core–shell','ZnO':'Zinc oxide','InP':'Indium phosphide','CsPbBr3':'Caesium lead bromide','PbS':'Lead sulfide','CdSe/CdS':'Cadmium selenide / cadmium sulfide core/shell','Ir':'Iridium','Fe–O':'Iron oxide · phase and stoichiometry unresolved','Fe3O4':'Magnetite','Fe2O3':'Iron(III) oxide'}
NAMES['InAs']='Indium arsenide'
NAMES['Ag/Si']='Silver nanocrystals on silicon'
NAMES['Ag']='Silver nanocrystals'
NAMES['Pt']='Platinum nanocrystals'
NAMES['PbSe']='Lead selenide nanocrystals and assemblies'
NAMES['FePt/CdS']='Iron–platinum / cadmium sulfide heterodimers'
NAMES['FePt']='Iron–platinum · heterodimer-component context'
NAMES['In66Si100Al92O384']='Indium nanoclusters in zeolite X · nominal In66-X'
NAMES['In']='Indium · zeolite-hosted nanocluster component'
NAMES['SnO2']='Tin dioxide colloids'
NAMES['Mn:ZnO']='Manganese-doped zinc oxide nanocrystals and films'
NAMES['ZnO:Co']='Cobalt-doped zinc oxide quantum dots'
NAMES['ZnO:Ni']='Nickel-doped zinc oxide quantum dots'
NAMES['CdTe/MWNT']='Cadmium telluride quantum dots on multiwalled carbon nanotubes'
NAMES['CdTe']='Cadmium telluride · heterostructure-component context'
NAMES['MWNT']='Multiwalled carbon nanotubes · host-component context'
# Source-reviewed acronym: a carbon nanotube host, not an elemental formula.
COMPONENT_ELEMENTS={'MWNT':['C'],'FAPbI3':['C','H','N','Pb','I'],'SiOx':['Si','O']}
# Watt et al. (10.1039/b406060a): named polymer component, not a repeat-unit formula.
COMPONENT_ELEMENTS['MEH-PPV']=['C','H','O']
NAMES['FAPbI3']='Formamidinium lead iodide quantum dots'
NAMES['La2(MoO4)3:Yb,Er']='Ytterbium/erbium-codoped lanthanum molybdate'
NAMES['PbS/glass']='PbS quantum dots in multicomponent oxide glass'
NAMES['CdS/SiO2']='CdS nanocrystals in mesoporous silica'
NAMES['SiO2']='Mesoporous silica films'
NAMES['CdS/HgS/CdS']='CdS/HgS quantum-dot quantum wells'
NAMES['HgS']='Mercury sulfide · quantum-well component'
NAMES['CdSe/ZnS/siloxane']='Siloxane-coated CdSe/ZnS quantum dots'
NAMES['CdS/polymer']='Cadmium sulfide nanocrystals in chelate polymer microparticles'
NAMES['CoNi2S4']='Cobalt–nickel thiospinel nanocrystals'
NAMES['NAT-CQDs']='Biomass-derived amine-functionalized carbon quantum dots'
NAMES['CdS/PbS']='Cadmium sulfide / lead sulfide heterojunctions · nanorod and planar architectures'
NAMES['Ag2S']='Silver sulfide nanocrystals'
NAMES['CuFeS2']='Copper iron sulfide nanocrystals'
NAMES['CdSe/CdS/ZnS']='Cadmium selenide / cadmium sulfide / zinc sulfide core/shell'
NAMES['CdSe/ZnS/CdS']='Cadmium selenide / zinc sulfide / cadmium sulfide core/shell'

# Historical material URLs used the source's monolayer counts as if they were
# formula subscripts. Keep those links resolving to phase-level material hubs.
MATERIAL_FORMULA_ALIASES={
    'CdSe/CdS4':'CdSe/CdS',
    'CdSe/CdS/ZnS/CdS/ZnS':'CdSe/CdS/ZnS',
    'CdSe/CdS2/ZnS2':'CdSe/CdS/ZnS',
    'CdSe/CdS3/ZnS':'CdSe/CdS/ZnS',
    'CdSe/ZnS/CdS3':'CdSe/ZnS/CdS',
    'CdSe/ZnS4':'CdSe/ZnS',
    'CdSe/CdS2/ZnS/CdS':'CdSe/CdS/ZnS',
}

def read(p):return json.loads(p.read_text(encoding='utf-8'))
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8',newline='\n')
def slug(f):return re.sub('[^a-z0-9]+','-',f.lower()).strip('-')+'-'+hashlib.sha256(f.encode()).hexdigest()[:6]
def material_alias_ids(formula):return sorted(slug(old) for old,new in MATERIAL_FORMULA_ALIASES.items() if new==formula)
def synthesis_route(r):
    role=r.get('reader_role')
    return (r['collection']=='reviewed_literature' and r['record_type'] in {'literature_protocol','protocol_variant','experiment'}
            and r['quality']['review_status'] in ('source_reviewed','source_extracted')
            and (role=='synthesis_route' or (role is None and 'precursor_selection' in r['quality']['requested_tasks']))
            and any(o['stage']=='synthesis' for o in r['operations']))

def material_elements(r):
    formula=r['material']['formula']
    elements=r['material'].get('elements') or COMPONENT_ELEMENTS.get(formula,re.findall('[A-Z][a-z]?',formula))
    if synthesis_route(r) and (not elements or not set(elements)<=SYMBOLS):
        raise ValueError(f"Reviewed synthesis route {r['record_id']} needs an explicit valid element list for material {formula!r}; it must not disappear from the atlas.")
    return elements

def direct_material_element_index(records):
    # A declared direct material can resolve its exact component identity even
    # when the label is an acronym. Collect before linking, independent of order.
    elements_by_formula={}
    for record in records:
        if synthesis_route(record):
            elements_by_formula.setdefault(record['material']['formula'],set()).update(material_elements(record))
    return {formula:sorted(elements) for formula,elements in elements_by_formula.items()}

def component_elements(component,direct_elements):
    elements=COMPONENT_ELEMENTS.get(component,re.findall('[A-Z][a-z]?',component))
    if not elements or not set(elements)<=SYMBOLS:
        elements=direct_elements.get(component,[])
    return elements

def component_contribution_role(architecture):
    if architecture=='phase_mixture':return 'component_of_phase_mixture'
    if architecture in ('core_shell','heterostructure'):return 'component_of_heterostructure'
    return 'component_of_product_system'

def component_scope_note(architectures):
    architectures=set(architectures or [])
    if 'phase_mixture' in architectures:
        if architectures=={'phase_mixture'}:
            return 'This material is a source-reported phase component in source-defined phase mixtures below. The phase-mixture association does not establish a within-particle heterostructure; these are not standalone pure-material syntheses.'
        return 'This material is a component of source-reviewed product systems below. Phase-mixture links identify co-reported phases and do not establish a within-particle heterostructure; these are not standalone pure-material syntheses.'
    if architectures and architectures <= {'core_shell','heterostructure'}:
        return 'This material is a component of the explicitly named heterostructures below; these are not standalone pure-material syntheses.'
    return 'This material is a component of the source-defined product systems below; these are not standalone pure-material syntheses. Component membership alone does not establish a within-particle arrangement.'
from ac1_protocol import drawing_ref


def main():
    source=ROOT/'data/corpus/library-source.json'
    corpus=read(source) if source.exists() else {'summary':{},'papers':[]}
    records=[read(p) for p in sorted((ROOT/'data/records').glob('*.json'))]
    scope_by_source={p['source_group']:p for p in read(ROOT/'data/inventory-evidence.json')['per_paper']}
    pending_by_doi={p['doi'].lower():pending_variants(p) for p in scope_by_source.values()}
    direct_elements=direct_material_element_index(records)
    full_reviews={c['doi'].lower():c for c in [read(p) for p in (ROOT/'data/paper-reviews').glob('*.json')]}
    papers={p['doi'].lower():p for p in corpus['papers'] if p.get('doi') and p['coverage']['localDocumentCount']>0}
    materials={}
    reader_views=load_reviewed_reader(ROOT/'data/reader-presentation-reviewed.json')
    method_labels={rid:view['method_label'] for rid,view in reader_views['records'].items() if view.get('method_label')}
    def ensure(formula,elements):
        if not elements or not set(elements)<=SYMBOLS:return None
        if formula not in materials:materials[formula]={'id':slug(formula),'alias_ids':material_alias_ids(formula),'formula':formula,'name':NAMES.get(formula) or common_name(formula),'elements':list(dict.fromkeys(elements)),'url':'cdse.html' if formula=='CdSe' else 'material.html?id='+slug(formula),'record_ids':set(),'direct_record_ids':set(),'paper_dois':set(),'mentioned_paper_dois':set(),'architectures':set(),'component_architectures':set()}
        return materials[formula]
    if any('ac1Drawings' in p for p in papers.values()):
        raise ValueError('Reserved drawing index')
    for r in records:
        f=r['material']['formula'];els=material_elements(r)
        primary=next(s for s in r['sources'] if s['id']==r['lineage']['source_group']);doi=primary['doi'].lower()
        if doi not in papers:papers[doi]={'id':'paper-'+hashlib.sha256(doi.encode()).hexdigest()[:20],'doi':doi,'doiUrl':primary['url'],'title':primary['title'],'year':primary['year'],'documentIds':[],'coverage':{'localDocumentCount':None,'mainDocumentAvailable':True,'supportingDocumentAvailable':None,'extractionStatusCounts':{}},'materialTitleMentions':[],'titleComponentSystems':[]}
        papers[doi]['title']=primary['title'];papers[doi]['year']=primary['year'];papers[doi]['titleVerifiedFromSelectedRecord']=True
        papers[doi].setdefault('reviewedRecordIds',[])
        if r['collection']=='reviewed_literature' and r['quality']['review_status']=='source_reviewed':papers[doi]['reviewedRecordIds'].append(r['record_id'])
        papers[doi].setdefault('extractedRecordIds',[])
        if r['quality']['review_status']=='source_extracted':papers[doi]['extractedRecordIds'].append(r['record_id'])
        papers[doi].setdefault('benchmarkRecordIds',[])
        if r['collection']=='published_benchmark':papers[doi]['benchmarkRecordIds'].append(r['record_id'])
        drawing = drawing_ref(r, reader_views['records'].get(r['record_id'], {}),
                              lambda name: (ROOT / name).read_bytes())
        if drawing is not None:
            if not synthesis_route(r) or doi in full_reviews:
                raise ValueError('Ineligible AC1 context')
            papers[doi].setdefault('ac1Drawings', []).append(drawing)
        if not synthesis_route(r):continue
        m=ensure(f,els)
        if m is None:continue
        m['record_ids'].add(r['record_id']);m['direct_record_ids'].add(r['record_id']);m['architectures'].add(r['material'].get('architecture','single_material'));m['paper_dois'].add(doi)
        for component in r['material'].get('components',[f]):
            c=ensure(component,component_elements(component,direct_elements))
            if c:
                c['record_ids'].add(r['record_id']);c['paper_dois'].add(doi)
                if component != f:c['component_architectures'].add(r['material'].get('architecture','single_material'))
    # Title matches remain library search metadata. They cannot create material
    # pages or attach a paper to a synthesis contribution.
    byid={r['record_id']:r for r in records};library=[]
    scores={rid:completeness(r) for rid,r in byid.items()}
    for doi,p in papers.items():
        p['reviewedRecordIds']=list(dict.fromkeys(p.get('reviewedRecordIds',[])));p['benchmarkRecordIds']=list(dict.fromkeys(p.get('benchmarkRecordIds',[])))
        p['extractedRecordIds']=list(dict.fromkeys(p.get('extractedRecordIds',[])))
        p['reviewStatus']='selected_recipes_reviewed' if p['reviewedRecordIds'] else 'source_extracted' if p['extractedRecordIds'] else 'published_benchmark' if p['benchmarkRecordIds'] else 'indexed_awaiting_review'
        review=full_reviews.get(doi)
        pending=pending_variants(review) if review and 'pending_variants' in review else pending_by_doi.get(doi,[])
        if pending:p['pending_variants']=pending
        p['fullDocumentReview']=None
        if review:
            scope=source_review_scope(review)
            p['reviewStatus']=scope['review_status']
            p['fullDocumentReview']={'id':review['paper_id'],'url':'paper-review.html?id='+review['paper_id'],'scope':scope['scope'],'label':scope['label'],'si_status':scope['si_status'],'main_status':scope['main_status'],'pages':reviewed_page_count(review),'figures':len(review['figures']),'independent_audit':review.get('independent_audit','pending')}
        p['materials']=sorted({f for f,m in materials.items() if doi in m['paper_dois']})
        # Preserve the automatic indexing result as historical scope metadata;
        # current review and contribution statuses follow the reviewed records.
        p['indexingStageStatus']={k:p[k] for k in ['recipeCurationStatus','materialContributionStatus'] if k in p}
        p['recipeCurationStatus']='source_reviewed_records' if p['reviewedRecordIds'] else 'source_extracted_records' if p['extractedRecordIds'] else 'published_benchmark' if p['benchmarkRecordIds'] else 'not_curated_by_this_pipeline'
        p['materialContributionStatus']='verified_synthesis_contribution' if p['materials'] and p['reviewedRecordIds'] else 'source_extracted_contribution' if p['materials'] and p['extractedRecordIds'] else 'no_verified_synthesis_contribution'
        p['candidateMaterialMentions']=sorted({x['formula'] for x in p.get('materialTitleMentions',[])})
        write(ROOT/'dist/data/papers'/(p['id']+'.json'),p)
        library.append({k:p.get(k) for k in ['id','doi','doiUrl','title','year','coverage','materials','candidateMaterialMentions','reviewStatus','reviewedRecordIds','extractedRecordIds','benchmarkRecordIds','titleMetadata','fullDocumentReview']})
        if p.get('pending_variants'):library[-1]['pending_variants']=p['pending_variants']
    index=[]
    for f,m in materials.items():
        def reader_order(rid):
            rec=byid[rid];review=full_reviews.get(rec['sources'][0]['doi'].lower(),{})
            ordered=[x for item in review.get('recipe_inventory',[]) for x in item.get('record_ids',[])]
            return reader_sort_key(rec,rid in m['direct_record_ids'],scores[rid],(rec['sources'][0].get('year') or 9999,ordered.index(rid) if rid in ordered else 9999,rid))
        related=[byid[x] for x in sorted(m['record_ids'],key=reader_order)];m['record_ids']=sorted(m['record_ids']);m['direct_record_ids']=sorted(m['direct_record_ids']);m['architectures']=sorted(m['architectures']);m['component_architectures']=sorted(m['component_architectures'])
        m['reviewed_records']=sum(r['quality']['review_status']=='source_reviewed' for r in related)
        m['source_extracted_records']=sum(r['quality']['review_status']=='source_extracted' for r in related)
        m['route_records']=len(related)
        m['publication_status']='verified_synthesis_contribution' if m['reviewed_records'] else 'source_extracted_contribution'
        m['component_only']=not bool(m['direct_record_ids'])
        m['scope_note']=component_scope_note(m['component_architectures']) if m['component_only'] else 'Each method retains source locators and missing information. Title-only matches are excluded from this page.'
        if f == 'CoFe2O4' and not m['component_only']:
            m['scope_note']='This page combines direct standalone CoFe2O4 Method-A routes with a separately scoped CoFe2O4 shell contribution in the CoO/CoFe2O4 composite. Shell structure and property observations remain attached to that composite sample and are not relabeled as results for the standalone nanocrystals.'
        m['benchmark_records']=sum(r['collection']=='published_benchmark' for r in related);m['paper_count']=len(m['paper_dois'])
        m['papers']=[]
        for p in library:
            if p['doi'] not in m['paper_dois']:continue
            contribution=dict(p)
            contribution['reviewedRecordIds']=[rid for rid in p['reviewedRecordIds'] if rid in m['record_ids']]
            contribution['extractedRecordIds']=[rid for rid in p['extractedRecordIds'] if rid in m['record_ids']]
            contribution['benchmarkRecordIds']=[rid for rid in p['benchmarkRecordIds'] if rid in m['record_ids']]
            contribution['reviewStatus']=p['reviewStatus'] if p['fullDocumentReview'] else 'selected_recipes_reviewed' if contribution['reviewedRecordIds'] else 'source_extracted' if contribution['extractedRecordIds'] else 'published_benchmark' if contribution['benchmarkRecordIds'] else 'indexed_awaiting_review'
            m['papers'].append(contribution)
        m['records']=[{'record_id':r['record_id'],'title':r['title'],'formula':r['material']['formula'],'method':r['method'],'record_type':r['record_type'],'is_synthesis_route':synthesis_route(r),'collection':r['collection'],'review_status':r['quality']['review_status'],**({'method_label':route_label(r)} if route_label(r) else {}),'doi':r['sources'][0]['doi'],'year':r['sources'][0]['year'],'page_url':'records/'+r['record_id']+'.html','architecture':r['material'].get('architecture','single_material'),'contribution_role':'direct_material' if r['record_id'] in m['direct_record_ids'] else component_contribution_role(r['material'].get('architecture','single_material'))} for r in related]
        m['method_families']=compact_method_families(build_method_families(related,f,method_labels))
        for row in m['records']:
            row.update(method_search(byid[row['record_id']]))
            if papers[row['doi'].lower()].get('pending_variants'):row['pending_variants']=papers[row['doi'].lower()]['pending_variants']
        m['experimental_series']=[{'record_id':r['record_id'],'title':r['title'],'doi':r['sources'][0]['doi'],'year':r['sources'][0]['year'],'page_url':'records/'+r['record_id']+'.html','scope':'Published recipe parameters and optical outcomes; row-specific particle structure and complete preparation are not supplied.'} for r in records if r['collection']=='published_benchmark' and r['material']['formula']==f]
        # Supporting evidence is explicitly curated per material, never inferred
        # from a paper title or promoted into a synthesis route.
        evidence_ids=set(m['record_ids']);m['evidence_scope_notes']=[]
        for doi in sorted(m['paper_dois']):
            review=full_reviews.get(doi,{})
            for rid in review.get('material_evidence_records',{}).get(f,[]):
                assert rid in byid, f'Unknown material evidence record: {rid}'
                record=byid[rid]
                assert record['quality']['review_status'] in ('source_reviewed','source_extracted')
                assert any(s['doi'].lower()==doi for s in record['sources'])
                evidence_ids.add(rid)
            note=review.get('material_evidence_scope_notes',{}).get(f)
            if note:m['evidence_scope_notes'].append(note)
        m['evidence_records']=[{'record_id':rid,'record_type':byid[rid]['record_type'],'collection':byid[rid]['collection']} for rid in sorted(evidence_ids)]
        m['paper_dois']=sorted(m['paper_dois']);m['mentioned_paper_dois']=sorted(m['mentioned_paper_dois'])
        write(ROOT/'dist/data/materials'/(m['id']+'.json'),m)
        index.append({k:m[k] for k in ['id','alias_ids','formula','name','elements','url','reviewed_records','source_extracted_records','route_records','benchmark_records','paper_count','architectures','component_architectures','publication_status','component_only']})
    summary=corpus['summary'];coverage=f"{len(index)} material and component pages with source-linked synthesis contributions. Explore contributing papers in the Source library."
    write(ROOT/'dist/data/materials-index.json',{'schema_version':'1.0','materials':index,'coverage':coverage})
    write(ROOT/'dist/data/library-index.json',{'summary':summary,'papers':library,'local_paper_groups':len(library),'scope':'Paper and supplement matching and material mentions are candidates until independently reviewed. Selected reviewed recipes do not imply full-paper curation.'})
    # Remove obsolete generated shards after the complete replacement registry exists.
    for folder,valid in [('materials',{m['id'] for m in index}),('papers',{p['id'] for p in library})]:
        directory=(ROOT/'dist/data'/folder).resolve()
        assert directory.is_relative_to((ROOT/'dist/data').resolve())
        for path in directory.glob('*.json'):
            if path.stem not in valid:path.unlink()
    print(f'Built {len(index)} material hubs and {len(library)} local paper records; training records remain independently gated.')
if __name__=='__main__':main()
