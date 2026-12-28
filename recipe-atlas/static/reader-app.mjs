import {mountProcessDrawing} from './recipe-process-drawing.mjs?v=0.56.2-0b833bb2626a';
import {readInternalIndex} from './internal-catalog-transport.mjs?v=0.56.0-index1';
import {formulaFieldText,READER_COPY} from './source-field-copy.mjs?v=0.45.0';
import {chooseMethodRecord,validateMethodFamilies} from './method-families.mjs?v=0.44.0';
import {mountReaderMethodChooser,revealSelectedRecipe} from './compact-method-chooser.mjs?v=0.53.0';
import {appendFigureCaptions,appendFigureCitation,figureCaptionTexts,withReaderFigureCitations} from './figure-captions.mjs?v=0.56.0';
import {installReaderHashNavigation,applyReaderFragment} from './reader-navigation.mjs';
import {renderPendingVariants,PENDING_BADGE,pendingVariants} from './pending-variants.mjs';
import {resolveMaterialEntry} from './material-aliases.mjs';
import {mountWuContext} from './wu2008-reader-context.mjs';
import {el,link,button,badge,section,disclosure,siteURL,recordURL,human,isEquipment,shortMethod,sourceURL,figureMatchesCategory,sourceFigureRows,componentScopeLabel} from './reader-utils.mjs?v=0.41.9';

import {quantityValue} from './quantity-value.mjs';

import {chemicalRegistry,chemicalEntry,chemicalImage,chemicalCardPicture,openChemical,hasRotatableChemicalModel,chemicalButtonLabel,chemicalDisplayCaption} from './chemical-viewer.mjs?v=0.56.0';

import {mountProtocol} from './protocol-visuals.mjs?v=0.56.2-0b833bb2626a';

import {mountReaderStructures} from './reader-structures.mjs?v=0.56.0';

import {figureDeliveryURL} from './figure-delivery.mjs?v=0.56.0';
import {loadReaderPresentations,loadReaderRecordPresentation} from './reader-presentation-loader.mjs?v=0.56.0';
const cache=new Map();

