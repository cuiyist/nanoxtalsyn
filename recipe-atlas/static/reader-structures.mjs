import {assembleCellView} from './closed-cell-display.mjs?v=0.52.0';
import {mountFigureMorphology} from './reader-figure-morphology.mjs?v=0.56.0';
import {mountParticleContext} from './reader-particle.mjs?v=0.48.0';
import {el,button,link,badge,siteURL,disclosure,recordURL} from './reader-utils.mjs?v=0.41.9';
import {elementLegend,atomColors} from './chemical-viewer.mjs?v=0.56.0';
import {drawFiniteReference} from './finite-crystal-reference.mjs';
import {defaultCrystalReferences} from './crystal-defaults.mjs?v=0.45.0';
import {crystalReferenceIndex,readCrystalModel} from './internal-catalog-transport.mjs?v=0.56.0-index2';
let roles,availability;
const colors=atomColors;
export async function crystalReferences(r){
 roles??=fetch(siteURL('assets/crystal-references/component-roles.json'),{cache:'no-store'}).then(r=>r.ok?r.json():{entries:{}});
 const [data,labels]=await Promise.all([crystalReferenceIndex(),roles]);
 const bound=data.entries.filter(x=>(x.record_ids||[]).includes(r.record_id)).map(original=>referenceForRecord(original,r.record_id,labels.entries?.[original.id]));
 // Routes without a hand-bound reference still get the bulk cell for their composition.
 return bound.length?bound:defaultCrystalReferences(data.entries,r,data.excluded_materials);
}
export function referenceForRecord(original,recordId,roleLabels={}){
 const ref={...original,sample_context_ids:Object.hasOwn(original,'sampleContextIdsByRecord')?(original.sampleContextIdsByRecord?.[recordId]||[]):original.sample_context_ids,roleByRecord:{...original.roleByRecord,...roleLabels}};
 return ref.bindingScopes?.[recordId]?{...ref,scope:ref.bindingScopes[recordId],phaseScope:ref.bindingScopes[recordId],sample_context_note:null}:ref;
}
export function scopeKind(ref){
 // Explicit reference metadata outranks descriptive prose. A negative mention
 // of sample reconstruction does not turn a literature cell into a constructed one.
 const classify=value=>{
  const kind=value.replaceAll('_',' ');
  if(/\bpartial\b/i.test(kind))return 'Partial structure reference';
  if(/\b(?:computed|computational|DFT|PBE)\b/i.test(kind))return 'Computed reference';
  if(/\bconstructed\b|\bideal reference\b/i.test(kind))return 'Constructed reference';
  if(/\b(?:literature|independent) bulk\b/i.test(kind))return 'Bulk reference';
  return null;
 };
 return classify([ref.sourceType,ref.referenceType].filter(Boolean).join(' '))||classify([ref.name,ref.description].filter(Boolean).join(' '))||'Bulk reference';
}
export function referenceCellVectors(model){
 const supplied=model.cellVectors??model.latticeVectors;
 let v=supplied;
 if(!v){
  const c=model.cell??model,{a,b,c:cc,alpha,beta,gamma}=c;
  if(![a,b,cc,alpha,beta,gamma].every(Number.isFinite))throw Error('Reference cell metadata is incomplete');
  const rad=Math.PI/180,ca=Math.cos(alpha*rad),cb=Math.cos(beta*rad),cg=Math.cos(gamma*rad),sg=Math.sin(gamma*rad);
  if(Math.abs(sg)<1e-8)throw Error('Reference cell has a singular angle');
  const cy=(ca-cb*cg)/sg,cz2=1-cb*cb-cy*cy;
  if(cz2<=0)throw Error('Reference cell angles are invalid');
  v=[[a,0,0],[b*cg,b*sg,0],[cc*cb,cc*cy,cc*Math.sqrt(cz2)]];
 }
 if(!Array.isArray(v)||v.length!==3||v.some(row=>!Array.isArray(row)||row.length!==3||!row.every(Number.isFinite)))throw Error('Reference cell vectors are invalid');
 const det=v[0][0]*(v[1][1]*v[2][2]-v[1][2]*v[2][1])-v[0][1]*(v[1][0]*v[2][2]-v[1][2]*v[2][0])+v[0][2]*(v[1][0]*v[2][1]-v[1][1]*v[2][0]);
 if(det<=1e-8)throw Error('Reference cell has non-positive volume');
 return v;
}
// Existing sample_context_ids sometimes describe evidence context rather than
// eligibility. Only an explicit sample_context_choice policy imposes this gate.
export function referencesForSample(entries,sampleId){
 return entries.filter(ref=>ref.displayPolicy!=='sample_context_choice'||(ref.sample_context_ids||[]).includes(sampleId));
}
export function referenceSampleChoices(entries,r){
 if(!entries.some(ref=>ref.displayPolicy==='sample_context_choice'))return [];
 const scopedIds=new Set(entries.filter(ref=>ref.displayPolicy==='sample_context_choice').flatMap(ref=>ref.sample_context_ids||[]));
 const seen=new Set();
 return (r.products||[]).filter(p=>p.sample_id&&(p.phase?.value||scopedIds.has(p.sample_id))).filter(p=>{if(seen.has(p.sample_id))return false;seen.add(p.sample_id);return true;});
}
async function mountReferenceChoices(panel,entries,r,finite){
 const contexts=referenceSampleChoices(entries,r),scopeNote=el('p',undefined,'reader-note reader-sample-scope'),display=el('div',undefined,'reader-reference-grid');
 let sampleSelect,generation=0;
 if(contexts.length){
  sampleSelect=el('select',undefined,'reader-method-select');sampleSelect.setAttribute('aria-label','Source specimen context for unit-cell comparison');
  for(const p of contexts){const opt=el('option',p.sample_id+(p.phase?.value?' · source reports '+p.phase.value:''));opt.value=p.sample_id;sampleSelect.append(opt);}
  panel.append(sampleSelect);
 }
 panel.append(scopeNote,display);
 const refresh=async()=>{
  const token=++generation;
  const sample=contexts.find(p=>p.sample_id===sampleSelect?.value);
  const activeEntries=referencesForSample(entries,sample?.sample_id);
  scopeNote.textContent=sample?'Selected source context: '+sample.sample_id+(sample.phase?.value?' · source reports '+sample.phase.value:'')+'. The reference does not independently verify that phase assignment.':'Independent reference comparison. Component unit cells do not reconstruct an interface or complete particle.';
  display.replaceChildren();
  if(!activeEntries.length){display.append(el('p','No suitable unit-cell reference is supplied for this selected source context. Its reported phase remains source evidence, not a verified atomic reconstruction.','reader-note'));return;}
  const cards=activeEntries.map(ref=>{
   const card=el('article',undefined,'reader-reference-card'),role=ref.roleByRecord?.[r.record_id]||ref.componentRole||'Reference comparison',modelHost=el('div');
   card.dataset.referenceId=ref.id;card.append(el('p',role+(ref.formula&&!role.includes(ref.formula)?' · '+ref.formula:''),'reader-reference-role'),modelHost);display.append(card);return {ref,modelHost};
  });
  await Promise.all(cards.map(async({ref,modelHost})=>{try{await drawReference(modelHost,ref,finite);}catch(error){if(token===generation)modelHost.replaceChildren(el('p','Structure unavailable: '+error.message,'reader-note'));}}));
 };
 if(sampleSelect)sampleSelect.onchange=refresh;await refresh();
}
export async function drawReference(host,ref,finite=false){
 host.replaceChildren();const badges=el('div',undefined,'reader-badges');badges.append(badge(finite?'Illustration':scopeKind(ref),'reference'),badge('Not a sample reconstruction','scope'));host.append(badges,el('h3',ref.name));
 const view=el('div',undefined,'crystal-reference-view');view.tabIndex=0;view.setAttribute('aria-label',ref.name+' interactive crystal viewer');host.append(view);
 const controls=el('div',undefined,'protocol-controls'),caption=el('p',undefined,'reader-note');host.append(controls,caption);
 const downloads=el('div',undefined,'protocol-controls'),cif=link('Download CIF ↓','assets/crystal-references/'+ref.cifPath);cif.download=ref.cifPath.split('/').pop();downloads.append(cif,link('Structure source ↗',ref.sourceUrl));for(const item of ref.additionalDownloads||[]){const file=link(item.label+' ↓','assets/crystal-references/'+item.path);file.download=item.path.split('/').pop();downloads.append(file);}host.append(downloads);
 const phaseScope=ref.phaseScope||ref.scope||ref.description;
 if(phaseScope){const brief=phaseScope.match(/^.*?[.!?](?=\s+[A-Z]|$)/s)?.[0]?.trim();host.append(el('p',brief||phaseScope,'reader-note reader-phase-scope'));}
 if(ref.sample_context_note)host.append(el('p',ref.sample_context_note,'reader-note reader-sample-scope'));
 const details=disclosure('Reference provenance',el('p','Reference type: '+scopeKind(ref)+'. This asset is not a measured synthesis-sample reconstruction.'));
 if(phaseScope)details.append(el('p',phaseScope));if(ref.scope&&ref.scope!==phaseScope)details.append(el('p',ref.scope));host.append(details);
 if(!window.$3Dmol){view.textContent='The interactive viewer could not load. The structure download is available.';return;}
 const modelPath='assets/crystal-references/'+(finite?ref.finiteModelPath:ref.modelPath);
 const model=await readCrystalModel(await fetch(siteURL(modelPath)),modelPath,finite?ref.finiteModelSha256:ref.modelSha256);if(!view.isConnected)return;
 const viewer=$3Dmol.createViewer(view,{backgroundColor:'#f7fafc'}),initialView=viewer.getView();let extent=1;
 function draw(n=1){viewer.clear();viewer.setView(initialView);extent=n;if(finite){drawFiniteReference(viewer,model);caption.textContent=ref.finiteCaption||'Illustrative finite particle · reference lattice cropped to a declared envelope.';return;}
  const v=referenceCellVectors(model),point=(i,j,k)=>({x:i*v[0][0]+j*v[1][0]+k*v[2][0],y:i*v[0][1]+j*v[1][1]+k*v[2][1],z:i*v[0][2]+j*v[1][2]+k*v[2][2]});const closed=assembleCellView(model,v,n),aa=closed.atoms;
  view.dataset.nearestLinks=String(closed.bonds.length);
  viewer.addModel().addAtoms(aa);viewer.setStyle({},{sphere:{radius:.32,colorfunc:a=>colors[a.elem]||'#8497aa'},
   stick:{radius:.085,colorfunc:a=>colors[a.elem]||'#8497aa'}});
  for(const a of aa){const occupancy=a.properties.display_occupancy;if(occupancy===null)viewer.setStyle({serial:a.serial},{cross:{radius:.22,linewidth:2,color:colors[a.elem]||'#966fa8'}});else if(occupancy>0&&occupancy<1)viewer.setStyle({serial:a.serial},{sphere:{radius:.32*Math.cbrt(occupancy),opacity:Math.max(.25,occupancy),color:colors[a.elem]||'#966fa8'}});}
  for(let axis=0;axis<3;axis++)for(const b of [0,n])for(const c of [0,n]){const start=[b,c];start.splice(axis,0,0);const end=[...start];end[axis]=n;viewer.addLine({start:point(...start),end:point(...end),color:'#7395a9',linewidth:1.5});}
  viewer.zoomTo();viewer.rotate(18,'y');viewer.rotate(-10,'x');viewer.zoom(.9);viewer.render();
  const cellDisplay=value=>Number.isFinite(value)?Number(value.toPrecision(12)):'unreported';
  caption.textContent=(ref.spaceGroup||'Reference cell')+' · a = '+cellDisplay(model.cell.a)+', b = '+cellDisplay(model.cell.b)+', c = '+cellDisplay(model.cell.c)+' Å; α = '+cellDisplay(model.cell.alpha)+'°, β = '+cellDisplay(model.cell.beta)+'°, γ = '+cellDisplay(model.cell.gamma)+'°. '+(n===1?'Unit cell.':'Repeated bulk cells, not a finite particle.')+' Drag to rotate; scroll to zoom.';
 }
 if(!finite){controls.append(button('Unit cell',()=>draw(1)),button('2 × 2 × 2 cells',()=>draw(2)));host.append(elementLegend(model.atoms.flatMap(a=>a.components?.map(c=>c.element)||[a.element??a.elem]).filter(x=>x!=='X')));
  const statistical=model.atoms.filter(a=>a.mixed_site||a.occupancy===null||Number.isFinite(a.occupancy)&&a.occupancy<1);
  if(ref.mixedOccupancy||statistical.length){host.append(el('p','Site markers represent an average crystal model. Mixed sites are not resolved atom assignments; smaller, translucent markers indicate partial occupancy. Cross-shaped markers indicate explicitly unknown occupancy; their number is not an atom count.','reader-note'));
   const info=disclosure('Site occupancies');const unique=new Set();for(const a of statistical){const label=(a.label||a.element||a.elem)+': '+(a.components?.map(c=>c.element+' '+(c.occupancy??'not reported')).join(' / ')||'occupancy '+(a.occupancy??'not reported'));if(!unique.has(label)){unique.add(label);info.append(el('p',label));}}host.append(info);
  }
 }
 controls.append(button('−',()=>{viewer.zoom(1/1.2);viewer.render();}),button('Reset',()=>draw(extent)),button('+',()=>{viewer.zoom(1.2);viewer.render();}));draw();
 view.onkeydown=e=>{const turns={ArrowLeft:[-12,'y'],ArrowRight:[12,'y'],ArrowUp:[-12,'x'],ArrowDown:[12,'x']}[e.key];if(turns)viewer.rotate(...turns);else if(e.key==='Home')draw(extent);else if(['+','='].includes(e.key))viewer.zoom(1.15);else if(e.key==='-')viewer.zoom(1/1.15);else return;e.preventDefault();viewer.render();};
 const observer=new ResizeObserver(()=>{if(!view.isConnected){viewer.clear();observer.disconnect();return;}if(view.clientWidth&&view.clientHeight){viewer.resize();viewer.render();}});observer.observe(view);
 return {destroy:()=>{viewer.clear();observer.disconnect();}};
}
export function finiteReferencesForRecord(refs,r){
 return refs.filter(ref=>ref.finiteModelPath&&(!Array.isArray(ref.finiteRecordIds)||ref.finiteRecordIds.includes(r.record_id))).map(ref=>({
  ...ref,
  name:ref.finiteName||ref.name,
  sourceType:ref.finiteSourceType||ref.sourceType,
  referenceType:ref.finiteReferenceType||ref.referenceType,
  phaseScope:ref.finiteScope||ref.phaseScope,
  scope:ref.finiteScope||ref.scope,
  sample_context_note:ref.finiteContextNote||ref.sample_context_note,
  displayPolicy:ref.finiteDisplayPolicy||ref.displayPolicy,
  cifPath:ref.finiteCifPath||ref.cifPath,
  cifSha256:ref.finiteCifSha256||ref.cifSha256,
  sourceUrl:ref.finiteSourceUrl||ref.sourceUrl,
  additionalDownloads:ref.finiteAdditionalDownloads||ref.additionalDownloads
 }));
}
export async function mountReaderStructures(host,r,presentation={}){
 const refs=await crystalReferences(r),finite=finiteReferencesForRecord(refs,r);if(!host.isConnected)return;
 const tabs=el('div',undefined,'reader-structure-tabs');tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','Structure views');const panels=el('div');host.append(tabs,panels);const loaded=new Set();
 const options=[['cell','Unit cell'],['particle','Particle morphology'],...(finite.length?[['finite','Atomistic particle']]:[])];
 for(const [key,label] of options){const panel=el('div',undefined,'reader-structure-panel');panel.id='reader-structure-'+key;panel.setAttribute('role','tabpanel');panel.hidden=true;panels.append(panel);const b=button(label,()=>select(key));b.setAttribute('role','tab');b.setAttribute('aria-controls',panel.id);b.dataset.view=key;tabs.append(b);}
 async function select(key){for(const b of tabs.children)b.setAttribute('aria-selected',String(b.dataset.view===key));for(const p of panels.children)p.hidden=p.id!=='reader-structure-'+key;if(loaded.has(key))return;loaded.add(key);const panel=panels.querySelector('#reader-structure-'+key);
  try{if(key==='particle'){await mountParticleContext(panel,r,presentation);await mountFigureMorphology(panel,r,presentation);return;}
  const entries=key==='finite'?finite:refs;if(entries.length){await mountReferenceChoices(panel,entries,r,key==='finite');return;}
  if(key==='cell'&&r.lineage.source_group==='heo2003'){const {mountHeoAverage}=await import('./heo2003-average-viewer.mjs');if(await mountHeoAverage(panel,r))return;}
  if(key==='cell'&&r.lineage.source_group==='lian2021'){const {mountLianBulk,eligibleBulkContexts}=await import('./lian2021-bulk-viewer.mjs');if(eligibleBulkContexts(r).length){await mountLianBulk(panel,r);return;}}
  availability??=fetch(siteURL('assets/crystal-references/unit-cell-availability.json')).then(response=>response.ok?response.json():{record_exceptions:{}});
  const exception=(await availability).record_exceptions?.[r.record_id];
  if(exception?.kind==='not_applicable_nonperiodic'){panel.classList.add('reader-structure-not-applicable');panel.append(el('h3','Unit-cell coordinates not reported'),el('p',exception.note,'reader-note'));for(const evidence of exception.evidence||[]){const citation=el('p',undefined,'reader-note');citation.append(el('small',evidence.source_id+' · '+evidence.locator));panel.append(citation);}panel.append(link('Inspect structure evidence →',recordURL(r.record_id)+'#structures','reader-data-link'));return;}
  panel.append(el('h3','Unit-cell coordinates unresolved'),el('p',exception?.note||'The source characterization is retained below. A suitable phase-specific coordinate model has not been verified for this specimen.','reader-note'),link('Inspect structure evidence →',recordURL(r.record_id)+'#structures','reader-data-link'));
  for(const ref of exception?.reference_links||[])panel.append(link(ref.label||'Reference source ↗',ref.url||ref));
  }catch(error){panel.append(el('p','This structure view could not load. The complete evidence record remains available.','reader-note'));console.error(error);}
 }
 await select(refs.length?'cell':'particle');
 return {empty:await structureViewsEmpty(r,refs,finite,panels)};
}
// True when the views hold nothing for this record except standard placeholders:
// no reference or custom unit cell, no non-applicability note, no product fact,
// morphology illustration or source-figure morphology.
const CUSTOM_CELL_SOURCES=new Set(['heo2003','lian2021']);
export async function structureViewsEmpty(r,refs,finite,panels){
 if(refs.length||finite.length||CUSTOM_CELL_SOURCES.has(r.lineage?.source_group))return false;
 availability??=fetch(siteURL('assets/crystal-references/unit-cell-availability.json')).then(response=>response.ok?response.json():{record_exceptions:{}});
 try{if((await availability).record_exceptions?.[r.record_id]?.kind==='not_applicable_nonperiodic')return false;}catch{return false;}
 const particle=panels.querySelector?.('#reader-structure-particle');
 if(!particle)return false;
 return !particle.querySelector('.reader-product-facts > div, .reader-product-illustration, .reader-figure-morphology');
}
