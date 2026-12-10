import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {test} from 'node:test';
import {ROUTE_TYPES,primaryInventoryDigest,routeRequest,validatePlan} from './check_compact_release_routes.mjs';

const figure={doi:'10.0000/fixture',image:'.thumbnail',citation:'.caption',open:'.open',large:'.large',largeCitation:'.modal-caption'};
const plan={sourceCommit:'a'.repeat(40),routes:ROUTE_TYPES.map(kind=>({kind,path:kind+'.html',ready:'main',
  ...(['paper-review','material'].includes(kind)?{figure}:{})}))};

test('Y4 needs each page type and visible figure citation checks',()=>{
 assert.equal(validatePlan(plan),plan);
 assert.throws(()=>validatePlan({...plan,routes:plan.routes.filter(r=>r.kind!=='paper')}));
 assert.throws(()=>validatePlan({...plan,routes:plan.routes.map(r=>r.kind==='material'?{...r,figure:null}:r)}));
});

test('Y4 exact routes cannot switch to a different host or a parent address',()=>{
 for(const path of ['https://elsewhere.invalid/index.html','assets/../index.html','//elsewhere.invalid/index.html'])
  assert.throws(()=>validatePlan({...plan,routes:plan.routes.map(r=>r.kind==='home'?{...r,path}:r)}));
});

test('the historical progress entry must reach a ready dataset, never an arbitrary redirect',()=>{
 const progress={kind:'compatibility',path:'progress.html',previousRedirect:'dataset.html',ready:'#catalog-results'};
 const full={...plan,routes:[...plan.routes,progress]};
 assert.equal(validatePlan(full),full);
 for(const changes of [{previousRedirect:null},{previousRedirect:'inventory.html'},{ready:'body'}])
  assert.throws(()=>validatePlan({...plan,routes:[...plan.routes,{...progress,...changes}]}),/known legacy progress address/);
 assert.throws(()=>validatePlan({...plan,routes:[...plan.routes,{...progress,path:'different.html'}]}));
});

test('the assembled inventory requires each additional historic HTML page',()=>{
 const routes=plan.routes.map(r=>r.kind==='home'?{...r,path:'index.html'}:r.kind==='record'?{...r,path:'records/example.html'}:r);
 const made={...plan,routes};
 const main_inventory=Object.fromEntries([...routes.map(r=>r.path),'older-method.html','records/another.html'].map(p=>[p,{}]));
 const stage={source_commit:plan.sourceCommit,main_inventory};
 assert.throws(()=>validatePlan(made,stage),/Each non-record HTML page/);
 const complete={...made,routes:[...routes,{kind:'legacy-protocol',path:'older-method.html',ready:'main'}]};
 assert.equal(validatePlan(complete,stage),complete);
 assert.throws(()=>validatePlan(complete,{...stage,source_commit:'b'.repeat(40)}),/exact assembled Source/);
});

test('inventory hash uses stable sorted UTF-8 ordering and exact byte pins',()=>{
 const raw='{"plain":{"bytes":0,"sha256":"one"},"µ":{"bytes":1,"sha256":"two"}}';
 const rows={'µ':{sha256:'two',bytes:1},plain:{bytes:0,sha256:'one'}};
 assert.equal(primaryInventoryDigest(rows),createHash('sha256').update(raw).digest('hex'));
 assert.notEqual(primaryInventoryDigest({...rows,plain:{bytes:1,sha256:'one'}}),primaryInventoryDigest(rows));
});

test('Y4 Playwright routes use loopback fixtures and never relay external redirects',async()=>{
 const options={pageBase:new URL('http://127.0.0.1:8190/nanoxtalsyn-site/'),
  mirrorBase:new URL('http://127.0.0.1:8191/nanoxtalsyn2/'),preview:true};
 const calls=[];
 const browserRoute=url=>({request:()=>({url:()=>url}),continue:()=>calls.push('continue'),abort:()=>calls.push('abort'),
  fulfill:({response})=>calls.push(response.status())});
 const request={get:async (href,config)=>{
  calls.push(href);assert.deepEqual(config,{maxRedirects:0});return {status:()=>200};
 }};
 await routeRequest(browserRoute(options.pageBase.href+'material.html?id=sample'),request,options);
 await routeRequest(browserRoute('https://cuiyist.github.io/nanoxtalsyn2/assets/paper-reviews/example.webp?sha=abc'),request,options);
 await routeRequest(browserRoute('https://example.invalid/unreleased.webp'),request,options);
 assert.deepEqual(calls,['continue',options.mirrorBase.href+'assets/paper-reviews/example.webp?sha=abc',200,'abort']);
 await assert.rejects(routeRequest(browserRoute('https://cuiyist.github.io/nanoxtalsyn-site/index.html'),
  {get:async()=>({status:()=>302})},options),/must not relay a redirect/);
});
