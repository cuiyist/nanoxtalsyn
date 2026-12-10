import {expandReaderJSON} from './reader-json-transport.mjs?v=0.56.0';

/** Display only registered public figure metadata; never read private caption files. */
export function figureCaptionTexts(figure={}) {
 const clean=value=>typeof value==='string'?value.trim():'';
 const primary=clean(figure.public_caption)||clean(figure.caption)||clean(figure.caption_paraphrase)||clean(figure.summary);
 const summary=clean(figure.summary),scope=clean(figure.scope_label||figure.scope);
 return [...new Set([primary,summary!==scope?summary:''].filter(text=>text&&text!==clean(figure.title)))];
}
export function appendFigureCaptions(host,figure,element){
 for(const text of figureCaptionTexts(figure))host.append(element('p',text,'reader-caption-text'));
}

export function figureSourceCitation(source){
 const clean=value=>typeof value==='string'?value.trim():'';
 const authors=Array.isArray(source?.authors)?source.authors.map(clean).filter(Boolean).join('; '):clean(source?.authors);
 const title=clean(source?.title),journal=clean(source?.journal),doi=clean(source?.doi),year=String(source?.year??'').trim();
 if(!authors||!title||!journal||!/^(18|19|20|21)\d{2}$/.test(year)||!/^10\.\d{4,9}\/[!-~]+$/.test(doi))return null;
 const href='https://doi.org/'+doi.split('/').map(encodeURIComponent).join('/');
 return {text:authors+' ('+year+'). '+title.replace(/\.$/,'')+'. '+journal.replace(/\.$/,'')+'. ',doi,href};
}

export function appendFigureCitation(host,source,element,link){
 const citation=figureSourceCitation(source);
 if(!citation)return false;
 const row=element('p',citation.text,'reader-figure-citation');
 row.append(link('DOI '+citation.doi,citation.href));
 host.append(row);
 return true;
}

export function paperFigureSource(review,figure={}){
 const paper=review?.paper,doi=paper?.doi||review?.doi;
 const stated=[review?.doi,paper?.doi,figure.source_doi,figure.doi,figure.source_locator?.doi].filter(Boolean);
 if(typeof doi!=='string'||stated.some(value=>typeof value!=='string'||value.toLowerCase()!==doi.toLowerCase()))return null;
 const explicit=paper?{...paper,doi}:null;
 if(figureSourceCitation(explicit))return explicit;
 const path=figure.public_asset,sha=figure.public_asset_sha256||figure.display_asset_sha256||figure.sha256;
 const fallback=path&&/^[a-f0-9]{64}$/.test(sha||'')?review.exactFigureCitations?.[path+':'+sha]:null;
 return typeof fallback?.doi==='string'&&fallback.doi.toLowerCase()===doi.toLowerCase()&&figureSourceCitation(fallback)?fallback:explicit;
}

let legacyCitationRequest;
export async function attachLegacyFigureCitations(review){
 if(figureSourceCitation(paperFigureSource(review)))return;
 legacyCitationRequest??=fetch(new URL('data/source-figure-display-bibliography-v1.json',import.meta.url))
  .then(response=>response.ok?response.json():null)
  .then(payload=>payload?.schema==='nanoxtalsyn-legacy-figure-citations/1'&&payload.assets?payload.assets:{})
  .catch(()=>({}));
 review.exactFigureCitations=await legacyCitationRequest;
}

const readerCitationRequests=new Map();
export async function withReaderFigureCitations(recordId,presentation,load=fetch){
 if(!presentation?.figures?.length||typeof recordId!=='string'||!/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(recordId))return presentation;
 const prefix=recordId.slice(0,2).toLowerCase();
 const relative='data/reader/figure-citations/'+prefix+'.json';
 if(!readerCitationRequests.has(prefix))readerCitationRequests.set(prefix,
  Promise.resolve().then(()=>load(new URL(relative,import.meta.url)))
   .then(response=>response.ok?response.json():null)
   .then(part=>expandReaderJSON(part,relative))
   .then(part=>part?.schema==='nanoxtalsyn-reader-figure-citations/1'?part.records:null).catch(()=>null));
 const request=readerCitationRequests.get(prefix),records=await request;
 if(!records&&readerCitationRequests.get(prefix)===request)readerCitationRequests.delete(prefix);
 const credit=records&&Object.hasOwn(records,recordId)?records[recordId]:null;
 return credit?{...presentation,figure_citations:credit.figure_citations,
                figure_citations_by_exact_asset:credit.figure_citations_by_exact_asset}:presentation;
}

/** Normalize already-public legacy caption fields; do not read original quotes. */
export function legacyFigureCaptionMetadata(figure={}) {
 return {
  title:figure.label||figure.id||'Figure',
  public_caption:figure.public_caption,
  caption:figure.caption||figure.caption_paraphrase||figure.description,
  caption_paraphrase:figure.caption_paraphrase,
  summary:figure.summary,
  scope_label:figure.scope_label,
  scope:figure.scope
 };
}
