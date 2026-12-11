'use strict';
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const appSource = fs.readFileSync('/var/www/layout-editor/app.js', 'utf8');

function extractSlice(startMarker, endMarker) {
  const s = appSource.indexOf(startMarker);
  const e = appSource.indexOf(endMarker, s);
  assert(s >= 0 && e > s, `Cannot extract ${startMarker}..${endMarker}`);
  return appSource.slice(s, e);
}

const metaIdsCode = extractSlice('const META_IDS =', 'function emptyDraft');
const modalCode = extractSlice('function normalizeMetaNewlines', '// ==================== 8. FITUR CROP GAMBAR INTERAKTIF');

function createHarness(initialBlocks) {
  const elements = new Map();

  function makeInput(id, singleLine) {
    let val = '';
    const el = {
      id,
      singleLine,
      hidden: false,
      dataset: {},
      focused: false,
      focus() { this.focused = true; },
      get value() { return val; },
      set value(v) {
        const str = String(v ?? '');
        // Simulate real browser behavior:
        // <input type="text"> strips \r and \n; <textarea> normalizes \r\n to \n
        val = singleLine ? str.replace(/[\r\n]+/g, '') : str.replace(/\r\n?/g, '\n');
      }
    };
    elements.set(id, el);
    return el;
  }

  for (const domId of [
    'meta-judul', 'meta-penulis', 'meta-afiliasi', 'meta-sitasi', 'meta-abstrak'
  ]) {
    makeInput(domId, false);
  }
  for (const domId of [
    'meta-riwayat-diterima', 'meta-riwayat-disetujui', 'meta-riwayat-terbit',
    'meta-email', 'meta-kata-kunci'
  ]) {
    makeInput(domId, true);
  }
  elements.set('modal-metadata', { id: 'modal-metadata', hidden: true });

  const draft = { edits: {}, moves: [], deletes: [], splits: [], crops: {}, kaki_naik: {}, header_naik: {} };
  const state = {
    articleId: '624-test',
    blocks: JSON.parse(JSON.stringify(initialBlocks)),
    draft
  };

  let autoSaveCalls = 0;
  const toasts = [];
  const ctx = {
    window: { EditorState: state },
    document: { getElementById: id => elements.get(id) || null },
    getEffectiveBlock: bid => {
      const b = state.blocks.find(x => x.id === bid);
      if (!b) return null;
      const ed = state.draft.edits[bid];
      return ed && ed.text !== undefined ? Object.assign({}, b, { text: ed.text }) : b;
    },
    recordEditDraft: (bid, patch) => {
      const prev = state.draft.edits[bid] || { block_id: bid };
      state.draft.edits[bid] = Object.assign({}, prev, patch, { block_id: bid });
    },
    scheduleAutoSave: () => { autoSaveCalls++; },
    showToast: msg => toasts.push(msg)
  };
  ctx.window.document = ctx.document;

  vm.createContext(ctx);
  vm.runInContext(`${metaIdsCode}\n${modalCode}`, ctx);
  return { ctx, state, elements, getAutoSaveCalls: () => autoSaveCalls, toasts };
}

const sampleAbstract = 'Purpose: Paragraph one text.\n\nMethods: Paragraph two text.\nFindings: Paragraph three text.';
const baseBlocks = [
  { id: 'm-judul', jenis: 'meta', meta_key: 'judul', text: 'Sample Article Title' },
  { id: 'm-penulis', jenis: 'meta', meta_key: 'penulis', text: 'Jane Smith (1)*' },
  { id: 'm-afiliasi', jenis: 'meta', meta_key: 'afiliasi', text: 'Test University' },
  { id: 'm-riwayat-diterima', jenis: 'meta', meta_key: 'riwayat_diterima', text: '' },
  { id: 'm-riwayat-disetujui', jenis: 'meta', meta_key: 'riwayat_disetujui', text: '' },
  { id: 'm-riwayat-terbit', jenis: 'meta', meta_key: 'riwayat_terbit', text: '' },
  { id: 'm-email', jenis: 'meta', meta_key: 'email', text: 'author@example.com' },
  { id: 'm-kata-kunci', jenis: 'meta', meta_key: 'kata_kunci', text: 'Alpha\nBeta\nGamma' },
  { id: 'm-abstrak', jenis: 'meta', meta_key: 'abstrak', text: sampleAbstract.replace(/\n/g, '\r\n') },
  { id: 'm-sitasi', jenis: 'meta', meta_key: 'sitasi', text: 'Volume: 5\nNomor: 4\nTahun: 2026\nHalaman: 1' }
];

