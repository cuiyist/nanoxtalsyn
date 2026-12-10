import test from 'node:test';
import {createHash} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import assert from 'node:assert/strict';
import {figureCaptionTexts,appendFigureCaptions,legacyFigureCaptionMetadata,figureSourceCitation,appendFigureCitation,paperFigureSource,withReaderFigureCitations} from '../static/figure-captions.mjs';

test('long registered captions remain complete, with no sentence or length truncation',()=>{
 const caption='Synthetic full caption. '+('Long caption detail. '.repeat(100));
 assert.deepEqual(figureCaptionTexts({title:'Figure 1',caption}),[caption.trim()]);
});
test('an explicitly public caption takes precedence and raw quote payloads are not displayed',()=>{
 assert.deepEqual(figureCaptionTexts({public_caption:'Public paraphrase',caption:'Old citation',summary:'Scope',scope:'Scope',quote:'PRIVATE',raw_text:'PRIVATE'}),['Public paraphrase']);
});
test('legacy registered summary captions remain available without inventing a caption',()=>{
 assert.deepEqual(figureCaptionTexts({title:'Figure 2',summary:'Registered source caption'}),['Registered source caption']);
 assert.deepEqual(figureCaptionTexts({title:'Figure 2'}),[]);
});
test('caption and summary duplicates appear once while distinct qualifications remain',()=>{
 assert.deepEqual(figureCaptionTexts({caption:'Caption',summary:'Caption'}),['Caption']);
 assert.deepEqual(figureCaptionTexts({caption:'Caption',summary:'Qualification'}),['Caption','Qualification']);
});
test('cards and enlarged views use the same safe text append interface',()=>{
 const outputs=[];const host={append:node=>outputs.push(node)};
 appendFigureCaptions(host,{caption:'<img onerror=bad>'},(tag,text,cls)=>({tag,text,cls}));
 assert.deepEqual(outputs,[{tag:'p',text:'<img onerror=bad>',cls:'reader-caption-text'}]);
});

test('existing public paraphrases are used before summary and never private quote fields',()=>{
 assert.deepEqual(figureCaptionTexts({caption_paraphrase:'Registered legacy paraphrase',quote:'PRIVATE',raw_text:'PRIVATE'}),['Registered legacy paraphrase']);
 assert.deepEqual(figureCaptionTexts({public_caption:'Public override',caption_paraphrase:'Older paraphrase',summary:'Scope',scope:'Scope'}),['Public override']);
 assert.deepEqual(figureCaptionTexts({caption:'Explicit caption',caption_paraphrase:'Older paraphrase'}),['Explicit caption']);
});

test('concise captions and title dedup remain intact after adding the public fallback',()=>{
 assert.deepEqual(figureCaptionTexts({title:'Figure 1',caption_paraphrase:'Brief TEM image'}),['Brief TEM image']);
 assert.deepEqual(figureCaptionTexts({title:'Brief TEM image',caption_paraphrase:'Brief TEM image'}),[]);
 assert.deepEqual(figureCaptionTexts({title:'Figure 1',quote:'PRIVATE',raw_caption:'PRIVATE'}),[]);
});

test('legacy card/modal normalization retains public description fallback without copying raw fields',()=>{
 const metadata=legacyFigureCaptionMetadata({label:'Figure 2',description:'Existing public description',quote:'PRIVATE',raw_text:'PRIVATE'});
 assert.deepEqual(figureCaptionTexts(metadata),['Existing public description']);
 assert.equal(metadata.title,'Figure 2');
 assert.equal(JSON.stringify(metadata).includes('PRIVATE'),false);
 assert.deepEqual(figureCaptionTexts(legacyFigureCaptionMetadata({label:'Figure 2',caption_paraphrase:'Public paraphrase',description:'Description fallback'})),['Public paraphrase']);
});

test('figure credit requires all five citation fields and always constructs a DOI resolver link',()=>{
 const paper={authors:['A. Example','B. Author'],title:'A test paper.',journal:'A Test Journal',year:2025,doi:'10.1234/a?b#c',url:'https://wrong.example/'};
 assert.deepEqual(figureSourceCitation(paper),{text:'A. Example; B. Author (2025). A test paper. A Test Journal. ',doi:'10.1234/a?b#c',href:'https://doi.org/10.1234/a%3Fb%23c'});
 for(const key of ['authors','title','journal','year','doi'])assert.equal(figureSourceCitation({...paper,[key]:''}),null);
 assert.equal(figureSourceCitation({...paper,doi:'https://wrong.example/10.1234/a'}),null);
});

