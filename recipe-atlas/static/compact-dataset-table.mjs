// Restore the bounded, hash-checked Data-page pair table without changing its routes.
const cap = 3_100_000;
const record = /^records\/[a-z0-9][a-z0-9_.-]*\.html$/;
const tags = new Set(['TR', 'TD', 'A', 'SMALL']);
const status = body => body.querySelector('[role="status"]');

export async function restorePairTable(doc = document) {
  const all = [...doc.querySelectorAll('tbody[data-compact-pair-table]')];
  if (!all.length) return;
  const [body] = all, spec = body.dataset;
  if (!new URL(doc.URL).pathname.endsWith('/dataset.html') || all.length !== 1 || spec.compactPairTable !== '1' ||
      !body.closest('.pair-row-browser') || !globalThis.crypto?.subtle || typeof DecompressionStream !== 'function')
    throw Error('Unexpected compact pair table page or decoder');
  const length = Number(spec.length), n = Number(spec.count);
  const packets = body.querySelectorAll('script[type="application/octet-stream"]'), [encoded] = packets;
  const value = encoded?.textContent;
  if (!/^[1-9][0-9]*$/.test(spec.length) || !/^[1-9][0-9]*$/.test(spec.count) ||
      !Number.isSafeInteger(length) || !Number.isSafeInteger(n) || length >= cap || n > 10_000 ||
      !/^[a-f0-9]{64}$/.test(spec.sha256) || packets.length !== 1 || !value ||
      value.length >= length || value.length % 4 || !/^[A-Za-z0-9+/]+={0,2}$/.test(value))
    throw Error('Malformed compact pair table');
  body.setAttribute('aria-busy', 'true');
  const msg = status(body);
  if (msg) msg.textContent = 'Loading synthesis pairs…';
  const packed = atob(value);
  if (btoa(packed) !== value) throw Error('Noncanonical pair table encoding');
  const reader = new Blob([Uint8Array.from(packed, c => c.charCodeAt(0))]).stream()
    .pipeThrough(new DecompressionStream('gzip')).getReader();
  const bytes = new Uint8Array(length);
  let offset = 0;
  try {
    for (;;) {
      const {done, value: part} = await reader.read();
      if (done) break;
      if (offset + part.byteLength > length) throw Error('Pair table exceeds its declared length');
      bytes.set(part, offset);
      offset += part.byteLength;
    }
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally {
    reader.releaseLock();
  }
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    n => n.toString(16).padStart(2, '0')).join('');
  if (offset !== length || digest !== spec.sha256) throw Error('Pair table integrity failure');
  const fragment = doc.createElement('template');
  fragment.innerHTML = '<table><tbody>' + new TextDecoder('utf-8', {fatal:true}).decode(bytes) + '</tbody></table>';
  const table = fragment.content.firstElementChild, rows = table?.tBodies[0];
  if (fragment.content.childNodes.length !== 1 || table?.tagName !== 'TABLE' || table.children.length !== 1 ||
      !rows || rows.children.length !== n || [...rows.childNodes].some(x => x.nodeType !== 1 || x.tagName !== 'TR'))
    throw Error('Unexpected generated synthesis-pair rows');
  let links = 0;
  for (const item of rows.querySelectorAll('*')) {
    if (!tags.has(item.tagName) || item.namespaceURI !== 'http://www.w3.org/1999/xhtml')
      throw Error('Unexpected pair table element');
    if (item.tagName === 'A') {
      if (item.attributes.length !== 1 || !record.test(item.getAttribute('href') || ''))
        throw Error('Invalid pair table record link');
      links++;
    } else if (item.attributes.length) {
      throw Error('Unexpected pair table attribute');
    }
  }
  if (links !== n) throw Error('Missing pair table record link');
  body.replaceChildren(...rows.childNodes);
  body.removeAttribute('aria-busy');
  body.dataset.state = 'restored';
}

if (typeof document !== 'undefined') restorePairTable().catch(() => {
  for (const body of document.querySelectorAll('tbody[data-compact-pair-table]')) {
    body.removeAttribute('aria-busy');
    body.dataset.state = 'error';
    const message = status(body);
    if (message) message.textContent = 'Could not load the inline table. Use the synthesis pairs download above.';
  }
});
