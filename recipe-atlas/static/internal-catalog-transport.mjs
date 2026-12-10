// Exact, bounded transport for fetched display indexes. Canonical and downloaded JSON do not use it.
const SCHEMA='nanoxtalsyn-internal-index-transport/1';
const PRODUCT_CONTEXT='assets/chemical-registry/product-contexts.json';
const CRYSTAL_REGISTRY='assets/crystal-references/registry.json';
const FINITE_PBSE='assets/crystal-references/models/pbse-illustrative-block.json';
const LIMITS=Object.freeze({
 'assets/chemical-registry/registry.json':15_000_000,
 'assets/chemical-registry/bindings.json':13_000_000,
 'assets/chemical-registry/solution-components.json':6_000_000,
 'assets/chemical-registry/reader-3d-reference-overrides.json':6_000_000,
 [PRODUCT_CONTEXT]:4_000_000,
 [CRYSTAL_REGISTRY]:3_000_000,
 [FINITE_PBSE]:3_000_000,
 'data/library-index.json':7_000_000,
 'data/reader-morphology-interpretations.json':3_500_000
});
const text=new TextDecoder('utf-8',{fatal:true});
const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const hex=/^[a-f0-9]{64}$/;
const BUCKET_PATH=/^data\/reader\/records\/_shared-blocks-([a-f0-9])\.json$/;
const MOLECULE_PATH=/^assets\/chemical-registry\/models\/[a-z0-9][a-z0-9_.-]*\.json$/;
const MAX_PLAIN=80*1024*1024;
const limitFor=path=>(Object.hasOwn(LIMITS,path)?LIMITS[path]:
 (typeof path==='string'&&BUCKET_PATH.test(path)?2_000_000:
  typeof path==='string'&&MOLECULE_PATH.test(path)?300_000:0));

