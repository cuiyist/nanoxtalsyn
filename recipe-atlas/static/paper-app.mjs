import {mountPaperDrawings} from './recipe-process-drawing.mjs?v=0.56.2-0ff5babf8536';
import {renderPendingVariants} from './pending-variants.mjs';
import {expandReaderJSON} from './reader-json-transport.mjs?v=0.56.0';
const $=id=>document.getElementById(id),id=new URLSearchParams(location.search).get('id');
function node(tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e;}
function link(text,url){const a=node('a',text);a.href=url;return a;}
try{if(!/^paper-[a-f0-9]+$/.test(id||''))throw Error('Select a paper from the source library.');const path='data/papers/'+id+'.json';const res=await fetch(path,{cache:'no-store'});if(!res.ok)throw Error('Paper record not found.');const p=await expandReaderJSON(await res.json(),path);if(p.id!==id)throw Error('Paper record identity differs.');document.title=(p.title||p.doi)+' · NanoXtalSyn';$('paper-title').textContent=p.title||'Title awaiting verification';$('paper-doi').textContent=p.doi;$('paper-doi').href=p.doiUrl;
 $('paper-review').textContent=p.fullDocumentReview?(p.fullDocumentReview.label||'Supplied-document review')+'. Experimental omissions remain explicit.':p.reviewStatus==='selected_recipes_reviewed'?'Selected recipes reviewed; full-paper coverage remains source-specific.':p.reviewStatus==='source_extracted'?'Synthesis and product information linked to source pages.':p.reviewStatus==='published_benchmark'?'Published experimental series; the parameter table does not supply complete preparation protocols.':'Indexed automatically. Detailed recipe and figure review is pending.';
 $('paper-title-status').textContent=p.titleVerifiedFromSelectedRecord?(p.reviewStatus==='source_extracted'?'Title linked to the source record.':'Title checked against a reviewed source record.'):'Bibliographic title candidate: '+(p.titleMetadata?.origin||'metadata')+'; '+(p.titleMetadata?.confidence||'unverified')+' confidence.';
 if(p.fullDocumentReview)$('paper-full-review').append(link('Open full review · '+p.fullDocumentReview.pages+' pages · '+p.fullDocumentReview.figures+' original figures →',p.fullDocumentReview.url));
 renderPendingVariants($('paper-full-review'),p.pending_variants);
 const c=p.coverage;$('paper-coverage').textContent=`Local documents: ${c.localDocumentCount??'not in bulk snapshot'} · Main candidate: ${c.mainDocumentAvailable?'present':'not linked'} · SI candidate: ${c.supportingDocumentAvailable?'present':'not linked'}. Filename grouping is not proof of a matching supplement.`;
 $('paper-extraction').textContent=(p.reviewStatus==='source_extracted'?'':Object.entries(c.extractionStatusCounts||{}).map(([k,v])=>k.replaceAll('_',' ')+': '+v).join(' · '))+(c.mainSupportingExactDuplicate?' · Main/SI files include an exact-content duplicate.':'')+(c.documentRoleMismatchCount?' · '+c.documentRoleMismatchCount+' document(s) have a filename/heading role mismatch.':'');
 const host=$('paper-records');for(const rid of [...p.reviewedRecordIds,...p.extractedRecordIds||[],...p.benchmarkRecordIds]){const line=node('p','');line.append(link(rid,'records/'+rid+'.html'));host.append(line);}if(!host.children.length)host.append(node('p','No reviewed training record has been created for this paper yet.'));
 const index=await (await fetch('data/materials-index.json',{cache:'no-store'})).json();for(const formula of p.materials){const m=index.materials.find(m=>m.formula===formula);if(m){const line=node('p','');line.append(link(m.formula+' · '+m.name,m.url));$('paper-materials').append(line);}}
 if(!$('paper-materials').children.length)$('paper-materials').append(node('p','No verified synthesis contribution has been assigned to a published material page. This paper remains searchable for review.'));
 $('paper-source-note').textContent='This page provides bibliographic provenance and source locators. The full paper remains in the local research corpus and is not redistributed here.';
 if (Array.isArray(p.ac1Drawings) && p.ac1Drawings.length) {
   try {
     const {loadReaderRecordPresentation} = await import('./reader-presentation-loader.mjs?v=0.56.0');
     const loadRecord = async ref => {
       const path = 'data/records/' + ref.record_id + '.json';
       const response = await fetch(new URL(path, import.meta.url), {cache:'no-store'});
       if (!response.ok) throw Error('Record unavailable');
       const bytes = await response.arrayBuffer();
       const sha = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
                              b => b.toString(16).padStart(2,'0')).join('');
       if (sha !== ref.source_record_sha256) throw Error('Drawing input mismatch');
       return JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(bytes));
     };
     if (!await mountPaperDrawings(host, p, loadReaderRecordPresentation, loadRecord))
       throw Error('Drawing input mismatch');
   } catch {
     host.after(node('p','Recipe drawing unavailable. See the linked records.'));
   }
 }
}catch(e){$('paper-review').textContent=e.message;console.error(e);}
