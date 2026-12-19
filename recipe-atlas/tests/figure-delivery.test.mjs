import assert from 'node:assert/strict';
import {test} from 'node:test';
import {figureDeliveryURL} from '../static/figure-delivery.mjs';

const root='https://cuiyist.github.io/nanoxtalsyn-site/reader-app.mjs';
const path='assets/paper-reviews/paper-a/figure-2.png';
const derived='assets/paper-reviews/paper-a/figure-2.webp';
const sha='7'.repeat(64);
const url=(asset,routes)=>figureDeliveryURL(asset,root,routes).href;

test('byte-exact intake images and mapped older images use only their own mirror paths',()=>{
 assert.equal(url(path+'#panel',{[path]:['mirror',path,sha]}),
              'https://cuiyist.github.io/nanoxtalsyn2/'+path+'?sha='+sha+'#panel');
 const old='assets/figures/example/plot.png';
 const dest='assets/paper-reviews/source-mirror/figures/example/plot.png';
 assert.equal(url(old,{[old]:['mirror3',dest,sha]}),'https://cuiyist.github.io/nanoxtalsyn3/'+dest+'?sha='+sha);
 for(const key of [dest.replace('plot','other'),path,old]){
  assert.throws(()=>url(old,{[old]:['mirror3',key,sha]}),/Invalid figure display address/);
 }
});

test('full builds retain their original exact local path and cache identity',()=>{
 assert.equal(url(path+'?sha=original'),new URL(path+'?sha=original',root).href);
 assert.equal(url('assets/source-links/figure.svg'),new URL('assets/source-links/figure.svg',root).href);
 assert.equal(url('https://doi.org/10.1/example'), 'https://doi.org/10.1/example');
});

test('same figure binding can use a hash-bound WebP on either authorized site',()=>{
 assert.equal(url(path+'?sha=old#panel-a',{[path]:['mirror',derived,sha]}),
              'https://cuiyist.github.io/nanoxtalsyn2/'+derived+'?sha='+sha+'#panel-a');
 assert.equal(url(path,{[path]:['main',derived,sha]}), new URL(derived+'?sha='+sha,root).href);
});

test('same figure and panel link can use a hash-bound AVIF without changing the original route',()=>{
 const target=derived.replace('.webp','.avif');
 assert.equal(url(path+'?sha=original#part',{[path]:['mirror',target,sha]}),
              'https://cuiyist.github.io/nanoxtalsyn2/'+target+'?sha='+sha+'#part');
 assert.throws(()=>url(path,{[path]:['mirror',target+'.pdf',sha]}),/Invalid figure display address/);
});

test('third Pages origin carries exactly scoped paper-review figures, preserving the hash and panel',()=>{
 const target=derived.replace('.webp','.avif');
 assert.equal(url(path+'#panel-a',{[path]:['mirror3',target,sha]}),
              'https://cuiyist.github.io/nanoxtalsyn3/'+target+'?sha='+sha+'#panel-a');
 const unsupported='assets/source-figures/example/figure.png';
 assert.throws(()=>url(unsupported,{[unsupported]:['mirror3',unsupported.replace('.png','.webp'),sha]}),
               /Invalid figure display address/);
});

test('routes cannot remap links, other hosts, dot paths or arbitrary assets',()=>{
 for(const rule of [['other',derived,sha],['mirror','https://wrong.example/a.webp',sha],
                    ['mirror','assets/figures/../a.webp',sha],['main',derived,'broken'],
                    ['main','assets/chemical-registry/reference.webp',sha]])
   assert.throws(()=>url(path,{[path]:rule}),/Invalid figure display address/);
 assert.equal(url('data/records/approved.json',{'data/records/approved.json':['mirror',derived,sha]}),
              new URL('data/records/approved.json',root).href);
});
