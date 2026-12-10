import test from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto,createHash} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import {expandReaderJSON,SCHEMA} from '../static/reader-json-transport.mjs';
import {createReaderRecordPresentationLoader} from '../static/reader-presentation-loader.mjs';

const scope='data/reader/records/a.json';
const value={record:'a',fields:Array(45).fill({units:'µL',label:'term remains identical'})};
const bytes=Buffer.from(JSON.stringify(value)+'\n');
const valid={schema:SCHEMA,path:scope,sha256:createHash('sha256').update(bytes).digest('hex'),
             length:bytes.length,gzip:gzipSync(bytes).toString('base64')};
test('same URL, complete UTF-8 payload, and accounted original bytes',async()=>{
 const loader=createReaderRecordPresentationLoader({crypto:webcrypto,fetcher:async req=>{
  assert.ok(req.endsWith(scope));
  return new Response(JSON.stringify(valid));
 }});
 assert.deepEqual(await loader('a'),value);
 assert.deepEqual(await expandReaderJSON(value,scope),value);
});
test('wrong path, digest, extra keys and unbounded restored payload fail closed',async()=>{
 const opts={crypto:webcrypto};
 await assert.rejects(expandReaderJSON(valid,'data/records/a.json',opts),/Invalid compact/);
 await assert.rejects(expandReaderJSON({...valid,sha256:'0'.repeat(64)},scope,opts),/checksum differs/);
 await assert.rejects(expandReaderJSON({...valid,extra:true},scope,opts),/Invalid compact/);
 await assert.rejects(expandReaderJSON({...valid,length:valid.length-1},scope,opts),/exceeds its exact/);
 await assert.rejects(expandReaderJSON({...valid,length:1_000_000},scope,opts),/Invalid compact/);
});

test('paper detail transport does not accept another paper or a raw download route',async()=>{
 const route='data/papers/paper-1abc.json';
 const packed={...valid,path:route};
 assert.deepEqual(await expandReaderJSON(packed,route,{crypto:webcrypto}),value);
 await assert.rejects(expandReaderJSON(packed,'data/papers/paper-1abd.json',{crypto:webcrypto}),/Invalid compact/);
 const publicReview='data/paper-reviews/paper-1abc.json';
 await assert.rejects(expandReaderJSON({...packed,path:publicReview},publicReview,{crypto:webcrypto}),/Invalid compact/);
});