export async function recoverIndexBytes(bytes,relative,{digest,crypto=globalThis.crypto}={}){
 const limit=limitFor(relative);
 if(!limit||!(bytes instanceof Uint8Array)||!bytes.length||bytes.length>=MAX_PLAIN||
    (digest!==undefined&&(typeof digest!=='string'||!hex.test(digest))))throw Error('Invalid internal index scope');
 let objectValue=JSON.parse(text.decode(bytes));
 if(!object(objectValue))throw Error('Invalid internal index');
 if(objectValue.schema===SCHEMA){
  const e=objectValue;
  const {length,sha256,gzip}=e;
  if(bytes.length>=limit||Object.keys(e).sort().join(',')!=='gzip,length,path,schema,sha256'||e.path!==relative||
     !Number.isInteger(length)||length<1||length>limit||
     typeof sha256!=='string'||!hex.test(sha256)||(digest!==undefined&&digest!==sha256)||
     typeof gzip!=='string'||gzip.length<28||gzip.length>=length||gzip.length%4!==0||
     !/^[A-Za-z0-9+/]+={0,2}$/.test(gzip)||!crypto?.subtle||typeof DecompressionStream!=='function')
   throw Error('Invalid packed internal index');
  const packed=atob(gzip);
  if(btoa(packed)!==gzip)throw Error('Noncanonical internal index encoding');
  const compressed=Uint8Array.from(packed,x=>x.charCodeAt(0));
  const stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
  bytes=new Uint8Array(length);let at=0;
  try{
   while(true){
    const {done,value}=await stream.read();
    if(done)break;
    if(at+value.byteLength>length)throw Error('Internal index output exceeds its declared size');
    bytes.set(value,at);at+=value.byteLength;
   }
  }catch(error){
   await stream.cancel().catch(()=>{});
   throw error;
  }finally{stream.releaseLock();}
  if(at!==length)throw Error('Internal index output length differs');
  digest=sha256;
  objectValue=JSON.parse(text.decode(bytes));
  if(!object(objectValue)||objectValue.schema===SCHEMA)throw Error('Nested internal index envelope');
 }
 if(digest!==undefined){
  if(!crypto?.subtle)throw Error('Internal index checksum verification unavailable');
  const seen=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
  if(digest!==seen)throw Error('Internal index checksum differs');
 }
 if(relative==='assets/chemical-registry/reader-3d-reference-overrides.json'&&(
    objectValue.schema!=='MatterSyn-reader-chemical-reference-overlay/1'||!object(objectValue.entries)||
    ![objectValue.originalRegistrySha256,objectValue.originalBindingsSha256].every(v=>typeof v==='string'&&hex.test(v))))
  throw Error('Invalid internal chemical-reference overlay');
 if(relative===PRODUCT_CONTEXT&&(!object(objectValue.recordContexts)||!object(objectValue.sourceNotices)||
    objectValue.schema!=='mattersyn-source-product-contexts/1'))
  throw Error('Invalid product context catalogue');
 if(relative===CRYSTAL_REGISTRY&&(!Array.isArray(objectValue.entries)||!Array.isArray(objectValue.excluded_materials)||
    objectValue.schema_version!=='mattersyn-reference-registry/1'))
  throw Error('Invalid crystal reference catalogue');
 if(relative===FINITE_PBSE&&(!Array.isArray(objectValue.atoms)||objectValue.id!=='sashchiuk-2004-pbse-ideal-reference-finite'||
    objectValue.formula!=='PbSe'||objectValue.representation!=='finite_illustrative_particle'||objectValue.evidence_type!=='illustrative'||
    objectValue.periodic!==false||objectValue.training_eligible!==false||objectValue.measured_sample_structure!==false))
  throw Error('Invalid finite reference illustration');
 if(BUCKET_PATH.test(relative)&&(!object(objectValue.blocks)||Object.keys(objectValue).length!==2||
    objectValue.schema!=='nanoxtalsyn-reader-block-bucket/1'))
  throw Error('Invalid typed Reader block bucket');
 if(MOLECULE_PATH.test(relative)&&(typeof objectValue.id!=='string'||!Array.isArray(objectValue.atoms)||
    !Array.isArray(objectValue.bonds)||typeof objectValue.coordinateUnits!=='string'||
    typeof objectValue.has3D!=='boolean'||typeof objectValue.allowRotation!=='boolean'))
  throw Error('Invalid molecular coordinate model');
 return {bytes,value:objectValue};
}

export async function readInternalIndex(response,path,options){
 if(!response.ok)throw Error('Internal index is unavailable');
 const limit=limitFor(path);
 const size=response.headers?.get('Content-Length');
 if(!limit||(size&&(!/^\d+$/.test(size)||Number(size)>=MAX_PLAIN)))throw Error('Internal index exceeds its byte limit');
 return (await recoverIndexBytes(new Uint8Array(await response.arrayBuffer()),path,options)).value;
}

let crystalRegistryRequest, productContextRequest;
export function crystalReferenceIndex(){
 return crystalRegistryRequest??=fetch(new URL(CRYSTAL_REGISTRY,import.meta.url),{cache:'no-store'})
  .then(r=>readInternalIndex(r,CRYSTAL_REGISTRY));
}
export function crystalProductContexts(){
 return productContextRequest??=fetch(new URL(PRODUCT_CONTEXT,import.meta.url),{cache:'no-store'})
  .then(r=>readInternalIndex(r,PRODUCT_CONTEXT));
}
export function readCrystalModel(response,path,digest){
 if(path!==FINITE_PBSE)return response.json();
 if(typeof digest!=='string'||!hex.test(digest))throw Error('The finite illustration is missing its original digest');
 return readInternalIndex(response,path,{digest});
}
export function readMolecularModel(response,path,digest){
 if(!MOLECULE_PATH.test(path))return response.json();
 if(typeof digest!=='string'||!hex.test(digest))throw Error('The molecular model is missing its original digest');
 return readInternalIndex(response,path,{digest});
}
