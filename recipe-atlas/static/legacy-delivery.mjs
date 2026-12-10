import figures from './figure-delivery-index.mjs?v=0.56.0';
import downloads from './legacy-download-index.mjs?v=0.56.0';
import {figureDeliveryURL} from './figure-delivery.mjs?v=0.56.0';

const SITE='https://cuiyist.github.io/nanoxtalsyn-site/';
const ARCHIVE=/^https:\/\/github\.com\/cuiyist\/nanoxtalsyn-site\/releases\/download\/data-[a-f0-9]{40}\/(?:synthesis-records|reader-presentation|recipe-structure-pairs-and-training-exports)\.zip$/;
const LEGACY_DATA=/^data\/(?:records(?:\.part\d{4,})?\.jsonl|records-manifest\.json|reader-presentation(?:\.part\d+)?\.json|reader-collection\.json|synthesis-structure-pairs\.json|exports\/[a-z_]+\.jsonl)$/;

export function relocatedFile(current, {assets=figures,archives=downloads,site=SITE}={}){
 const base=new URL(site),url=new URL(current);
 if(url.origin!==base.origin||!url.pathname.startsWith(base.pathname))return null;
 let path;
 try{path=decodeURIComponent(url.pathname.slice(base.pathname.length));}catch{return null;}
 if(Object.hasOwn(assets,path)){
  const result=figureDeliveryURL(path+url.hash,base,assets);
  return result.href!==new URL(path+url.hash,base).href?result.href:null;
 }
 if(LEGACY_DATA.test(path)&&Object.hasOwn(archives,path)&&ARCHIVE.test(archives[path]))return archives[path];
 return null;
}

if(typeof document!=='undefined'){
 const target=relocatedFile(location.href);
 if(target){
  const link=document.getElementById('replacement');
  link.href=target;
  link.textContent='Open the replacement file';
  location.replace(target);
 }
}