test('figure credit attaches bibliography and DOI next to the figure without HTML parsing',()=>{
 const nodes=[],host={append:item=>nodes.push(item)},el=(tag,text,cls)=>({tag,text,cls,append(link){this.link=link;}});
 const link=(text,href)=>({text,href});
 assert.equal(appendFigureCitation(host,{authors:'A. Test',title:'<ordinary text>',journal:'Test Journal',year:'2026',doi:'10.1234/test'},el,link),true);
 assert.deepEqual(nodes[0].link,{text:'DOI 10.1234/test',href:'https://doi.org/10.1234/test'});
 assert.match(nodes[0].text,/<ordinary text>/);
 assert.equal(appendFigureCitation(host,{authors:'unresolved'},el,link),false);
 assert.equal(nodes.length,1);
});

test('review-level figure credit never claims an explicitly different DOI',()=>{
 const paper={authors:'A. Test',doi:'10.1234/Test'};
 assert.equal(paperFigureSource({doi:'10.1234/test',paper},{source_doi:'10.1234/other'}),null);
 assert.deepEqual(paperFigureSource({doi:'10.1234/test',paper},{source_doi:'10.1234/test'}),paper);
 assert.equal(paperFigureSource({doi:'10.1234/wrong',paper}),null);
});

test('legacy review credit requires the exact asset digest and an agreeing DOI',()=>{
 const source={authors:'A. Test',title:'Exact source title',journal:'Fixture Journal',year:2026,doi:'10.1234/exact'};
 const asset={public_asset:'assets/review/synthetic.png',public_asset_sha256:'a'.repeat(64)};
 const r={doi:source.doi,exactFigureCitations:{[asset.public_asset+':'+asset.public_asset_sha256]:source}};
 assert.equal(paperFigureSource(r,asset),source);
 assert.equal(paperFigureSource(r,{...asset,public_asset_sha256:'b'.repeat(64)}),null);
 assert.equal(paperFigureSource(r,{...asset,source_locator:{doi:'10.1234/wrong'}}),null);
 assert.equal(paperFigureSource({...r,doi:'10.1234/wrong'},asset),null);
});

test('Reader credit sidecar selects the exact record and leaves its presentation untouched',async()=>{
 const p={figures:[{id:'figure'}]},calls=[];
 const one={paper:{doi:'10.1234/first'}},other={paper:{doi:'10.1234/second'}};
 const load=async url=>{calls.push(String(url));return {ok:true,json:async()=>({schema:'nanoxtalsyn-reader-figure-citations/1',
  records:{'zz-first':{figure_citations:one},'zz-second':{figure_citations:other}}})};};
 assert.equal((await withReaderFigureCitations('zz-first',p,load)).figure_citations,one);
 assert.equal((await withReaderFigureCitations('zz-second',p,load)).figure_citations,other);
 assert.equal(await withReaderFigureCitations('zz-absent',p,load),p);
 assert.equal(await withReaderFigureCitations('../wrong',p,load),p);
 assert.equal(calls.length,1);assert.match(calls[0],/\/data\/reader\/figure-citations\/zz\.json$/);
 assert.deepEqual(p,{figures:[{id:'figure'}]});
});

test('packed citation sidecar verifies digest and route before attaching visible credit',async()=>{
 const original={figures:[{id:'figure'}]};
 const credit={paper:{authors:'Fixture Author',title:'Public figure example',
  journal:'Fixture Journal',year:'2025',doi:'10.1234/test'}};
 const part={schema:'nanoxtalsyn-reader-figure-citations/1',
  records:{'q--test':{figure_citations:credit}}};
 const raw=Buffer.from(JSON.stringify(part).padEnd(1200,' '));
 const route='data/reader/figure-citations/q-.json';
 const capsule={schema:'nanoxtalsyn-reader-json-transport/1',path:route,length:raw.length,
  sha256:createHash('sha256').update(raw).digest('hex'),gzip:gzipSync(raw).toString('base64')};
 const fetcher=payload=>async url=>{
  assert.ok(url.pathname.endsWith(route));
  return new Response(JSON.stringify(payload));
 };
 assert.equal(await withReaderFigureCitations('q--test',original,fetcher({...capsule,sha256:'0'.repeat(64)})),original);
 assert.equal(await withReaderFigureCitations('q--test',original,fetcher({...capsule,path:'data/reader/figure-citations/w-.json'})),original);
 assert.deepEqual((await withReaderFigureCitations('q--test',original,fetcher(capsule))).figure_citations,credit);
 assert.deepEqual(original,{figures:[{id:'figure'}]});
});
