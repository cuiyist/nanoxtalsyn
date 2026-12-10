// Additional Y4 check. It supplements, and does not replace, the normal
// affected-route/ten-benchmark browser check or anonymous byte verification.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';

export const ROUTE_TYPES = ['home','material','record','paper','paper-review','library','inventory','dataset','evidence'];
const ADDITIONAL_TYPES = ['legacy-protocol','legacy-landing','characterization','crystallography','compatibility'];
const SITE = 'https://cuiyist.github.io/nanoxtalsyn-site/';
const MIRROR = 'https://cuiyist.github.io/nanoxtalsyn2/';
const MIRROR3 = 'https://cuiyist.github.io/nanoxtalsyn3/';
const DOWNLOADS = 'https://github.com/cuiyist/nanoxtalsyn-site/releases/download/';
const names = ['synthesis-records.zip','reader-presentation.zip','recipe-structure-pairs-and-training-exports.zip'];
const safeRelative = /^(?:[A-Za-z0-9_][A-Za-z0-9_./-]*\.html)(?:\?[A-Za-z0-9_=&%.-]+)?(?:#[A-Za-z0-9_%-]+)?$/;
const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
const assetPath=(asset,origin)=>new URL(asset).pathname.slice(new URL(origin).pathname.length);

export function primaryInventoryDigest(inventory) {
 const compare=(a,b)=>Buffer.compare(Buffer.from(a),Buffer.from(b));
 return digest('{'+Object.keys(inventory).sort(compare).map(path=>JSON.stringify(path)+':'+
  JSON.stringify({bytes:inventory[path].bytes,sha256:inventory[path].sha256})).join(',')+'}');
}

export function validatePlan(plan, stage) {
 assert.match(plan.sourceCommit,/^[a-f0-9]{40}$/);
 assert.ok(Array.isArray(plan.routes));
 const types = new Set();
 for(const r of plan.routes) {
  assert.ok(ROUTE_TYPES.includes(r.kind)||ADDITIONAL_TYPES.includes(r.kind));types.add(r.kind);
  assert.ok(safeRelative.test(r.path)&&!r.path.split(/[/?#]/).includes('..'));
  if(r.path==='progress.html') {
   assert.ok(r.kind==='compatibility'&&r.previousRedirect==='dataset.html'&&r.ready==='#catalog-results',
    'The known legacy progress address must reach the existing dataset');
  } else if(r.previousRedirect) {
   assert.ok(r.kind==='legacy-landing'&&safeRelative.test(r.previousRedirect)&&!r.previousRedirect.split(/[/?#]/).includes('..'));
  }
  assert.ok(typeof r.ready==='string'&&r.ready.length>0);
  if(r.figure) {
   assert.match(r.figure.doi,/^10\.\d{4,9}\/\S+$/);
   for(const field of ['image','citation','open','large','largeCitation'])assert.ok(typeof r.figure[field]==='string'&&r.figure[field].length);
  }
 }
 assert.ok(ROUTE_TYPES.every(t=>types.has(t)),'A required browser page type is missing');
 const review = plan.routes.find(r=>r.kind==='paper-review'&&r.figure);
 assert.ok(review?.figure?.doi&&review.figure.image&&review.figure.citation&&review.figure.open&&review.figure.large&&review.figure.largeCitation);
 assert.match(review.figure.doi,/^10\.\d{4,9}\/\S+$/);
 assert.ok(plan.routes.some(r=>r.kind==='material'&&r.figure));
 if(stage) {
  assert.equal(stage.source_commit,plan.sourceCommit,'Browser plan must use the exact assembled Source');
  assert.ok(stage.main_inventory&&typeof stage.main_inventory==='object');
  const pages=new Set(plan.routes.map(r=>r.path.split(/[?#]/)[0]));
  const checked=Object.keys(stage.main_inventory).filter(k=>k.endsWith('.html')&&!k.startsWith('records/'));
  assert.ok(checked.length>0&&pages.has('index.html'));
  assert.deepEqual(checked.filter(page=>!pages.has(page)),[],'Each non-record HTML page in the exact stage needs a test');
  assert.ok([...pages].every(page=>Object.hasOwn(stage.main_inventory,page)),'Browser plan contains a page that is not in the exact stage');
  assert.ok(plan.routes.some(r=>r.kind==='record'&&r.path.startsWith('records/')),'Check an actual published record page');
  for(const [origin,inventory] of [[MIRROR,stage.mirror_inventory],[MIRROR3,stage.mirror3_inventory]]) {
   if(origin===MIRROR&&!stage.mirror3_inventory) continue;
   if(inventory) assert.ok(plan.routes.some(r=>r.figure?.expectedAsset?.startsWith(origin)&&
     Object.hasOwn(inventory,assetPath(r.figure.expectedAsset,origin))),
     'Check a product figure delivered by each exact figure mirror, with citation and zoom');
  }
 }
 return plan;
}

function target(base,route) {
 const assembled=new URL(route,base);
 assert.equal(assembled.origin,base.origin);
 assert.ok(assembled.pathname.startsWith(base.pathname));
 return assembled.href;
}

export async function routeRequest(route, request, {pageBase,mirrorBase,mirror3Base,preview}) {
 const href=route.request().url();
 const bindings=[[SITE,pageBase],[MIRROR,mirrorBase]];
 if(mirror3Base)bindings.push([MIRROR3,mirror3Base]);
 if(bindings.some(([,local])=>href.startsWith(local.href)))return route.continue();
 if(preview) for(const [official,local] of bindings){
  if(href.startsWith(official)){
   const response=await request.get(target(local,href.slice(official.length)),{maxRedirects:0});
   assert.ok(response.status()<300||response.status()>=400,'Private preview must not relay a redirect to the network');
   return route.fulfill({response});
  }
 }
 return route.abort();
}

async function checkFigure(page, spec) {
 const decodeVisible = e => new Promise((resolve,reject)=>{
  const deadline=performance.now()+15000;
  const wait=async ()=>{
   if(e.complete&&e.naturalWidth) {
    try { await e.decode(); resolve(e.currentSrc); }
    catch(error) { reject(error); }
   } else if(performance.now()>=deadline) {
    reject(Error('The exact figure did not load after becoming visible'));
   } else requestAnimationFrame(wait);
  };
  wait();
 });
 const image=page.locator(spec.image).first();
 await image.scrollIntoViewIfNeeded();
 const src=await image.evaluate(decodeVisible);
 if(spec.expectedAsset) assert.equal(src,new URL(spec.expectedAsset).href,'The figure uses its pinned delivery address');
 const citation=page.locator(spec.citation).locator('a').first();
 await citation.waitFor({state:'visible'});
 assert.equal(await citation.getAttribute('href'),'https://doi.org/'+spec.doi);
 await page.locator(spec.open).first().click();
 const large=page.locator(spec.large).first();
 const zoom=await large.evaluate(decodeVisible);
 assert.equal(zoom,src,'The thumbnail and enlarged view must use the exact same approved display asset');
 const enlargementCitation=page.locator(spec.largeCitation).locator('a').first();
 await enlargementCitation.waitFor({state:'visible'});
 assert.equal(await enlargementCitation.getAttribute('href'),'https://doi.org/'+spec.doi);
 return src;
}

export async function checkRoutes(chromium, plan, {base, mirror, mirror3, output, stage}) {
 assert.ok(stage,'Supply the exact assembled main inventory for the full route check');
 validatePlan(plan,stage);
 const pageBase=new URL(base),mirrorBase=new URL(mirror);
 const mirror3Base=mirror3?new URL(mirror3):null;
 assert.equal(Boolean(stage.mirror3_inventory),Boolean(mirror3Base),'Include the exact third host in the browser test');
 const preview=[pageBase,mirrorBase,...(mirror3Base?[mirror3Base]:[])].every(x=>x.hostname==='127.0.0.1');
 assert.ok(preview||pageBase.href===SITE&&mirrorBase.href===MIRROR&&(!mirror3Base||mirror3Base.href===MIRROR3));
 fs.mkdirSync(output);
 const browser=await chromium.launch();
 const rows=[];
 try {
  for(const [device,viewport] of Object.entries({desktop:{width:1280,height:800},phone:{width:375,height:812}})) {
   const context=await browser.newContext({viewport,serviceWorkers:'block'});
   await context.route('**/*',route=>routeRequest(route,context.request,{pageBase,mirrorBase,mirror3Base,preview}));
   try {
    const snapshot=await context.request.get(target(pageBase,'data/release-snapshot.json'),{maxRedirects:0});
    assert.ok(snapshot.ok(),'Exact candidate snapshot is unavailable');
    const raw=await snapshot.body();
    const pin=stage.main_inventory['data/release-snapshot.json'];
    assert.ok(pin&&pin.bytes===raw.length&&pin.sha256===digest(raw),'Preview does not serve the assembled snapshot');
    assert.equal(JSON.parse(raw).source_commit,plan.sourceCommit);
    for(const [i,spec] of plan.routes.entries()) {
     const page=await context.newPage();
     const errors=[];page.on('pageerror',e=>errors.push(e.message));
     try {
      const response=await page.goto(target(pageBase,spec.path),{waitUntil:'domcontentloaded',timeout:90000});
      if(!preview&&spec.path==='404.html') assert.equal(response?.status(),404,'Preserve the existing public not-found page');
      else assert.ok(response?.ok(),`${spec.kind} unavailable at ${spec.path}`);
      await page.locator(spec.ready).first().waitFor({state:'visible',timeout:45000});
      const route=await page.evaluate(()=>location.pathname);
      assert.equal(route,new URL(spec.previousRedirect||spec.path,pageBase).pathname,'Existing page address changed behavior');
      if(spec.path==='progress.html') {
       const entry=await context.request.get(target(pageBase,spec.path),{maxRedirects:0});
       const bytes=await entry.body(),pin=stage.main_inventory[spec.path];
       assert.ok(entry.ok()&&pin&&bytes.length===pin.bytes&&digest(bytes)===pin.sha256,
        'The existing progress entry itself must serve the exact checked link page');
      }
      const asset=spec.figure?await checkFigure(page,spec.figure):null;
      if(asset&&stage.mirror3_inventory) {
       for(const [origin,location,inventory] of [[MIRROR,mirrorBase,stage.mirror_inventory],[MIRROR3,mirror3Base,stage.mirror3_inventory]]) {
        if(!asset.startsWith(origin))continue;
        const leaf=assetPath(asset,origin),pin=inventory[leaf];
        const fetched=await context.request.get(target(location,leaf),{maxRedirects:0});
        assert.ok(fetched.ok()&&pin,'Preview does not serve an exact approved mirror figure');
        const raw=await fetched.body();
        assert.ok(raw.length===pin.bytes&&digest(raw)===pin.sha256,'Preview mirror figure does not match the approved inventory');
       }
      }
      if(spec.kind==='dataset') {
       for(const name of names) {
        const href=DOWNLOADS+'data-'+plan.sourceCommit+'/'+name;
        await page.locator(`a[href="${href}"]`).last().waitFor({state:'visible'});
       }
      }
      assert.deepEqual(errors,[]);
      await page.screenshot({path:path.join(output,`${device}-${i}-${spec.kind}.png`)});
      rows.push({device,kind:spec.kind,route:spec.path,figure:!!spec.figure,passed:true,
                 ...(stage.mirror3_inventory&&asset?{figure_asset:asset}:{})});
     } finally { await page.close(); }
    }
   } finally {
    await context.unrouteAll({behavior:'wait'});
    await context.close();
   }
  }
 } finally { await browser.close(); }
 const receipt={source_commit:plan.sourceCommit,base:pageBase.href,mirror:mirrorBase.href,route_checks:rows,
                primary_inventory_sha256:primaryInventoryDigest(stage.main_inventory),
                passed:true,anonymous:!preview,byte_verification_is_separate:true};
 if(mirror3Base) {
  receipt.mirror3=mirror3Base.href;
  receipt.mirror3_inventory_sha256=primaryInventoryDigest(stage.mirror3_inventory);
 }
 fs.writeFileSync(path.join(output,'receipt.json'),JSON.stringify(receipt,null,2)+'\n',{flag:'wx'});
 return receipt;
}

if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url) {
 const [planFile,stageFile,base,mirror,output,mirror3]=process.argv.slice(2);
 assert.ok(planFile&&stageFile&&base&&mirror&&output,'plan.json, exact stage JSON, primary base, mirror base, new output directory');
 const require=createRequire(path.join(process.env.PLAYWRIGHT_DIR||process.cwd(),'package.json'));
 const {chromium}=require('playwright');
 const result=await checkRoutes(chromium,JSON.parse(fs.readFileSync(planFile,'utf8')),
  {base,mirror,mirror3,output,stage:JSON.parse(fs.readFileSync(stageFile,'utf8'))});
 console.log(JSON.stringify({passed:result.passed,route_checks:result.route_checks.length,anonymous:result.anonymous}));
}
