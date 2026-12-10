import assert from 'node:assert/strict';
import {createHash,webcrypto} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import test from 'node:test';
import {createReaderRecordPresentationLoader} from '../static/reader-presentation-loader.mjs';

const first='abcdef0123456789abcdef0123456789';
const contents={schema:'nanoxtalsyn-reader-block-bucket/1',blocks:{[first]:[{label:'same shared object'}]}};
const bytes=JSON.stringify(contents)+'\n';
const pin=createHash('sha256').update(bytes).digest('hex');
const fixture={schema:'nanoxtalsyn-shared-reader-record/1',blocks:{a:pin},
  view:{source_id:'paper-a',figures:{_shared_reader_block:first},availability:{reference_cell:false}}};

test('exact shared record values are hydrated once per fixed same-origin bucket',async()=>{
 const requested=[];
 const load=createReaderRecordPresentationLoader({crypto:webcrypto,legacy:()=>{throw Error('legacy not applicable');},
   fetcher:async addr=>{
    const path=new URL(addr).pathname;requested.push(path);
    if(path.endsWith('_shared-blocks-a.json'))return new Response(bytes);
    return new Response(JSON.stringify(fixture));
   }});
 const expected={source_id:'paper-a',figures:contents.blocks[first],availability:{reference_cell:false}};
 assert.deepEqual(await Promise.all([load('one'),load('two')]),[expected,expected]);
 assert.equal(requested.filter(u=>u.endsWith('_shared-blocks-a.json')).length,1);
});

test('all reference pins are mandatory and changed shared bytes never render',async()=>{
 const load=createReaderRecordPresentationLoader({crypto:webcrypto,fetcher:async addr=>
  new Response(String(addr).endsWith('_shared-blocks-a.json')?bytes+' ':JSON.stringify(fixture))});
 await assert.rejects(load('changed'),/checksum differs/);
 const unsafe=createReaderRecordPresentationLoader({crypto:webcrypto,fetcher:async()=>new Response(JSON.stringify({
   ...fixture,blocks:{'../other':pin}
 }))});
 await assert.rejects(unsafe('unsafe'),/Invalid shared Reader/);
});

test('packed internal dictionary preserves the original pinned block and rejects substitutions',async()=>{
 const route='data/reader/records/_shared-blocks-a.json';
 const large={...contents,blocks:{[first]:[{label:'same original labelled atom '.repeat(500)}]}};
 const original=Buffer.from(JSON.stringify(large)+'\n');
 const hash=input=>createHash('sha256').update(input).digest('hex');
 const digest=hash(original), view={...fixture,blocks:{a:digest}};
 const wrap=(raw,path=route)=>JSON.stringify({schema:'nanoxtalsyn-internal-index-transport/1',path,
   length:raw.length,sha256:hash(raw),gzip:gzipSync(raw).toString('base64')});
 const instance=wire=>createReaderRecordPresentationLoader({crypto:webcrypto,fetcher:async addr=>
   new Response(String(addr).endsWith('_shared-blocks-a.json')?wire:JSON.stringify(view))});
 const exact=await instance(wrap(original))('exact');
 assert.deepEqual(exact,{source_id:'paper-a',figures:large.blocks[first],availability:{reference_cell:false}});
 await assert.rejects(instance(wrap(original,'data/reader/records/_shared-blocks-b.json'))('wronglocation'),/Invalid (?:packed )?internal index/);
 const changed=Buffer.from(JSON.stringify({...large,blocks:{[first]:[{label:'new original labelled atom '.repeat(500)}]}})+'\n');
 await assert.rejects(instance(wrap(changed))('wrongdigest'),/Invalid (?:packed )?internal index|checksum differs/);
});
