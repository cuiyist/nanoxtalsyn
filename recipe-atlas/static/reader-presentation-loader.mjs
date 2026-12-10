import {expandReaderJSON} from './reader-json-transport.mjs?v=0.56.0';
import {recoverIndexBytes} from './internal-catalog-transport.mjs?v=0.56.0-index2';
// One shared promise cache for monolith, legacy split and bounded verified parts.
const BASE='reader-presentation.json';
const MARKER='_reader_registry_split';
const TABLES=['records','materials','figures_by_source'];
const MAX_PART_BYTES=80*1024*1024;
const MAX_PARTS=1024;
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
function tables(value){if(!object(value)||TABLES.some(k=>!object(value[k])))throw Error('Invalid Reader tables');}
function partRefs(marker){
 if(!object(marker))throw Error('Invalid public Reader split marker');
 let refs;
 if(Object.keys(marker).sort().join(',')==='part,schema,sha256'&&marker.schema==='reader-presentation-two-part/1')refs=[{part:marker.part,sha256:marker.sha256}];
 else if(Object.keys(marker).sort().join(',')==='parts,schema'&&marker.schema==='reader-presentation-parts/1')refs=marker.parts;
 else throw Error('Invalid public Reader split marker');
 if(!Array.isArray(refs)||!refs.length||refs.length>MAX_PARTS)throw Error('Invalid public Reader split marker count');
 for(const [i,ref]of refs.entries())if(!object(ref)||Object.keys(ref).sort().join(',')!=='part,sha256'||ref.part!==`reader-presentation.part${i+2}.json`||typeof ref.sha256!=='string'||!(/^[0-9a-f]{64}$/).test(ref.sha256))throw Error('Invalid public Reader split marker');
 return refs;
}
export function createReaderPresentationLoader({fetcher=(...a)=>globalThis.fetch(...a),crypto=globalThis.crypto}={}){
 const cache=new Map();
 async function bytes(url){const response=await fetcher(url,{cache:'no-store'});if(!response.ok)throw Error('Unavailable '+url);const raw=new Uint8Array(await response.arrayBuffer());if(raw.byteLength>=MAX_PART_BYTES)throw Error('Reader part exceeds byte limit');return raw;}
 const parse=raw=>JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
 async function read(url){
  const base=parse(await bytes(url));tables(base);
  if(!own(base,MARKER))return base;
  const refs=partRefs(base[MARKER]);
  if(!crypto?.subtle)throw Error('Reader checksum verification unavailable');
  const result={...base};delete result[MARKER];
  for(const ref of refs){
  const raw=await bytes(new URL(ref.part,url).href);
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),b=>b.toString(16).padStart(2,'0')).join('');
  if(digest!==ref.sha256)throw Error('Reader part checksum differs');
  const part=parse(raw);tables(part);
  if(Object.keys(part).sort().join(',')!==[...TABLES].sort().join(','))throw Error('Unexpected Reader part fields');
  for(const table of TABLES){
   if(Object.keys(part[table]).some(key=>own(result[table],key)))throw Error('Duplicate Reader keys across parts');
   result[table]={...result[table],...part[table]};
  }
  }
  return result;
 }
 return function load(url){
  const key=new URL(String(url),import.meta.url);
  if(!key.pathname.endsWith('/'+BASE))return Promise.reject(Error('Use the fixed public Reader path'));
  if(!cache.has(key.href))cache.set(key.href,read(key.href));
  return cache.get(key.href);
 };
}
export const loadReaderPresentations=createReaderPresentationLoader();

export function createReaderRecordPresentationLoader({fetcher=(...a)=>globalThis.fetch(...a),legacy=loadReaderPresentations,crypto=globalThis.crypto}={}){
 const cache=new Map();
 const buckets=new Map();
 const parse=bytes=>JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
 async function loadBucket(base, key, pin){
  const url=new URL('_shared-blocks-'+key+'.json',base).href;
  const ref=url+'#'+pin;
  if(!buckets.has(ref))buckets.set(ref,(async()=>{
   if(!crypto?.subtle)throw Error('Reader block checksum verification unavailable');
   const response=await fetcher(url,{cache:'no-store'});
   if(!response.ok)throw Error('Reader block bucket unavailable');
   const bytes=new Uint8Array(await response.arrayBuffer());
   if(bytes.byteLength>=MAX_PART_BYTES)throw Error('Reader block bucket exceeds byte limit');
   const relative='data/reader/records/_shared-blocks-'+key+'.json';
   const {value}=await recoverIndexBytes(bytes,relative,{digest:pin,crypto});
   if(!object(value)||value.schema!=='nanoxtalsyn-reader-block-bucket/1'||!object(value.blocks)||
      Object.keys(value).length!==2)throw Error('Invalid Reader block bucket');
   return value.blocks;
  })());
  return buckets.get(ref);
 }
 async function expand(base,value){
  if(value.schema!=='nanoxtalsyn-shared-reader-record/1')return value;
  if(Object.keys(value).length!==3||!object(value.view)||!object(value.blocks)||
      Object.entries(value.blocks).some(([k,sha])=>!/^[a-f0-9]$/.test(k)||typeof sha!=='string'||!/^[a-f0-9]{64}$/.test(sha)))
   throw Error('Invalid shared Reader presentation');
  const used=new Set();
  const fields=await Promise.all(Object.entries(value.view).map(async ([name,field])=>{
   if(!object(field)||!own(field,'_shared_reader_block'))return [name,field];
   const id=field._shared_reader_block;
   if(Object.keys(field).length!==1||typeof id!=='string'||!/^[a-f0-9]{32}$/.test(id)||!own(value.blocks,id[0]))
    throw Error('Invalid Reader block reference');
   used.add(id[0]);
   const bucket=await loadBucket(base,id[0],value.blocks[id[0]]);
   if(!own(bucket,id))throw Error('Reader block key absent');
   return [name,bucket[id]];
  }));
  if(used.size!==Object.keys(value.blocks).length)throw Error('Reader block pins do not cover exactly the referenced buckets');
  return Object.fromEntries(fields);
 }
 async function read(recordId){
  const relative='data/reader/records/'+recordId+'.json';
  const base=new URL(relative,import.meta.url);
  const response=await fetcher(base.href,{cache:'no-store'});
  // The historical combined file is used only on old sites without shards.
  if(response.status===404||response.status===410){
   const combined=await legacy(new URL('data/'+BASE,import.meta.url));
   if(combined?.representation==='record_and_material_reader_shards'){
    if(own(combined.records,recordId))throw Error('Expected Reader record shard unavailable');
    return null;
   }
   return combined?.records?.[recordId]??null;
  }
  if(!response.ok)throw Error('Reader record presentation unavailable');
  const bytes=new Uint8Array(await response.arrayBuffer());
  if(bytes.byteLength>=MAX_PART_BYTES)throw Error('Reader record presentation exceeds byte limit');
  const value=await expandReaderJSON(parse(bytes),relative,{crypto});
  if(!object(value))throw Error('Invalid Reader record presentation');
  return expand(base,value);
 }
 return function load(recordId){
  if(typeof recordId!=='string'||!(/^[A-Za-z0-9][A-Za-z0-9._-]*$/).test(recordId))return Promise.reject(Error('Invalid Reader record id'));
  if(!cache.has(recordId))cache.set(recordId,read(recordId));
  return cache.get(recordId);
 };
}
export const loadReaderRecordPresentation=createReaderRecordPresentationLoader();
