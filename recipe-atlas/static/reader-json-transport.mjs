// Decompress only an explicitly pinned, bounded scoped Reader JSON document.
export const SCHEMA='nanoxtalsyn-reader-json-transport/1';
const MAX=1_000_000;
const SCOPE=/^data\/(?:reader\/(?:(?:records|chemicals)\/[A-Za-z0-9][A-Za-z0-9._-]*|figure-citations\/[a-z0-9][a-z0-9._-]?)|papers\/paper-[a-f0-9]+)\.json$/;
const object=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
const decode=bytes=>JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));

export async function expandReaderJSON(value,rel,{crypto=globalThis.crypto}={}){
 if(!object(value)||value.schema!==SCHEMA)return value;
 if(Object.keys(value).sort().join(',')!=='gzip,length,path,schema,sha256'||
    typeof rel!=='string'||!SCOPE.test(rel)||value.path!==rel||
    !Number.isInteger(value.length)||value.length<1||value.length>=MAX||
    typeof value.sha256!=='string'||!(/^[a-f0-9]{64}$/).test(value.sha256)||
    typeof value.gzip!=='string'||!value.gzip.length||value.gzip.length>=value.length||
    !(/^[A-Za-z0-9+/]+={0,2}$/).test(value.gzip)||value.gzip.length%4!==0)
  throw Error('Invalid compact scoped Reader header');
 if(typeof DecompressionStream!=='function'||!crypto?.subtle)throw Error('Scoped Reader verification unavailable');
 const compressed=Uint8Array.from(atob(value.gzip),c=>c.charCodeAt(0));
 const reader=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
 const bytes=new Uint8Array(value.length);
 let size=0;
 try{
  while(true){
   const {done,value:chunk}=await reader.read();
   if(done)break;
   if(size+chunk.byteLength>bytes.byteLength)throw Error('Scoped Reader output exceeds its exact declared size');
   bytes.set(chunk,size);size+=chunk.byteLength;
  }
 } catch(error){
  await reader.cancel().catch(()=>{});
  throw error;
 } finally {
  reader.releaseLock();
 }
 if(size!==bytes.byteLength)throw Error('Scoped Reader output length differs');
 const pin=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),n=>n.toString(16).padStart(2,'0')).join('');
 if(pin!==value.sha256)throw Error('Scoped Reader output checksum differs');
 const restored=decode(bytes);
 if(!object(restored)||restored.schema===SCHEMA)throw Error('Nested compact scoped Reader envelope');
 return restored;
}
