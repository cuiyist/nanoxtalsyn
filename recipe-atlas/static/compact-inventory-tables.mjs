// Load the exact generated Inventory rows; preserve the original JSON fallback.
const anchors = ['Published material systems', 'Contributing papers'];
const limits = [200_000, 1_600_000];
const route = [/^(?:cdse\.html|material\.html\?id=[a-z0-9][a-z0-9_.-]*)$/,
  /^paper(?:-review)?\.html\?id=[A-Za-z0-9][A-Za-z0-9_.%+&=-]*$/];
// Some legacy SICI DOI suffixes contain entity-escaped angle brackets.
const doi = /^https:\/\/doi\.org\/10\.[0-9]{4,9}\/[^\x00-\x20"\\]+$/i;
const html = 'http://www.w3.org/1999/xhtml';

async function decode(doc, body, slot) {
  const data = body.dataset, length = Number(data.length), count = Number(data.count);
  const packets = body.querySelectorAll('script[type="application/octet-stream"]');
  const bin = packets[0]?.textContent || '';
  if (data.compactInventoryTable !== String(slot) || body.closest('section')?.querySelector('h2')?.textContent !== anchors[slot] ||
      !/^[1-9][0-9]*$/.test(data.length) || !/^[1-9][0-9]*$/.test(data.count) ||
      !Number.isSafeInteger(length) || length >= limits[slot] || !Number.isSafeInteger(count) || count > 10_000 ||
      !/^[a-f0-9]{64}$/.test(data.sha256) || packets.length !== 1 || bin.length < 28 || bin.length >= length ||
      bin.length % 4 || !/^[A-Za-z0-9+/]+={0,2}$/.test(bin)) throw Error('Invalid Inventory table envelope');
  const packed = atob(bin);
  if (btoa(packed) !== bin) throw Error('Noncanonical Inventory table encoding');
  const stream = new Blob([Uint8Array.from(packed,c=>c.charCodeAt(0))]).stream()
    .pipeThrough(new DecompressionStream('gzip')).getReader();
  const bytes = new Uint8Array(length);
  let i = 0;
  try {
    for (;;) {
      const {done,value} = await stream.read();
      if (done) break;
      if (i + value.byteLength > length) throw Error('Inventory table exceeds its declared length');
      bytes.set(value,i);
      i += value.byteLength;
    }
  } catch (error) {
    await stream.cancel().catch(()=>{});
    throw error;
  } finally { stream.releaseLock(); }
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
    n=>n.toString(16).padStart(2,'0')).join('');
  if (i !== length || hash !== data.sha256) throw Error('Inventory table integrity failure');
  const tree = doc.createElement('template');
  tree.innerHTML = '<table><tbody>'+new TextDecoder('utf-8',{fatal:true}).decode(bytes)+'</tbody></table>';
  const table = tree.content.firstElementChild, rows = table?.tBodies[0];
  if (tree.content.childNodes.length !== 1 || table?.tagName !== 'TABLE' || table.children.length !== 1 ||
      !rows || rows.childNodes.length !== count || [...rows.childNodes].some(r=>r.tagName !== 'TR'))
    throw Error('Invalid native Inventory rows');
  for (const row of rows.children) {
    if (row.namespaceURI !== html || row.attributes.length || row.childNodes.length !== (slot ? 7 : 4) ||
        [...row.childNodes].some(c=>c.tagName !== 'TD')) throw Error('Invalid native Inventory cells');
    let direct = 0, citations = 0;
    for (const el of row.querySelectorAll('*')) {
      if (el.namespaceURI !== html) throw Error('Invalid Inventory element namespace');
      const parent = el.parentElement.tagName;
      if (el.tagName === 'A') {
        if (el.attributes.length !== 1) throw Error('Invalid Inventory link attributes');
        const href = el.getAttribute('href') || '';
        if (parent === 'TD' && route[slot].test(href)) direct++;
        else if (slot && parent === 'SMALL' && doi.test(href)) citations++;
        else throw Error('Invalid Inventory link');
      } else if (el.attributes.length || !((el.tagName === 'TD' && parent === 'TR') ||
          (el.tagName === 'SMALL' && parent === 'TD'))) throw Error('Invalid nested Inventory element');
    }
    if (direct !== 1 || citations !== slot) throw Error('Incomplete Inventory row');
  }
  return [...rows.childNodes];
}

export async function restoreInventory(doc=document) {
  const slots = [...doc.querySelectorAll('tbody[data-compact-inventory-table]')];
  if (!slots.length) return;
  if (!new URL(doc.URL).pathname.endsWith('/inventory.html') || slots.length !== 2 ||
      !globalThis.crypto?.subtle || typeof DecompressionStream !== 'function') throw Error('Unexpected Inventory page or decoder');
  for (const el of slots) {
    el.setAttribute('aria-busy','true');
    const msg=el.querySelector('[role="status"]');
    if (msg) msg.textContent='Loading inventory…';
  }
  const verified=await Promise.all(slots.map((b,i)=>decode(doc,b,i)));
  slots.forEach((b,i)=>{ b.replaceChildren(...verified[i]); b.removeAttribute('aria-busy'); b.dataset.state='restored'; });
}

if (typeof document !== 'undefined') restoreInventory().catch(()=>{
  for (const b of document.querySelectorAll('tbody[data-compact-inventory-table]')) {
    b.removeAttribute('aria-busy'); b.dataset.state='error';
    const msg=b.querySelector('[role="status"]');
    if (msg) msg.textContent='Could not load this list. Use the complete inventory JSON link below.';
  }
});
