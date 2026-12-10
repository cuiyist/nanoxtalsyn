import {recoverIndexBytes} from './internal-catalog-transport.mjs?v=0.56.0-index1';
// Reconstitute the exact scoped chemical view from one shared, checksum-bound table.
export const CHEMICAL_REFS_SCHEMA='nanoxtalsyn-reader-chemical-references/1';
export const CHEMICAL_OVERLAY_SCHEMA='nanoxtalsyn-chemical-overlay-slice/1';
const INLINE_SCHEMA='mattersyn-reader-chemicals/1';
const OVERLAY_BUCKET='nanoxtalsyn-chemical-overlay-bucket/1';
const HEX=/^[a-f0-9]{64}$/;
const ENTRY=/^[a-f0-9]{32}$/;
const object=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const unique=values=>Array.isArray(values)&&values.every(x=>typeof x==='string'&&x.length>0)&&new Set(values).size===values.length;

export function makeSharedChemicalEntryLoader(base,{fetcher=(...args)=>fetch(...args),crypto=globalThis.crypto}={}){
 const cache=new Map();
 return function load(sha){
  if(typeof sha!=='string'||!(/^[a-f0-9]{64}$/).test(sha))return Promise.reject(Error('Unbound chemical table digest'));
  if(!cache.has(sha))cache.set(sha,(async()=>{
   if(!crypto?.subtle)throw Error('Chemical table checksum verification unavailable');
   const result=await fetcher(new URL('registry.json?sha='+sha,base),{cache:'force-cache'});
   if(!result.ok)throw Error('Shared chemical table unavailable');
   const raw=new Uint8Array(await result.arrayBuffer());
   const {value}=await recoverIndexBytes(raw,'assets/chemical-registry/registry.json',{digest:sha,crypto});
   if(!Array.isArray(value?.entries)||!unique(value.entries.map(x=>x?.id)))throw Error('Invalid shared chemical identity table');
   return new Map(value.entries.map(entry=>[entry.id,entry]));
  })());
  return cache.get(sha);
 };
}

export function makeChemicalOverlayLoader(base,{fetcher=(...args)=>fetch(...args),crypto=globalThis.crypto}={}){
 const cache=new Map();
 return function load(prefix,sha){
  if(typeof prefix!=='string'||!/^[a-f0-9]$/.test(prefix)||typeof sha!=='string'||!HEX.test(sha))
   return Promise.reject(Error('Unbound scoped chemical entry bucket'));
  const key=prefix+':'+sha;
  if(!cache.has(key))cache.set(key,(async()=>{
   if(!crypto?.subtle)throw Error('Scoped chemical checksum verification unavailable');
   const result=await fetcher(new URL('_enriched-'+prefix+'.json?sha='+sha,base),{cache:'force-cache'});
   if(!result.ok)throw Error('Scoped chemical entry bucket unavailable');
   const size=result.headers?.get('Content-Length');
   if(size&&(!/^\d+$/.test(size)||Number(size)>=1024*1024))throw Error('Scoped chemical entry bucket exceeds limit');
   const raw=new Uint8Array(await result.arrayBuffer());
   if(raw.length>=1024*1024)throw Error('Scoped chemical entry bucket exceeds limit');
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),n=>n.toString(16).padStart(2,'0')).join('');
   if(digest!==sha)throw Error('Scoped chemical bucket checksum differs');
   const value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
   if(!object(value)||Object.keys(value).length!==2||value.schema!==OVERLAY_BUCKET||!object(value.entries)||
      !Object.keys(value.entries).length||Object.entries(value.entries).some(([id,entry])=>
       !id.startsWith(prefix)||!ENTRY.test(id)||!object(entry)||typeof entry.id!=='string'||!entry.id))
    throw Error('Invalid scoped chemical entry bucket');
   return value.entries;
  })());
  return cache.get(key);
 };
}

async function restoreOverlay(wrapper,load){
 const {slice,order,buckets}=wrapper;
 if(Object.keys(wrapper).length!==4||!object(slice)||
    ![INLINE_SCHEMA,CHEMICAL_REFS_SCHEMA].includes(slice.schema)||
    !Array.isArray(slice.registry?.entries)||!unique(slice.registry.entries.map(entry=>entry?.id))||
    !Array.isArray(order)||!order.length||new Set(order).size!==order.length||!object(buckets)||
    Object.entries(buckets).some(([key,pin])=>!/^[a-f0-9]$/.test(key)||typeof pin!=='string'||!HEX.test(pin))||
    typeof load!=='function')throw Error('Invalid scoped chemical overlay');
 const local=slice.registry.entries;
 const used=new Set();
 let inline=0;
 for(const id of order){
  if(Number.isInteger(id)&&id===inline&&inline<local.length){inline++;continue;}
  if(typeof id!=='string'||!ENTRY.test(id)||!own(buckets,id[0]))throw Error('Invalid scoped chemical entry order');
  used.add(id[0]);
 }
 if(!used.size||used.size!==Object.keys(buckets).length||inline!==local.length)
  throw Error('Scoped chemical references do not exactly cover the slice');
 const tables=Object.fromEntries(await Promise.all([...used].map(async key=>[key,await load(key,buckets[key])])));
 const entries=order.map(id=>Number.isInteger(id)?local[id]:own(tables[id[0]],id)?tables[id[0]][id]:null);
 if(!unique(entries.map(entry=>entry?.id)))throw Error('Missing or duplicate restored chemical entry');
 return {...slice,registry:{...slice.registry,entries}};
}

export async function expandChemicalSlice(slice, load, overlays){
 if(slice?.schema===CHEMICAL_OVERLAY_SCHEMA)slice=await restoreOverlay(slice,overlays);
 if(slice?.schema!==CHEMICAL_REFS_SCHEMA)return slice;
 const refs=slice.entry_refs;
 if(!refs||!unique(refs.order)||!unique(refs.shared)||!refs.shared.length||
    !Array.isArray(slice.registry?.entries)||!unique(slice.registry.entries.map(x=>x?.id)))throw Error('Invalid chemical slice references');
 const local=new Map(slice.registry.entries.map(x=>[x.id,x]));
 const shared=new Set(refs.shared);
 if(local.size+shared.size!==refs.order.length||refs.order.some(id=>local.has(id)===shared.has(id)))throw Error('Incomplete chemical slice references');
 const common=await load(refs.registry_sha256);
 const entries=refs.order.map(id=>shared.has(id)?common.get(id):local.get(id));
 if(entries.some((x,i)=>x?.id!==refs.order[i]))throw Error('Chemical slice points to a missing entry');
 const {entry_refs,...output}=slice;
 return {...output,schema:INLINE_SCHEMA,registry:{...output.registry,entries}};
}