function json(path){if(path==='data/reader-presentation.json')return loadReaderPresentations(siteURL(path));if(!cache.has(path))cache.set(path,fetch(siteURL(path),{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Unavailable '+path);return path==='assets/chemical-registry/solution-components.json'?readInternalIndex(r,path):r.json();}));return cache.get(path);}

// Per-page Reader slices written by build_reader_shards.py. A material page loads its
// material's method labels and then, for each record it opens, only that record's view;
// record pages also load the record -> material index. The record Data view reads the
// same per-record presentation, rather than fetching a second site-wide copy.
function fetchJSON(path){return fetch(siteURL(path),{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Unavailable '+path);return r.json();});}
let readerIndexPromise;
export function readerPresentations(withIndex,load=fetchJSON,combined=()=>json('data/reader-presentation.json')){const presentations={records:{},materials:{}};if(!withIndex)return Promise.resolve(presentations);readerIndexPromise??=load('data/reader/index.json');return readerIndexPromise.then(index=>{for(const [rid,mids] of Object.entries(index.record_materials||{})){presentations.records[rid]={};for(const mid of mids)(presentations.materials[mid]??={record_ids:[]}).record_ids.push(rid);}return presentations;},()=>combined());}
// Started only when awaited, so unopened records are never fetched.
function lazy(start){let promise;return {then(ok,fail){return (promise??=start()).then(ok,fail);}};}
export async function attachReaderSlices(presentations,materialId,recordIds,load=fetchJSON,store=cache,combined=()=>json('data/reader-presentation.json')){
 // A record outside every material page has no material file and no method labels.
 const slice=materialId?await load('data/reader/materials/'+materialId+'.json').catch(()=>null):{method_labels:{}};
 // A build without the per-page files still works from the combined presentation.
 if(!slice){const all=await combined();Object.assign(presentations.records,all.records||{});Object.assign(presentations.materials,all.materials||{});if(all.representation!=='record_and_material_reader_shards')return;}
 for(const [rid,label] of Object.entries(slice?.method_labels||{}))presentations.records[rid]={...presentations.records[rid],method_label:label};
 for(const rid of new Set(recordIds)){const path='data/records/'+rid+'.json',earlier=store.get(path);
  const presented=()=>load===fetchJSON?loadReaderRecordPresentation(rid):load('data/reader/records/'+rid+'.json');
  store.set(path,lazy(()=>Promise.all([earlier??load(path),presented().then(view=>{if(view)presentations.records[rid]=view;},()=>{})]).then(([record])=>record)));}
}
export async function reviewedProtocolArt(r){
 if(typeof r?.record_id!=='string')return null;
 const binding=(await loadReaderRecordPresentation(r.record_id))?.protocol_art;
 if(!binding||binding.record_id!==r.record_id||!Array.isArray(binding.bindings)||!binding.bindings.every(item=>item&&typeof item==='object'))return null;
 return binding;
}

export function formatQuantity(q){if(!q)return 'Not reported';const v=quantityValue(q),unit=({degC:'°C',uL:'µL',umol:'µmol',angstrom:'Å',um:'µm',uM:'µM',volume_parts:'volume parts',mass_percent:'wt%',volume_percent:'vol%'})[q.unit]||q.unit||'';if(v===null)return q.raw_text||q.qualifier||'Not reported';return (q.approximate?'≈':'')+v+(unit?' '+unit:'')+(['inferred','estimated','assumed'].includes(q.status)?' ('+q.status+')':'');}

function quantities(rows,compact=true,record=null){const dl=el('dl');for(const [key,q] of rows){const div=el('div');const separator=key.indexOf(':');const operationIndex=separator>=0?(record?.operations||[]).findIndex(o=>o.id===key.slice(0,separator)):-1;const label=operationIndex>=0?'Step '+(operationIndex+1)+' · '+human(key.slice(separator+1)):human(key);div.append(el('dt',label),el('dd',formatQuantity(q)));if(!compact&&q.qualifier&&quantityValue(q)!==null)div.append(el('small',q.qualifier));if(!compact&&q.basis)div.append(el('small',q.basis));dl.append(div);}return dl;}

const normal=s=>String(s||'').toLowerCase().replace(/[^a-z0-9]/g,'');
const shortSourceAuthor=authors=>{const first=String(authors||'').split(/[,;]/)[0].trim();return first?(/\bet al\.?$/i.test(first)?first:first+' et al.'):'Source';};

const safeText=v=>typeof v==='string'?v:v?.text||v?.value||v?.note||'';

// The generic extraction phrases are not route names; the reader shows no method label instead.
export const GENERIC_METHOD=/^\s*(?:synthesis as described in the source|other)\s*$/i;
// Exact synonyms shown under one name. Any other method text is shown as recorded.
export const METHOD_SYNONYMS=Object.freeze({'mbe':'Molecular beam epitaxy','molecular beam epitaxy':'Molecular beam epitaxy','molecular-beam epitaxy':'Molecular beam epitaxy','solid source mbe':'Solid-source molecular beam epitaxy','solid source molecular beam epitaxy':'Solid-source molecular beam epitaxy','solid-source molecular beam epitaxy':'Solid-source molecular beam epitaxy','mocvd':'Metal-organic chemical vapor deposition','metal organic chemical vapor deposition':'Metal-organic chemical vapor deposition','metal-organic chemical vapor deposition':'Metal-organic chemical vapor deposition','metalorganic chemical vapor deposition':'Metal-organic chemical vapor deposition','movpe':'Metal-organic vapor phase epitaxy','cvd':'Chemical vapor deposition','pld':'Pulsed laser deposition','silar':'Successive ionic layer adsorption and reaction','hot injection':'Hot injection','hot-injection':'Hot injection','heat-up':'Heat-up','heat up':'Heat-up','sol-gel':'Sol-gel','sol–gel':'Sol-gel','sol gel':'Sol-gel'});
// Method label for a record: a presentation or route label (derived at build time from the
// record's own steps) wins; otherwise the recorded method, without the generic phrases.
export function displayMethod(method,label){const text=String(label||'').trim()||shortMethod(method||'').trim();if(!text||GENERIC_METHOD.test(text))return '';return METHOD_SYNONYMS[text.toLowerCase()]||text;}
export function methodBadges(r,presentation={}){
 const badges=el('div',undefined,'reader-badges');
 {const label=displayMethod(r.method,presentation.method_label);if(label)badges.append(badge(label));}badges.append(badge((r.sources[0].year??'Year unverified')+' · '+shortSourceAuthor(r.sources[0].authors),'scope'));
 return badges;
}


function installStyle(){if(document.querySelector('link[data-reader-css]'))return;const style=el('link');style.rel='stylesheet';style.href=siteURL('reader.css?v=0.53.0');style.dataset.readerCss='true';document.head.append(style);}
function appendChemicalHeader(card,role,name,entry,rawFormula,r,cardImage) {
 // Registry identity only; no inference from a partial name or from a recipe.
 // NIST Chemistry WebBook, CAS 13465-10-6 (Hill formula ClIn).
 const monochloride=entry?.id==='name-card-indium-i-chloride' && entry?.name==='Indium(I) chloride';
 if(monochloride && [entry.displayFormula,entry.formula,rawFormula].every(v=>formulaFieldText(v)==='Not reported')){
   entry={...entry,formula:'InCl',displayFormula:'InCl'};
 }
 const formula=[entry?.displayFormula,entry?.formula,rawFormula].map(formulaFieldText)
   .find(v=>typeof v==='string' && v!=='Not reported');
 const showFormula=target=>{
   // Subscript atom/group counts only, not hydrate coefficients, charges or names.
   if(!formula)return;
   if(!/^(?:[A-Z][a-z]?|[()\[\]·.0-9+−-])+$/.test(formula)){target.textContent=formula;return;}
   let end=0;
   // Fe3+ and [Fe(CN)6]3- have a charge magnitude, unlike NH4+.
   const charge=formula.match(/^(?:[A-Z][a-z]?|\[.*\])(\d+)[+−-]$/);
   const chargeStart=charge?formula.length-1-charge[1].length:-1;
   for(const m of formula.matchAll(/(?<=[A-Za-z)\]])\d+/g)){
     if(m.index===chargeStart)continue;
     target.append(formula.slice(end,m.index),el('sub',m[0]));end=m.index+m[0].length;
   }
   target.append(formula.slice(end));
 };
 card.classList.add('reader-aligned-chemical');
 card.append(el('small',role),el('h3',name));
 if(formula){const line=el('div',undefined,'reader-formula');showFormula(line);
   if(monochloride && formula==='InCl')line.title='Reference formula: NIST Chemistry WebBook, CAS 13465-10-6';
   card.append(line);}
 const art=el('div',undefined,'reader-chemical-art'),fallback=el('span',undefined,'reader-art-fallback');
 if(formula)showFormula(fallback);else fallback.textContent='No drawing available';
 art.append(fallback);
 if(entry)art.append(chemicalCardPicture(entry,name+' reference drawing',()=>{const img=cardImage(entry);img.alt=name+' chemical structure';return img;}));
 const control=entry?button(chemicalButtonLabel(entry),()=>openChemical(entry),'molecule-link'):link('View source details',recordURL(r.record_id)+'#precursors','molecule-link');
 card.append(art,control);
}
async function precursors(host,r,presentation={}){

 const [data,thumbs,stockBindings]=await Promise.all([chemicalRegistry(r.record_id),json('data/chemical-thumbnail-map.json'),json('data/reader-stock-bindings.json')]);if(!host.isConnected)return;function cardImage(entry){const img=chemicalImage(entry),item=thumbs.entries[entry.id];if(item?.thumbnail_path)img.src=siteURL(item.thumbnail_path);return img;}const chemicals=r.materials.filter(m=>!isEquipment(m)),grid=el('div',undefined,'reader-chemicals');

 for(const m of chemicals){const card=el('article',undefined,'reader-chemical');card.dataset.materialId=m.id;const entry=chemicalEntry(data,r.record_id,m.id);appendChemicalHeader(card,human(m.role),m.name,entry,m.formula,r,cardImage);
  const facts=el('div',undefined,'reader-chemical-facts');

  const qs=Object.entries(m.quantities||{}),known=qs.filter(([,q])=>quantityValue(q)!==null);known.sort(([a],[b])=>Number(/purity|grade/.test(a))-Number(/purity|grade/.test(b)));facts.append(quantities(known.slice(0,3),true,r));

  if(qs.length>3||qs.some(([,q])=>quantityValue(q)===null||q.qualifier||q.basis))facts.append(disclosure('All quantities and specifications',quantities(qs,false,r)));

  const charge=presentation.precursor_card_quantities?.[m.id];if(charge)facts.append(el('p',charge.label||'Source-reported charge','reader-note'),quantities(Object.entries(charge.quantities||{}).map(([key,q])=>[(charge.source_operation_id?charge.source_operation_id+':':'')+key,q]),false,r));

  const notes=(m.notes||[]).map(safeText).filter(Boolean),storage=notes.filter(x=>/stor|drybox|dry box/i.test(x));for(const note of storage)facts.append(el('p',note,'reader-note'));
  const specifications=notes.filter(x=>!storage.includes(x));if(specifications.length)facts.append(disclosure('Handling and source qualifications',...specifications.map(note=>el('p',note))));


  card.append(facts,link('Source details →',recordURL(r.record_id)+'#precursors','reader-data-link'));grid.append(card);

 }host.append(grid);

 const alternatives=r.condition_options.filter(option=>option.chemical_material_id);
 if(alternatives.length){
  host.append(el('h3','Source-reported precursor alternatives'));
  const choiceGrid=el('div',undefined,'reader-chemicals');
  for(const option of alternatives){
   const material=r.materials.find(item=>item.id===option.chemical_material_id),entry=chemicalEntry(data,r.record_id,option.chemical_material_id);
   const card=el('article',undefined,'reader-chemical');
   appendChemicalHeader(card,'Source-defined alternative',material?.name||entry?.name||option.chemical_material_id,entry,material?.formula,r,cardImage);
   const facts=el('div',undefined,'reader-chemical-facts');facts.append(el('p',option.label,'reader-note'));card.append(facts);
   const parameters=Object.entries(option.parameters||{});if(parameters.length)facts.append(quantities(parameters,false));
   card.append(link('Source details →',recordURL(r.record_id)+'#protocol','reader-data-link'));
   choiceGrid.append(card);
  }
  host.append(el('p','Source-reported alternatives retain their individual conditions and qualifications. Do not combine alternatives unless the procedure explicitly calls for a mixture.','reader-note'),choiceGrid);
 }

 const contextData=await chemicalRegistry(r.record_id).then(slice=>slice.solutionContexts?{contexts:slice.solutionContexts}:json('assets/chemical-registry/solution-components.json'));if(!host.isConnected)return;const contexts=contextData.contexts.filter(c=>c.record_id===r.record_id),used=new Set(),stockList=el('div',undefined,'reader-stock-list');

 function stockCard(stock,context){const name=stock?.name||context.label,d=el('details',undefined,'reader-stock');d.dataset.stockId=stock?.id||context.id||normal(name);d.append(el('summary',name));const body=el('div',undefined,'reader-stock-body'),facts=el('div',undefined,'reader-stock-facts'),images=el('div',undefined,'reader-stock-components');

  if(stock){for(const c of stock.components){const m=r.materials.find(m=>m.id===c.material_id);facts.append(el('p',(m?.name||c.material_id)+': '+Object.entries(c.quantities||{}).map(([k,q])=>human(k)+' '+formatQuantity(q)).join(' · ')));}for(const [k,q] of Object.entries(stock.concentrations||{}))facts.append(el('p',human(k)+': '+formatQuantity(q)));const scope=safeText(stock.scope);if(scope)facts.append(el('p',scope,'reader-note'));}

  const components=context?.components?.map(c=>{const base=data.entries.get(c.registry_id);return {entry:base?{...base,...c.viewOverrides,sourceBindingCaption:c.viewOverrides?.caption}:null,role:c.role};})||stock.components.map(c=>({entry:chemicalEntry(data,r.record_id,c.material_id),role:r.materials.find(m=>m.id===c.material_id)?.role||'Component'}));

  for(const {entry,role} of components.filter(c=>c.entry)){const card=button('',()=>openChemical(entry),'reader-stock-component');card.append(cardImage(entry),el('span',entry.name),el('small',human(role)),el('span',chemicalButtonLabel(entry),'molecule-link'));images.append(card);}

  if(context?.scope)facts.append(disclosure('Composition and interpretation',el('p',context.scope)));facts.append(link('Complete stock record →',recordURL(r.record_id)+'#precursors','reader-data-link'));body.append(facts,images);d.append(body);stockList.append(d);

 }

 for(const stock of r.stocks){const context=contexts.find(c=>c.id===stockBindings.stockBindings?.[r.record_id]?.[stock.id])||contexts.find(c=>c.id===stock.id||normal(c.label)===normal(stock.name));if(context)used.add(context);stockCard(stock,context);}

 for(const context of contexts)if(!used.has(context))stockCard(null,context);

 if(stockList.children.length)host.append(el('h3','Stocks and solutions'),stockList);

 const preparationLinks=(r.context_links||[]).filter(item=>item.relation==='source_reported_precursor_preparation'&&/^records\/[a-zA-Z0-9_-]+\.html$/.test(item.url||''));
 if(preparationLinks.length){const related=el('div',undefined,'reader-stock-list');host.append(el('h3','Precursor preparation'),el('p','These linked procedures describe precursor preparation. Their conditions are separate from the nanocrystal synthesis below.','reader-note'));for(const item of preparationLinks)related.append(link(item.label+' →',item.url+'?view=reader','reader-data-link'));host.append(related);}

 const products=presentation.precursorProductReferences||[];
 if(products.length){const productsGrid=el('div',undefined,'reader-chemicals');host.append(el('h3','Precursor products'),el('p','Reference molecular connectivity for the products of these precursor procedures; these are separate from nanocrystal specimen structures.','reader-note'));
  for(const product of products){const entry=data.entries.get(product.registry_id),card=el('article',undefined,'reader-chemical');
   appendChemicalHeader(card,'Precursor product',entry?.name||product.label,entry,product.formula,r,cardImage);
   const facts=el('div',undefined,'reader-chemical-facts');card.append(facts);facts.append(el('p',product.label),el('p',chemicalDisplayCaption(entry,product.caption),'reader-note'));
   if(product.composition_evidence?.length)facts.append(disclosure('Source evidence',...product.composition_evidence.map(e=>el('p',e.source_id+' · '+e.locator))));
   productsGrid.append(card);
  }host.append(productsGrid);
 }

}

let figureDialog;

function enlargeFigure(f,source){
 if(!figureDialog){figureDialog=el('dialog',undefined,'reader-figure-dialog');document.body.append(figureDialog);}
 const header=el('header');header.append(el('h2',f.title||f.id),button('Close ×',()=>figureDialog.close()));
 figureDialog.replaceChildren(header);
 if(f.display_kind==='source_link')figureDialog.append(el('p',f.display_note||'Original figure withheld. Consult the source.','reader-note'),link('Read the source figure ↗',f.source_url));
 else{const img=el('img');img.src=figureDeliveryURL(f.public_asset||f.asset).href;img.alt=figureCaptionTexts(f)[0]||f.title||f.id;figureDialog.append(img);}
 appendFigureCaptions(figureDialog,f,el);
 appendFigureCitation(figureDialog,source,el,link);
 const loc=f.source_locator||f.locator;if(loc)figureDialog.append(el('small',typeof loc==='string'?loc:[loc.document_role,loc.page?'PDF p. '+loc.page:'',loc.figure].filter(Boolean).join(' · ')));
 if(!figureDialog.open)figureDialog.showModal();
}

function reviewURL(r,p={},anchor=''){const base=p.data_links?.full_review||recordURL(r.record_id)+'#evidence';return base+(base.startsWith('paper-review.html')?anchor:'');}

export function figureGallery(host,figures,r,category,presentation={}){

 const matches=f=>category==='source'||figureMatchesCategory(f,category);
 if(category==='source')figures=sourceFigureRows(figures);
 const unique=new Map();for(const f of figures.filter(x=>matches(x)&&(x.public_asset||x.asset)))unique.set(JSON.stringify([f.source_id||'',f.id]),f);const rows=[...unique.values()];const textOnly=figures.filter(f=>matches(f)&&!(f.public_asset||f.asset));for(const f of textOnly)host.append(disclosure((f.title||f.id)+' · original image unavailable',el('p',f.summary||''),link('Source evidence →',reviewURL(r,presentation),'reader-data-link')));if(!rows.length)return textOnly.length;

 const wrapper=el('div',undefined,'reader-figure-gallery'),tabs=el('div',undefined,'reader-figure-tabs'),display=el('div');tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',category==='source'?'Source figures':category==='property'?'Property figures':category==='precursor'?'Precursor characterization':'Characterization figures');wrapper.append(tabs,display);host.append(wrapper);

 const sourceFor=f=>{const sid=f.source_id||r.lineage?.source_group,path=f.public_asset||f.asset,sha=f.public_asset_sha256||f.asset_sha256;
  return presentation.figure_citations?.[sid]||presentation.figure_citations_by_exact_asset?.[sid]?.[path+':'+sha];};
 function render(i){const f=rows[i];for(const [n,b] of [...tabs.children].entries())b.setAttribute('aria-selected',String(n===i));const figure=el('figure',undefined,'reader-figure'),img=el('img',undefined,'reader-figure-image');img.loading='lazy';img.src=figureDeliveryURL(f.public_asset||f.asset).href;img.alt=f.display_kind==='source_link'?'Source-link card; original figure withheld':f.title||f.id;img.tabIndex=0;img.setAttribute('role','button');img.setAttribute('aria-label',(f.display_kind==='source_link'?'Open source reference for ':'Enlarge ')+img.alt);img.onclick=()=>enlargeFigure(f,sourceFor(f));img.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();enlargeFigure(f,sourceFor(f));}};

  const caption=el('figcaption',undefined,'reader-figure-caption');caption.append(el('h3',f.title||f.id));if(f.display_kind==='source_link')caption.append(el('p',f.display_note,'reader-note'),link('Read the source figure ↗',f.source_url));appendFigureCaptions(caption,f,el);appendFigureCitation(caption,sourceFor(f),el,link);caption.append(badge(f.scope_label||f.scope||'Source figure · specimen scope retained','scope'));if(f.scope_note)caption.append(el('p',f.scope_note,'reader-note'));const source=f.source_id||r.lineage.source_group;const loc=f.source_locator||f.locator||'';if(loc){const locationText=typeof loc==='string'?loc:[loc.document_role,loc.page?'PDF p. '+loc.page:'',loc.figure].filter(Boolean).join(' · ');caption.append(el('small',locationText));}caption.append(link('Full figure evidence →',reviewURL(r,presentation,category==='source'?'#figures':'#source-'+(category==='property'?'properties':category==='precursor'?'precursors':'structures')),'reader-data-link'));figure.append(img,caption);display.replaceChildren(figure);

 }rows.forEach((f,i)=>{const b=button(f.title||f.id,()=>render(i));b.setAttribute('role','tab');tabs.append(b);});render(0);return rows.length;

}

// A section that holds only a standard placeholder line for the selected record is hidden
// with its heading and tab: Final structures without a unit cell, morphology or figure;
// Properties without a result or figure; Chemical intuition with only the source pointer.
// Sources always remain. Source-specific context modules keep every section.
const KEEP_ALL_SECTIONS=new Set(['wu2008']);
export function emptySections(r,flags){if(KEEP_ALL_SECTIONS.has(r?.lineage?.source_group))return new Set();return new Set(Object.entries(flags).filter(([,empty])=>empty).map(([id])=>id));}
export function hideEmptySections(sections,empty){let n=0;for(const s of sections){s.hidden=empty.has(s.id);if(s.hidden)continue;const number=s.querySelector?.('.reader-number');if(number)number.textContent=String(++n).padStart(2,'0');}return empty;}
export function interpretationFallback(r){return READER_COPY.interpretation;}
export function renderIntuition(host,r,presentation={}){
 const items=presentation.intuition||presentation.chemical_intuition||[],background=Array.isArray(presentation.general_background)?presentation.general_background.slice(0,4):[];
 // Existing source-card content and Evidence/View-all links remain first; the visible label is uniform.
 if(items.length){const grid=el('div',undefined,'reader-intuition');for(const item of items.slice(0,3)){const card=el('article');if(item.title)card.append(el('h3',item.title));card.append(el('p',item.summary||item.text||''),el('small','Source interpretation'),link('Evidence →',reviewURL(r,presentation,'#source-intuition'),'reader-data-link'));grid.append(card);}host.append(grid);if(items.length>3)host.append(link('All interpretations and references →',reviewURL(r,presentation,'#source-intuition'),'reader-data-link'));}
 if(background.length){const grid=el('div',undefined,'reader-intuition reader-general-background');for(const item of background){const card=el('article');card.dataset.backgroundId=item.id;if(item.title)card.append(el('h3',item.title));card.append(el('p',item.summary||''),el('small',"General background, not the authors' interpretation"));const reference=item.reference;if(reference?.doi&&reference.url==='https://doi.org/'+reference.doi)card.append(link('Reference: '+reference.title+' — DOI '+reference.doi,reference.url,'reader-data-link'));grid.append(card);}host.append(grid);}
 if(items.length||background.length)return true;
 host.append(el('p',interpretationFallback(r),'reader-note'),link('Source discussion →',reviewURL(r,presentation,'#source-intuition'),'reader-data-link'));return false;
}
function sourceDisagreements(host,pairs,r){if(!Array.isArray(pairs)||!pairs.length)return;const heading=el('h3','Source comparisons','reader-conflict-heading');heading.id='source-disagreements';host.append(heading,el('p','Each account retains its context and source locator. Unresolved discrepancies remain marked; distinct measurement bases are shown separately.','reader-conflict-intro'));for(const pair of pairs){if(!Array.isArray(pair.claims)||pair.claims.length<2){if(pair.context){const note=el('article',undefined,'reader-conflict');note.append(el('h4',pair.topic||pair.field||'Source qualification'),el('p',safeText(pair.context)),link('Complete source qualification →',recordURL(r.record_id)+'#evidence','reader-data-link'));host.append(note);}continue;}const card=el('article',undefined,'reader-conflict');const top=el('div',undefined,'reader-conflict-top');top.append(el('h4',pair.topic||pair.field||'Source disagreement'),badge(pair.status==='preserved_distinct'?'Distinct bases':'Unresolved','reader-conflict-status'));card.append(top);if(pair.context)card.append(el('p',pair.context,'reader-conflict-context'));const claims=el('div',undefined,'reader-conflict-claims');pair.claims.forEach((claim,index)=>{const item=el('section',undefined,'reader-conflict-claim');item.append(el('span',claim.label||`Report ${index+1}`,'reader-conflict-label'),el('p',safeText(claim.statement)||safeText(claim.value)||safeText(claim.claim)||'Claim text not supplied.'));const locator=claim.sourceLocator||claim.source_locator;if(locator)item.append(el('small',safeText(locator),'reader-conflict-locator'));const source=r.sources.find(s=>s.id===(claim.sourceId||claim.source_id));if(source)item.append(link(source.title+' ↗',sourceURL(source),'reader-data-link'));claims.append(item);});card.append(claims);host.append(card);}}
function dataSwitch(r,active='reader'){
  const nav=el('nav',undefined,'reader-switch');
  const download=link('Download JSON ↓','data/records/'+r.record_id+'.json','reader-download');
  if(new URL(download.href).origin===location.origin) download.download=r.record_id+'.json';
  nav.setAttribute('aria-label','Reader or data view');
  nav.append(link('Reader',recordURL(r.record_id,'reader'),active==='reader'?'active':''),link('Data and evidence',recordURL(r.record_id,'data'),active==='data'?'active':''),download);
  return nav;
}
export function renderProperties(host,figures,r,presentation={}){
 const count=figureGallery(host,figures,r,'property',presentation),seen=new Set();
 // Use the record's measurements once, not their mirrored presentation facts.
 // Exact duplicate rows may be omitted; different specimens/conditions remain.
 const explicitPropertyIndices=new Set();
 for(const fact of (Array.isArray(presentation.propertyFacts)?presentation.propertyFacts:[])){
  if(!fact||fact.record_id!==r.record_id||fact.source?.data_path!=='data/records/'+r.record_id+'.json')continue;
  const match=/^\/measurements\/(0|[1-9]\d*)(?:\/value)?$/.exec(fact.source.json_pointer||'');
  if(!match)continue;
  const index=Number(match[1]),m=r.measurements?.[index];
  if(!m||fact.sample_id!==m.sample_id||(fact.measurement_id&&fact.measurement_id!==m.id))continue;
  explicitPropertyIndices.add(index);
 }
 const measurements=(r.measurements||[]).filter((m,index)=>explicitPropertyIndices.has(index)||/absorp|emiss|lumines|raman|magnet|quantum_yield|conduct|band.?gap|lifetime/i.test(m.property)).filter(m=>{const key=JSON.stringify(m);if(seen.has(key))return false;seen.add(key);return true;});
 function facts(rows){
  const dl=el('dl',undefined,'reader-product-facts');
  for(const m of rows){
   const row=el('div'),q=m.value||{},product=(r.products||[]).find(p=>p.sample_id===m.sample_id);
   row.append(el('dt',human(m.property)),el('dd',formatQuantity(q)));
   const sample=safeText(product?.source_sample_label)||m.sample_id;
   row.append(el('small',[m.technique,sample].filter(Boolean).join(' · ')));
   const notes=[m.conditions,q.qualifier,q.basis,q.note].map(safeText).filter(Boolean);
   for(const note of new Set(notes))row.append(el('p',note,'reader-note'));
   if(q.status&&q.status!=='reported')row.append(el('small','Value status: '+human(q.status)));
   const evidence=new Map();
   for(const e of [...(m.evidence||[]),...(q.evidence||[])]){
    const label=[e.source_id,e.locator].filter(Boolean).join(' · ');
    if(label)evidence.set(label,label);
   }
   for(const label of evidence.values())row.append(el('small',label,'reader-fact-source'));
   dl.append(row);
  }
  return dl;
 }
 if(measurements.length){
  host.append(el('h3','Property results'),facts(measurements.slice(0,4)));
  if(measurements.length>4)host.append(disclosure('Additional property results ('+(measurements.length-4)+')',facts(measurements.slice(4))));
 }else if(!count)host.append(el('p','No property result is assigned to this method in the record. Related source evidence remains available below.','reader-note'));
 // Only the standard placeholder: buildMethod hides the section and its tab.
 host.dataset.readerEmpty=String(!measurements.length&&!count);
 return measurements.length;
}

async function buildMethod(host,r,presentation){
 const sections=[section('precursors','01','Precursors'),section('protocol','02','Synthesis protocol'),section('structures','03','Final structures'),section('properties','04','Properties'),section('intuition','05','Chemical intuition')];host.append(...sections);

 const protocol=el('div',undefined,'reader-protocol');sections[1].append(protocol);mountProtocol(protocol,r,siteURL('./'),presentation.protocol_art);sections[1].append(link('Full operations, branches and source notes →',recordURL(r.record_id)+'#protocol','reader-data-link'));

 const structureHost=el('div');sections[2].append(structureHost);const figs=presentation.figures||[];const structureFigures=figureGallery(sections[2],figs,r,'structure',presentation);
 const processDrawing=mountProcessDrawing(sections[2],r,presentation);

 renderProperties(sections[3],figs,r,presentation);

 sections[3].append(link('Complete measurements and source evidence →',recordURL(r.record_id)+'#properties','reader-data-link'));const hasIntuition=renderIntuition(sections[4],r,presentation);

 const sources=section('sources','06','Sources');for(const source of r.sources){const card=el('div',undefined,'reader-citation');card.append(el('strong',source.title),el('p',source.authors+' · '+(source.year??'Year unverified')),link((source.doi||'Source')+' ↗',sourceURL(source)),document.createTextNode(' · '),link(READER_COPY.sourceLink,source.id===r.lineage.source_group?reviewURL(r,presentation):sourceURL(source)));sources.append(card);}sourceDisagreements(sources,presentation.conflictPairs,r);host.append(sources);
 if(/^data\/paper-reviews\/[a-z0-9-]+\/[a-z0-9-]+\.json$/.test(presentation.data_links?.contexts||''))sources.append(link('Download additional source contexts ↓',presentation.data_links.contexts,'reader-data-link'));
 const additionalFigures=sourceFigureRows(figs,true);if(additionalFigures.length){sources.append(el('h3','Additional source figures'),el('p','These figures retain their original specimen and context qualifications.','reader-note'));figureGallery(sources,additionalFigures,r,'source',presentation);}
 mountWuContext(host,sections,sources,r,presentation);
 const [,structures]=await Promise.all([precursors(sections[0],r,presentation),mountReaderStructures(structureHost,r,presentation)]);
 const precursorFigures=figs.filter(f=>f.category==='precursor'||f.categories?.includes('precursor'));
 if(precursorFigures.length){sections[0].append(el('h3','Precursor characterization'));figureGallery(sections[0],precursorFigures,r,'precursor',presentation);}
 return hideEmptySections([...sections,sources],emptySections(r,{structures:!!structures?.empty&&!structureFigures&&!processDrawing,properties:sections[3].dataset.readerEmpty==='true',intuition:!hasIntuition}));

}

export async function mountReader(main,{materialId,recordId}={}){

 installStyle();installReaderHashNavigation();main.className='reader-main';main.replaceChildren(el('div','Loading material…','reader-loading'));

 const [index,presentations]=await Promise.all([json('data/materials-index.json'),readerPresentations(!materialId)]);

 let material=materialId?resolveMaterialEntry(index.materials,materialId):null;

 if(recordId&&!material){
  const candidates=index.materials.filter(m=>(presentations.materials?.[m.id]?.record_ids||[]).includes(recordId));
  if(candidates.length){
   const routeRecord=candidates.length>1?await json('data/records/'+recordId+'.json'):null;
   const targetFormula=normal(routeRecord?.material?.formula);
   material=(targetFormula&&candidates.find(m=>normal(m.formula)===targetFormula))||candidates.find(m=>!m.component_only)||candidates[0];
  }
 }
 if(!material&&materialId)throw Error('This material does not have a reviewed synthesis page.');

 let data=material?await json('data/materials/'+material.id+'.json'):null;
 await attachReaderSlices(presentations,material?.id,[...(data?.records||[]).map(row=>row.record_id),...(recordId?[recordId]:[])]);

 const records=(data?.records||[]).filter(r=>r.is_synthesis_route&&r.collection==='reviewed_literature');

 if(recordId&&!records.some(r=>r.record_id===recordId)){const r=await json('data/records/'+recordId+'.json'),manifest=await json('data/dataset-manifest.json');const meta={record_id:recordId,title:r.title,method:r.method,formula:r.material.formula,doi:r.sources[0].doi,source_citation:r.sources[0].authors+" ("+String(r.sources[0].year||"undated")+")",year:r.sources[0].year,review_status:r.quality?.review_status};const scoped=manifest.records.find(row=>row.record_id===recordId);if(scoped?.pending_variants)meta.pending_variants=scoped.pending_variants;records.unshift(meta);}

 if(!records.length)throw Error('No synthesis method is available.');

 const groups=data?.method_families,groupedIDs=new Set((groups?.families||[]).flatMap(f=>f.papers.flatMap(p=>p.record_ids)));
 const useGroups=!!groups&&groupedIDs.size===records.length&&records.every(row=>groupedIDs.has(row.record_id));
 let active=chooseMethodRecord(useGroups?groups:null,records,recordId);const baseTitle=data?.formula||records[0].formula;

 main.replaceChildren();const toolbar=el('div',undefined,'reader-view-toolbar');toolbar.append(link('Periodic table / '+baseTitle,'index.html','reader-breadcrumb'),el('span',READER_COPY.toolbar,'reader-version'));main.append(toolbar);

 const heading=el('header',undefined,'reader-heading');heading.append(el('h1',baseTitle));{const name=data?.name||'Synthesis and material evidence';if(name!==baseTitle)heading.append(el('p',name));}const componentLabel=componentScopeLabel(data);if(componentLabel)heading.append(badge(componentLabel,'scope'));main.append(heading);

 const selector=el('section');selector.append(el('h2','Synthesis methods'));
 if(useGroups)validateMethodFamilies(groups,records);
 main.append(selector);
 const familyUI=mountReaderMethodChooser(selector,{groups:useGroups?groups:null,records,baseTitle,
  onSelect:(id,options)=>{void select(id,options);},pendingVariants,decoratePending:card=>card.append(el('small',PENDING_BADGE))});

 const methodInfo=el('article',undefined,'reader-method-info'),nav=el('nav',undefined,'reader-nav');
 nav.setAttribute('aria-label','Reader sections');const links=el('div',undefined,'reader-nav-links');
 // Native Tab scrolling can leave most of a partially visible link clipped.
 // Move only the inline scroller; the document and its fragment stay put.
 function revealFocusedLink(){
   const link=document.activeElement;if(link?.parentElement!==links)return;
   const item=link.getBoundingClientRect(),strip=links.getBoundingClientRect();
   const dx=item.left<strip.left?item.left-strip.left:Math.max(0,item.right-strip.right);
   if(Math.abs(dx)>.5)links.scrollBy({left:dx,behavior:'instant'});
 }
 links.addEventListener('focusin',revealFocusedLink);
 for(const [id,title] of [['precursors','Precursors'],['protocol','Synthesis protocol'],['structures','Final structures'],['properties','Properties'],['intuition','Chemical intuition'],['sources','Sources']])links.append(link(title,'#'+id));
 const boundary=el('div',undefined,'reader-nav-boundary'),body=el('div');nav.append(familyUI.bar,links);main.append(methodInfo,boundary,nav,body);
 let tick=0;
 function syncSticky(){tick=0;if(!boundary.isConnected){window.removeEventListener('scroll',queueSticky);observer.disconnect();return;}nav.classList.toggle('is-stuck',boundary.getBoundingClientRect().bottom<=0);}
 function queueSticky(){if(!tick)tick=requestAnimationFrame(syncSticky);}
 const observer=new ResizeObserver(()=>{queueSticky();revealFocusedLink();});
 observer.observe(methodInfo);observer.observe(selector);observer.observe(links);
 window.addEventListener('scroll',queueSticky,{passive:true});queueSticky();
 let generation=0;

 async function select(rid,{scrollToRecipe=false}={}){delete main.dataset.readerReady;const turn=++generation;active=rid;familyUI.select(rid);const r=await json('data/records/'+rid+'.json');if(turn!==generation)return;const presentation=await withReaderFigureCitations(rid,presentations.records?.[rid]||{});if(turn!==generation)return;methodInfo.replaceChildren();const source=r.sources[0],chosen=familyUI.selected();
   const route=displayMethod(r.method,presentation.method_label)||chosen.family;
   const year=source.year??'Year unverified';
   const authors=Array.isArray(source.authors)?source.authors.join(', '):source.authors;
   methodInfo.append(el('small',route+' · '+year,'reader-recipe-kicker'),el('h2',source.title,'reader-recipe-title'),familyUI.cardNav,el('p',authors?authors+' · '+year:chosen.citation,'reader-recipe-authors'),dataSwitch(r));const pending=pendingVariants(records.find(meta=>meta.record_id===rid)?.pending_variants);if(pending.length){const more=el('details',undefined,'reader-pending-disclosure');more.append(el('summary',PENDING_BADGE));renderPendingVariants(more,pending);methodInfo.append(more);}if(data?.component_only||data&&data.formula!==r.material.formula)methodInfo.append(el('p','This method produces '+r.material.formula+'. Evidence describes the named product and its components.','reader-note'));body.replaceChildren();const content=el('div');body.append(content);const hidden=await buildMethod(content,r,presentation);if(turn!==generation)return;for(const tab of links.children)tab.hidden=hidden.has((tab.getAttribute?.('href')||'').slice(1));{const label=displayMethod(r.method,presentation.method_label);document.title=baseTitle+(label?' · '+label:'')+' | NanoXtalSyn';}const url=new URL(location.href);url.searchParams.set('method',rid);if(scrollToRecipe)url.hash='';history.replaceState(null,'',url);main.dataset.readerReady=rid;if(scrollToRecipe){revealSelectedRecipe(main,rid);}else{await applyReaderFragment(main);}}

 if(data?.experimental_series?.length){
  const series=el('section',undefined,'reader-section');series.id='experimental-series';series.append(el('h2','Experimental series'),el('p','Published recipe parameters and optical measurements from an additional source. These rows are part of this material collection; they do not establish row-specific particle structures or complete preparation protocols.','reader-note'));
  const sources=new Map(data.experimental_series.map(row=>[row.doi,row]));for(const row of sources.values())series.append(link(row.year+' · '+row.doi,'https://doi.org/'+row.doi,'reader-data-link'));
  const list=el('div',undefined,'reader-methods');for(const row of data.experimental_series.slice(0,6))list.append(link(row.title,row.page_url,'reader-method-card'));
  series.append(list,link('Browse experimental series and other PbS records →','dataset.html?material='+encodeURIComponent(data.formula),'reader-data-link'));main.append(series);
 }
 await select(active);return {material:data,recordId:active};

}

export async function bootstrapRecord(r){installStyle();const presentations=await readerPresentations(true);const eligible=!!presentations.records?.[r.record_id];const original=document.querySelector('main');if(!eligible||new URLSearchParams(location.search).get('view')==='data'){if(eligible){const nav=dataSwitch(r,'data');nav.classList.add('reader-data-nav');original.prepend(nav);}return false;}

 const main=el('main');original.replaceWith(main);try{await mountReader(main,{recordId:new URLSearchParams(location.search).get('method')||r.record_id});}catch(error){main.replaceWith(original);original.prepend(el('p','Reader view unavailable. Complete data is shown below.','reader-note'));console.error(error);return false;}return true;

}

if(document.body.dataset.readerPage==='material'){

 const params=new URLSearchParams(location.search);try{await mountReader(document.querySelector('main'),{materialId:params.get('id')||document.body.dataset.materialId,recordId:params.get('method')||document.body.dataset.recordId||undefined});}catch(error){document.querySelector('main').replaceChildren(el('h1','Material reader'),el('p',error.message),link('Explore reviewed materials →','index.html'));console.error(error);}

}