// 1. Opening modal and saving untouched form emits ZERO edits (keywords not smashed, CRLF abstract untouched)
{
  const h = createHarness(baseBlocks);
  h.ctx.openMetadataModal();
  assert.equal(h.elements.get('meta-kata-kunci').value, 'Alpha; Beta; Gamma');
  assert.equal(h.elements.get('meta-abstrak').value, sampleAbstract);
  h.ctx.saveMetadataModalToDraft({ preventDefault() {} });
  assert.deepEqual(Object.keys(h.state.draft.edits), []);
  assert.equal(h.getAutoSaveCalls(), 0);
}

// 2. Filling Received, Accepted, Published sends ONLY the 3 date fields — never m-abstrak or m-kata-kunci
{
  const h = createHarness(baseBlocks);
  h.ctx.openMetadataModal();
  h.elements.get('meta-riwayat-diterima').value = '10 January 2026';
  h.elements.get('meta-riwayat-disetujui').value = '22 February 2026';
  h.elements.get('meta-riwayat-terbit').value = '01 March 2026';
  h.ctx.saveMetadataModalToDraft({ preventDefault() {} });
  assert.deepEqual(Object.keys(h.state.draft.edits).sort(), [
    'm-riwayat-disetujui',
    'm-riwayat-diterima',
    'm-riwayat-terbit'
  ]);
  assert.equal(h.state.draft.edits['m-riwayat-diterima'].text, '10 January 2026');
  assert.equal(h.state.draft.edits['m-riwayat-disetujui'].text, '22 February 2026');
  assert.equal(h.state.draft.edits['m-riwayat-terbit'].text, '01 March 2026');
  assert.equal(h.getAutoSaveCalls(), 1);
}

// 3. Clearing existing dates sends ONLY cleared date fields and leaves m-abstrak untouched
{
  const filledBlocks = JSON.parse(JSON.stringify(baseBlocks));
  filledBlocks.find(b => b.id === 'm-riwayat-diterima').text = '10 January 2026';
  filledBlocks.find(b => b.id === 'm-riwayat-disetujui').text = '22 February 2026';
  filledBlocks.find(b => b.id === 'm-riwayat-terbit').text = '01 March 2026';
  const h = createHarness(filledBlocks);
  h.ctx.openMetadataModal();
  h.elements.get('meta-riwayat-diterima').value = '';
  h.elements.get('meta-riwayat-terbit').value = '';
  h.ctx.saveMetadataModalToDraft({ preventDefault() {} });
  assert.deepEqual(Object.keys(h.state.draft.edits).sort(), [
    'm-riwayat-diterima',
    'm-riwayat-terbit'
  ]);
  assert.equal(h.state.draft.edits['m-abstrak'], undefined);
}

// 4. Editing meta-abstrak in modal preserves both \n\n and single \n line breaks
{
  const h = createHarness(baseBlocks);
  h.ctx.openMetadataModal();
  const updatedAbs = 'Line one.\nLine two.\n\nParagraph two.';
  h.elements.get('meta-abstrak').value = updatedAbs;
  h.ctx.saveMetadataModalToDraft({ preventDefault() {} });
  assert.deepEqual(Object.keys(h.state.draft.edits), ['m-abstrak']);
  assert.equal(h.state.draft.edits['m-abstrak'].text, updatedAbs);
  assert.equal(h.getAutoSaveCalls(), 1);
}

// 5. Editing meta-kata-kunci normalizes keywords to Sentence case preserving acronyms
{
  const h = createHarness(baseBlocks);
  h.ctx.openMetadataModal();
  h.elements.get('meta-kata-kunci').value = 'primary education; role of AI and IoT in schools; pembelajaran di sekolah dasar';
  h.ctx.saveMetadataModalToDraft({ preventDefault() {} });
  assert.deepEqual(Object.keys(h.state.draft.edits), ['m-kata-kunci']);
  assert.equal(
    h.state.draft.edits['m-kata-kunci'].text,
    'Primary education\nRole of AI and IoT in schools\nPembelajaran di sekolah dasar'
  );
  assert.equal(h.getAutoSaveCalls(), 1);
}

console.log('Metadata modal: 5 JavaScript regression scenarios passed');
