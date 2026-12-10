import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash, webcrypto} from 'node:crypto';
import {CHEMICAL_REFS_SCHEMA,CHEMICAL_OVERLAY_SCHEMA,expandChemicalSlice,
        makeSharedChemicalEntryLoader,makeChemicalOverlayLoader} from '../static/chemical-slice-references.mjs';

test('shared entry hash and scope preserve order, overrides and nearby state unchanged', async()=>{
 const shared={id:'water',caption:'reference water'};
 const local={id:'stock',caption:'quoted stock role'};
 const raw=JSON.stringify({entries:[shared,{id:'unrelated',name:'out of scope'}]});
 const sha=createHash('sha256').update(raw).digest('hex');
 let requests=0;
 const load=makeSharedChemicalEntryLoader(new URL('https://example.test/site/chem/'),{crypto:webcrypto,fetcher:async url=>{
   assert.equal(url.href,'https://example.test/site/chem/registry.json?sha='+sha);
   requests++;return new Response(raw);
 }});
 const slice={schema:CHEMICAL_REFS_SCHEMA,registry:{entries:[local]},bindings:{keep:true},solutionContexts:[{id:'p'}],
              entry_refs:{order:['stock','water'],shared:['water'],registry_sha256:sha}};
 const [a,b]=await Promise.all([expandChemicalSlice(slice,load),expandChemicalSlice(slice,load)]);
 assert.deepEqual(a,{schema:'mattersyn-reader-chemicals/1',registry:{entries:[local,shared]},bindings:{keep:true},solutionContexts:[{id:'p'}]});
 assert.deepEqual(a,b);
 assert.equal(requests,1);
 await assert.rejects(expandChemicalSlice({...slice,entry_refs:{...slice.entry_refs,order:['stock','unknown'],shared:['unknown']}},load),/missing entry/);
});

test('shared table fails closed on wrong bytes',async()=>{
 const load=makeSharedChemicalEntryLoader(new URL('https://example.test/site/chem/'),{crypto:webcrypto,fetcher:async()=>new Response('{}')});
 await assert.rejects(load('0'.repeat(64)),/checksum differs/);
});

test('hash-checked scoped overlays retain order, binding notes and existing base references',async()=>{
 const id='d'.repeat(32);
 const enriched={id:'ligand',caption:'Exact scoped depiction',chemistryTag:'Zn²⁺'};
 const local={id:'sample',label:'not a compound substitute'};
 const entry={id:'water',caption:'Stock solvent reference'};
 const raw=JSON.stringify({schema:'nanoxtalsyn-chemical-overlay-bucket/1',entries:{[id]:enriched}});
 const pin=createHash('sha256').update(raw).digest('hex');
 let hits=0;
 const overlay=makeChemicalOverlayLoader(new URL('https://example.test/data/reader/chemicals/'),{crypto:webcrypto,fetcher:async url=>{
  assert.equal(url.href,'https://example.test/data/reader/chemicals/_enriched-d.json?sha='+pin);
  hits++;
  return new Response(raw);
 }});
 const load=async witness=>{
  assert.equal(witness,'a'.repeat(64));
  return new Map([['water',entry]]);
 };
 const partial={schema:CHEMICAL_REFS_SCHEMA,registry:{schemaVersion:2,entries:[local]},
    bindings:{notes:{phase:'stays local'}},solutionContexts:[{id:'example'}],
    entry_refs:{order:['sample','water','ligand'],shared:['water'],registry_sha256:'a'.repeat(64)}};
 const wrapped={schema:CHEMICAL_OVERLAY_SCHEMA,slice:partial,order:[0,id],buckets:{d:pin}};
 const expected={schema:'mattersyn-reader-chemicals/1',registry:{schemaVersion:2,entries:[local,entry,enriched]},
                 bindings:partial.bindings,solutionContexts:partial.solutionContexts};
 for(const current of await Promise.all([expandChemicalSlice(wrapped,load,overlay),expandChemicalSlice(wrapped,load,overlay)]))
  assert.deepEqual(current,expected);
 assert.equal(hits,1);
 await assert.rejects(expandChemicalSlice({...wrapped,order:[0,id,id]},load,overlay),/Invalid scoped chemical overlay/);
 await assert.rejects(expandChemicalSlice({...wrapped,buckets:{d:pin,c:pin}},load,overlay),/exactly cover/);
 await assert.rejects(expandChemicalSlice({...wrapped,order:[0,'d'+'e'.repeat(31)]},load,overlay),/Missing or duplicate/);
 await assert.rejects(expandChemicalSlice({...wrapped,order:[1,id]},load,overlay),/entry order/);
});

test('scoped chemical bucket rejects mismatched bytes before using entries',async()=>{
 const load=makeChemicalOverlayLoader(new URL('https://example.test/data/reader/chemicals/'),{
   crypto:webcrypto,fetcher:async()=>new Response('{}')
 });
 await assert.rejects(load('0','0'.repeat(64)),/checksum differs/);
 await assert.rejects(load('../one/','0'.repeat(64)),/Unbound scoped/);
});
