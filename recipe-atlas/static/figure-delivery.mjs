import deployments from './figure-delivery-index.mjs?v=0.56.0';

const MIRROR='https://cuiyist.github.io/nanoxtalsyn2/';
const MIRROR3='https://cuiyist.github.io/nanoxtalsyn3/';
const CROP=/^assets\/(?:paper-reviews|figures|source-figures)\/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*\/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.(?:png|jpe?g|webp|avif|svg)$/i;
const PUBLIC_FORMAT=/\.(?:webp|avif|svg)$/;
const SHA=/^[a-f0-9]{64}$/;

export function figureDeliveryURL(original, base=import.meta.url, data=deployments){
 const url=new URL(original,base);
 if(typeof original!=='string')return url;
 const end=original.search(/[?#]/),path=end<0?original:original.slice(0,end);
 if(!CROP.test(path)||!Object.hasOwn(data,path))return url;
 const row=data[path];
 if(!Array.isArray(row)||row.length!==3)throw Error('Invalid figure display route');
 const [host,key,sha]=row;
 if(!['mirror','mirror3','main'].includes(host)||typeof key!=='string'||!CROP.test(key)||
    (host==='mirror3'&&(!path.startsWith('assets/paper-reviews/')||!key.startsWith('assets/paper-reviews/')))||
    !PUBLIC_FORMAT.test(key)||typeof sha!=='string'||!SHA.test(sha))throw Error('Invalid figure display address');
 // The linked original hash remains evidence metadata. A rendered derivative
 // is fetched only under its own exact approved path and cache identity.
 const result=new URL(key,host==='mirror3'?MIRROR3:host==='mirror'?MIRROR:base);
 result.searchParams.set('sha',sha);
 result.hash=url.hash;
 return result;
}
