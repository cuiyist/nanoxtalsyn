import assert from 'node:assert/strict';
import {test} from 'node:test';
import {relocatedFile} from '../static/legacy-delivery.mjs';

const site='https://cuiyist.github.io/nanoxtalsyn-site/';
const relative='assets/paper-reviews/paper/figure.png';
const target=relative.replace('.png','.webp');
const digest='f'.repeat(64);
const archive='https://github.com/cuiyist/nanoxtalsyn-site/releases/download/data-'+'0'.repeat(40)+'/synthesis-records.zip';

test('exact historic figure and bundle bookmarks have a browser fallback',()=>{
 assert.equal(relocatedFile(site+relative+'?secret=private#panel',{assets:{[relative]:['mirror',target,digest]}}),
  `https://cuiyist.github.io/nanoxtalsyn2/${target}?sha=${digest}#panel`);
 assert.equal(relocatedFile(site+'data/records.part0001.jsonl?stale=1',{archives:{'data/records.part0001.jsonl':archive}}),archive);
});

test('unlisted URLs, other repos and hostile redirect targets fail closed',()=>{
 assert.equal(relocatedFile(site+relative),null);
 assert.equal(relocatedFile(site+'records/record-a.html',{archives:{'records/record-a.html':archive}}),null);
 assert.equal(relocatedFile('https://cuiyist.github.io/other/'+relative),null);
 assert.equal(relocatedFile(site+'data/records.part0001.jsonl',{archives:{'data/records.part0001.jsonl':'https://example.org/other'}}),null);
 assert.equal(relocatedFile(site+'assets/%xx'),null);
});
