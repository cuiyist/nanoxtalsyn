// AC1 is Reader presentation metadata. Never add these drawings to a figure table.
import {selectProtocolArt} from './protocol-art-binding.mjs';

const label = 'NanoXtalSyn process drawing made from the recipe, not a figure from the paper.';
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const key = value => typeof value === 'string' && /^[a-z0-9][a-z0-9-]*$/.test(value);

function rows(record, view) {
  const id = record?.record_id, mark = view?.ac1_process_drawing;
  const art = view?.protocol_art, ops = record?.operations, source = view?.source;
  if (!key(id) || !Object.hasOwn(view || {}, 'ac1_process_drawing') ||
      mark?.schema !== 'nanoxtalsyn-ac1/1' || mark.record_id !== id ||
      !hash(mark.source_record_sha256) || mark.source_record_sha256 !== source?.input_sha256 ||
      source.data_path !== 'data/records/' + id + '.json' || source.json_pointer !== '' ||
      !view.source_id || view.source_id !== record.lineage?.source_group ||
      record.quality?.review_status !== 'source_extracted' ||
      typeof view.scopeLabel !== 'string' || !view.scopeLabel.trim() ||
      record.revision !== 1 || record.reader_role !== 'synthesis_route' ||
      Object.hasOwn(view, 'figure_citations') || Object.hasOwn(view, 'figure_citations_by_exact_asset') ||
      !Array.isArray(view.figures) || view.figures.length || art?.record_id !== id ||
      !Array.isArray(ops) || !ops.length || !Array.isArray(art.bindings) ||
      !art.bindings.every(b => b && typeof b === 'object') ||
      !Array.isArray(mark.steps) || mark.steps.length !== ops.length ||
      art.bindings.length !== ops.length) return null;

  const seen = new Set();
  for (const [i, op] of ops.entries()) {
    const item = art.bindings[i], proof = mark.steps[i];
    if (!key(op?.id) || seen.has(op.id) || item?.operation_id !== op.id ||
        !Array.isArray(proof) || proof.length !== 3 || proof[0] !== op.id ||
        !hash(proof[1]) || proof[1] !== item.asset_sha256 || proof[2] !== item.source_locator ||
        item.asset_path !== 'assets/protocol/' + id + '-' + op.id + '.svg' ||
        !/^(Main PDF|Supporting information) p\.[1-9][0-9]*$/.test(item.source_locator) ||
        !Array.isArray(op.evidence) || op.evidence.length !== 1 ||
        op.evidence[0]?.source_id !== view.source_id || op.evidence[0]?.locator !== item.source_locator ||
        selectProtocolArt(art, record, op) !== item) return null;
    seen.add(op.id);
  }
  return art.bindings;
}

function element(name, text, cls) {
  const node = document.createElement(name);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

export function mountProcessDrawing(host, record, view) {
  const items = rows(record, view);
  if (!items) return false;
  const box = element('div', undefined, 'reader-figure-gallery');
  box.dataset.processDrawing = record.record_id;
  const figure = element('figure', undefined, 'reader-process-drawing');
  figure.style.margin = '0';
  const picker = element('select');
  picker.setAttribute('aria-label', 'Recipe step');
  picker.style.maxWidth = '100%';
  for (const [i, op] of record.operations.entries()) {
    picker.append(element('option', 'Step ' + (i + 1) + ' · ' + op.action));
  }
  const note = element('p', label, 'reader-note');
  const caption = element('figcaption', undefined, 'reader-figure-caption');
  caption.setAttribute('aria-live', 'polite');
  const open = element('a');
  open.target = '_blank';
  open.rel = 'noopener';
  const image = element('img', undefined, 'reader-figure-image');
  image.style.maxWidth = '100%';
  image.loading = 'lazy';
  open.append(image);
  function show(i) {
    const item = items[i], op = record.operations[i];
    // Protocol artwork is already hosted locally. Never send it to the paper-figure router.
    open.href = image.src = new URL(item.asset_path, import.meta.url).href;
    image.alt = label + ' Step ' + (i + 1) + ': ' + op.action;
    open.setAttribute('aria-label', 'Enlarge · ' + image.alt);
    caption.replaceChildren(element('strong', op.label), element('p', item.caption),
                            element('small', item.source_locator));
  }
  picker.onchange = () => show(picker.selectedIndex);
  show(0);
  figure.append(open, caption);
  box.append(note, picker, figure);
  host.append(box);
  return true;
}

// Called only for a sparse, generated per-paper index. No fallback to another
// source, another recipe, a full review or the previous gallery.
export async function mountPaperDrawings(host, paper, loadView, loadRecord) {
  const refs = paper.ac1Drawings;
  if (!Array.isArray(refs) || !refs.length || !Array.isArray(paper.extractedRecordIds)) return false;
  const ids = new Set();
  for (const ref of refs) {
    const id = ref?.record_id;
    if (!key(id) || ids.has(id) || !hash(ref.source_record_sha256) ||
        paper.extractedRecordIds.filter(k => k === id).length !== 1 ||
        paper.reviewedRecordIds?.includes(id) || paper.benchmarkRecordIds?.includes(id)) return false;
    ids.add(id);
  }
  const section = element('section', undefined, 'record-section');
  section.append(element('h2', 'Recipe process drawings'));
  for (const ref of refs) {
    const id = ref.record_id;
    const [record, view] = await Promise.all([loadRecord(ref), loadView(id)]);
    const source = record?.sources?.[0];
    if (record?.record_id !== id || !paper.doi || record.sources?.length !== 1 ||
        !source?.doi || source.doi.toLowerCase() !== paper.doi.toLowerCase() ||
        source.id !== ref.source_id || source.id !== view?.source_id ||
        view?.ac1_process_drawing?.source_record_sha256 !== ref.source_record_sha256) return false;
    const heading = element('h3');
    const link = element('a', record.title || id);
    link.href = new URL('records/' + id + '.html', import.meta.url).href;
    heading.append(link);
    section.append(heading);
    if (!mountProcessDrawing(section, record, view)) return false;
  }
  host.after(section);
  return true;
}
