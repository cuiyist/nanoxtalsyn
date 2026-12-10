import test from 'node:test';
import assert from 'node:assert/strict';
import {createReaderRecordPresentationLoader} from '../static/reader-presentation-loader.mjs';

const jsonResponse=value=>new Response(JSON.stringify(value),{status:200,headers:{'Content-Type':'application/json'}});

test('uses a single exact per-record presentation instead of the combined site copy',async()=>{
 const calls=[];
 const view={source_id:'sample', figures:[], protocol_art:{record_id:'demo',bindings:[]}};
 const load=createReaderRecordPresentationLoader({fetcher:async url=>{calls.push(url);return jsonResponse(view);},
   legacy:async()=>assert.fail('combined fallback must not be used for an existing shard')});
 assert.deepEqual(await Promise.all([load('demo'),load('demo')]),[view,view]);
 assert.equal(calls.length,1);
 assert.match(calls[0],/\/data\/reader\/records\/demo\.json$/);
});

test('can fall back on old public builds, but not damaged or mismatched current files',async()=>{
 let reads=0;
 const old = createReaderRecordPresentationLoader({fetcher:async()=>new Response(null,{status:404}),
   legacy:async url=>{assert.match(url.href,/\/data\/reader-presentation\.json$/);reads++;return {records:{demo:{figures:[]}}};}});
 assert.deepEqual(await old('demo'),{figures:[]});
 assert.equal(reads,1);
 const invalid=createReaderRecordPresentationLoader({fetcher:async()=>jsonResponse([]),legacy:async()=>assert.fail('not an old-site case')});
 await assert.rejects(invalid('demo'),/Invalid Reader record presentation/);
 await assert.rejects(invalid('../demo'),/Invalid Reader record id/);
});

test('a compact catalogue distinguishes valid absence from a broken known shard',async()=>{
 const load=createReaderRecordPresentationLoader({fetcher:async()=>new Response(null,{status:404}),
  legacy:async()=>({representation:'record_and_material_reader_shards',records:{known:{}}})});
 assert.equal(await load('absent'),null);
 await assert.rejects(load('known'),/Expected Reader record shard unavailable/);
});
