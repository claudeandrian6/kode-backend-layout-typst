'use strict';
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const appSource = fs.readFileSync('/var/www/layout-editor/app.js', 'utf8');

function createHarness() {
  const listeners = new Map();
  const elementsById = new Map();
  const sheets = [];
  const fetchCalls = [];
  const timers = new Map();
  let nextTimerId = 1;
  const storage = new Map();

  function makeEl(tag, id = null, cls = []) {
    const elListeners = new Map();
    const children = [];
    const clsSet = new Set(cls);
    const classList = {
      add: (...c) => c.forEach(x => clsSet.add(x)),
      remove: (...c) => c.forEach(x => clsSet.delete(x)),
      toggle: (c, force) => {
        if (force === undefined) {
          if (clsSet.has(c)) { clsSet.delete(c); return false; }
          clsSet.add(c); return true;
        }
        if (force) clsSet.add(c); else clsSet.delete(c);
        return Boolean(force);
      },
      contains: c => clsSet.has(c),
      toArray: () => Array.from(clsSet)
    };
    let cssText = '';
    let innerHtmlVal = '';
    const styleObj = {
      transform: '', opacity: '', zIndex: '', left: '', top: '', width: '', height: '',
      set cssText(val) {
        cssText = String(val || '');
        for (const prop of ['left', 'top', 'width', 'height', 'transform']) {
          const m = cssText.match(new RegExp(`${prop}\\s*:\\s*([^;]+)`));
          if (m) styleObj[prop] = m[1].trim();
        }
      },
      get cssText() { return cssText; }
    };
    const el = {
      tagName: String(tag || 'DIV').toUpperCase(),
      id: id || '',
      dataset: {},
      classList,
      get className() { return Array.from(clsSet).join(' '); },
      set className(val) {
        clsSet.clear();
        String(val || '').trim().split(/\s+/).filter(Boolean).forEach(c => clsSet.add(c));
      },
      style: styleObj,
      hidden: false,
      value: '',
      options: [],
      textContent: '',
      get innerHTML() { return innerHtmlVal; },
      set innerHTML(val) {
        innerHtmlVal = String(val || '');
        if (innerHtmlVal === '') children.length = 0;
      },
      children,
      parentElement: null,
      _attrs: {},
      setAttribute(k, v) { this._attrs[k] = String(v); },
      getAttribute(k) { return this._attrs[k] ?? null; },
      removeAttribute(k) { delete this._attrs[k]; },
      appendChild(child) {
        child.parentElement = this;
        children.push(child);
        if (child.id) elementsById.set(child.id, child);
        return child;
      },
      remove() {
        if (this.parentElement) {
          const idx = this.parentElement.children.indexOf(this);
          if (idx >= 0) this.parentElement.children.splice(idx, 1);
          this.parentElement = null;
        }
      },
      addEventListener(evt, fn) {
        if (!elListeners.has(evt)) elListeners.set(evt, []);
        elListeners.get(evt).push(fn);
      },
      dispatch(evt, eventObj = {}) {
        const list = elListeners.get(evt) || [];
        const e = Object.assign({
          preventDefault() {},
          stopPropagation() {},
          target: el,
          button: 0
        }, eventObj);
        if (typeof this['on' + evt] === 'function') this['on' + evt](e);
        list.forEach(fn => fn(e));
      },
      querySelector(sel) {
        return el.querySelectorAll(sel)[0] || null;
      },
      querySelectorAll(sel) {
        const out = [];
        const visit = node => {
          for (const ch of node.children) {
            if (matchesSel(ch, sel)) out.push(ch);
            visit(ch);
          }
        };
        visit(el);
        return out;
      },
      closest(sel) {
        let cur = el;
        while (cur) {
          if (matchesSel(cur, sel)) return cur;
          cur = cur.parentElement;
        }
        return null;
      },
      getBoundingClientRect() {
        return { left: 0, top: 0, width: 595.276, height: 841.89 };
      }
    };
    if (id) elementsById.set(id, el);
    return el;
  }

  function matchesSel(el, sel) {
    if (!sel) return false;
    const mPage = sel.match(/^\.pdf-page-sheet\[data-page="(\d+)"\]$/);
    if (mPage) return el.classList.contains('pdf-page-sheet') && el.dataset.page === mPage[1];
    if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
    if (sel.startsWith('#')) return el.id === sel.slice(1);
    return el.tagName.toLowerCase() === sel.toLowerCase();
  }

  const rootDoc = makeEl('body', 'root-body');
  const kanvas = makeEl('div', 'kanvas-pdf');
  const sheet1 = makeEl('div', null, ['pdf-page-sheet']);
  sheet1.dataset.page = '1';
  sheet1.setAttribute('data-page', '1');
  const overlay1 = makeEl('div', null, ['wasm-overlay-layer']);
  sheet1.appendChild(overlay1);
  kanvas.appendChild(sheet1);
  sheets.push(sheet1);
  rootDoc.appendChild(kanvas);

  const ids = [
    'aplikasi', 'auto-render-indicator', 'btn-buka-crop', 'btn-cut-mode',
    'btn-freeze-layout', 'btn-hapus-blok', 'btn-preview-mode', 'btn-redo', 'btn-reset-draft',
    'btn-simpan-server', 'btn-submit-bangun', 'btn-toggle-frames',
    'btn-toggle-grid', 'btn-undo', 'cari-objek', 'crop-coords-info',
    'crop-img', 'crop-rect', 'daftar-artikel', 'daftar-objek',
    'draft-status-pill', 'filter-jenis-objek', 'grup-prop-objek',
    'grup-prop-paragraf', 'grup-prop-teks', 'input-jurnal-baru',
    'judul-artikel', 'judul-modal-crop', 'layar-masuk', 'lbl-hal-aktif',
    'log-bangun', 'modal-baru', 'modal-crop', 'modal-metadata',
    'panel-properti', 'panel-tab-artikel', 'panel-tab-objek', 'pesan-masuk',
    'pindah-target', 'prop-break-before', 'prop-hal', 'prop-id', 'prop-info',
    'prop-jenis', 'prop-kaki-naik', 'prop-kaki-val', 'prop-kepala-turun',
    'prop-kepala-val', 'prop-keputusan', 'prop-move-pos', 'prop-no-indent', 'prop-nomor',
    'prop-penuh', 'prop-skala', 'prop-skala-val', 'prop-spasi-atas',
    'prop-spasi-bawah', 'prop-target-id', 'prop-teks', 'prop-teks-grup',
    'prop-tracking', 'prop-tracking-val', 'qa-masalah-box', 'qa-status',
    'server-loading-overlay', 'status-draft', 'tab-btn-artikel',
    'tab-btn-objek', 'toast-container', 'viewport-utama', 'wrap-prop-no-indent', 'zoom', 'zoom-val'
  ];
  ids.forEach(id => {
    if (!elementsById.has(id)) rootDoc.appendChild(makeEl('div', id));
  });

  const documentMock = {
    readyState: 'complete',
    body: rootDoc,
    activeElement: null,
    createElement: tag => makeEl(tag),
    getElementById: id => elementsById.get(id) || null,
    querySelector: sel => rootDoc.querySelector(sel),
    querySelectorAll: sel => rootDoc.querySelectorAll(sel),
    addEventListener(evt, fn) {
      if (!listeners.has(evt)) listeners.set(evt, []);
      listeners.get(evt).push(fn);
    }
  };

  const windowMock = {
    document: documentMock,
    location: { href: 'http://localhost/index.php' },
    pdfjsLib: null,
    confirm: () => true,
    addEventListener(evt, fn) {
      if (!listeners.has(evt)) listeners.set(evt, []);
      listeners.get(evt).push(fn);
    },
    dispatch(evt, eventObj = {}) {
      const e = Object.assign({ preventDefault() {}, stopPropagation() {} }, eventObj);
      (listeners.get(evt) || []).forEach(fn => fn(e));
    }
  };

  const ctx = {
    window: windowMock,
    document: documentMock,
    console,
    Math, Number, String, Boolean, Array, Object, Set, Map, JSON, Promise, Date,
    parseInt, parseFloat, isNaN, isFinite,
    CSS: { escape: s => String(s) },
    localStorage: {
      getItem: k => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: k => storage.delete(k)
    },
    fetch: async (url, opts) => {
      fetchCalls.push({ url: String(url), opts });
      return { ok: true, status: 200, json: async () => ({ ok: true, versi: 'v2' }) };
    },
    setTimeout(fn, delay) {
      const id = nextTimerId++;
      timers.set(id, { fn, delay });
      return id;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
    setInterval: () => 0,
    clearInterval: () => {},
    URL,
    FormData: class {
      constructor() { this.entries = []; }
      append(k, v) { this.entries.push([k, v]); }
    }
  };
  ctx.globalThis = ctx;
  windowMock.EditorState = undefined;

  vm.createContext(ctx);
  vm.runInContext(appSource, ctx);

  function flushTimers() {
    let guard = 0;
    while (timers.size > 0 && guard++ < 20) {
      const entries = Array.from(timers.entries());
      timers.clear();
      for (const [, t] of entries) t.fn();
    }
  }

  async function flushAsync() {
    flushTimers();
    for (let i = 0; i < 10; i++) await Promise.resolve();
    flushTimers();
    for (let i = 0; i < 10; i++) await Promise.resolve();
  }

  return { ctx, windowMock, documentMock, elementsById, fetchCalls, flushTimers, flushAsync };
}

function loadSampleWorkspace(h) {
  const { ctx } = h;
  const S = ctx.window.EditorState;
  S.articleId = 'art-freeze-test';
  ctx.applyWorkspaceState({
    versi: 'v1',
    halaman: 1,
    halaman_awal: 1,
    blocks: [
      { id: 'm-judul', jenis: 'meta', judul: 'Judul', text: 'Sample Title', style: {} },
      { id: 'p-001', jenis: 'paragraph', judul: 'Paragraf 1', text: 'First sentence. Second sentence. Third sentence.', style: { freeze_x: 0, freeze_y: 0 } },
      { id: 'p-002', jenis: 'paragraph', judul: 'Paragraf 2', text: 'Untouched second paragraph text.', style: { freeze_x: 0, freeze_y: 0 } },
      { id: 'fig-001', jenis: 'figure', nomor: 1, judul: 'Figure 1', text: 'Caption 1', style: { freeze_x: 0, freeze_y: 0 } }
    ],
    layout_map: {
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'm-judul', type: 'meta', label: 'Judul', page: 1, column: 0, span: 'page', x: 76.54, y: 80.0, width: 442.2, height: 30.0 },
        { id: 'p-001', type: 'paragraph', label: 'Paragraf 1', page: 1, column: 1, span: 'column', x: 76.54, y: 200.0, width: 213.6, height: 55.0 },
        { id: 'p-002', type: 'paragraph', label: 'Paragraf 2', page: 1, column: 1, span: 'column', x: 76.54, y: 266.0, width: 213.6, height: 44.0 },
        { id: 'fig-001', type: 'figure', label: 'Figure 1', nomor: 1, page: 1, column: 2, span: 'column', x: 305.14, y: 200.0, width: 213.6, height: 110.0 }
      ]
    }
  }, false);
  return S;
}

function getBoxCoords(h) {
  const out = {};
  h.documentMock.querySelectorAll('.wasm-box').forEach(el => {
    out[el.dataset.id] = {
      left: el.style.left,
      top: el.style.top,
      width: el.style.width,
      height: el.style.height,
      transform: el.style.transform || ''
    };
  });
  return out;
}

function findBox(h, bid) {
  return h.documentMock.querySelectorAll('.wasm-box').find(el => el.dataset.id === bid);
}

function findBoxes(h, bid) {
  return h.documentMock.querySelectorAll('.wasm-box').filter(el => el.dataset.id === bid);
}

(async () => {
  // 1. Freeze ON: zero fetch, zero draft edits, all non-meta locked, zero layout shift
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    const beforeCoords = getBoxCoords(h);
    assert(Object.keys(beforeCoords).length >= 4, 'Sample workspace must render overlay boxes');

    h.elementsById.get('btn-freeze-layout').dispatch('click');
    await h.flushAsync();

    assert.strictEqual(S.freezeLayout, true, 'Freeze mode must activate');
    assert.strictEqual(h.fetchCalls.length, 0, 'Clicking Freeze ON must NOT call fetch/save_workspace');
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Clicking Freeze ON must NOT add fake draft edits');
    assert.strictEqual(h.ctx.isBlockFrozenLocked('m-judul'), false, 'Meta block must stay unlocked');
    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-001'), true, 'p-001 must be locked');
    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-002'), true, 'p-002 must be locked');
    assert.strictEqual(h.ctx.isBlockFrozenLocked('fig-001'), true, 'fig-001 must be locked');

    const afterCoords = getBoxCoords(h);
    assert.deepStrictEqual(afterCoords, beforeCoords, 'Overlay boxes must not shift when Freeze turns ON');
  }

  // 2. Single-click unlock / re-lock in Freeze mode (0 draft edits, 0 fetch)
  {
    const h = createHarness();
    loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    const box1 = findBox(h, 'p-001');
    box1.dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });
    await h.flushAsync();

    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-001'), false, '1x click must unlock p-001');
    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-002'), true, 'p-002 must stay locked');
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Unlocking without dragging must keep draft clean');
    assert.strictEqual(h.fetchCalls.length, 0, 'Unlocking must not call server');

    const box1Again = findBox(h, 'p-001');
    box1Again.dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });
    await h.flushAsync();

    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-001'), true, 'Second 1x click must re-lock p-001');
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Re-locking untouched block must keep draft clean');
    assert.strictEqual(h.fetchCalls.length, 0, 'Re-locking must not call server');
  }

  // 3. Dragging locked block is blocked; dragging unlocked block respects Grid 11pt snap & records ONLY that block with auto-render
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    // Attempt dragging locked block p-002
    const lockedBox = findBox(h, 'p-002');
    lockedBox.dispatch('pointerdown', { clientX: 100, clientY: 270 });
    h.windowMock.dispatch('pointermove', { clientX: 120, clientY: 295 });
    h.windowMock.dispatch('pointerup', { clientX: 120, clientY: 295 });
    await h.flushAsync();
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Dragging locked block must be blocked');
    assert.strictEqual(h.fetchCalls.length, 0);

    // Unlock p-001, enable Grid 11pt, and drag
    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });
    S.showGrid = true;

    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointermove', { clientX: 112, clientY: 229 }); // dy=19pt -> snaps to 22pt (2 * 11pt)
    h.windowMock.dispatch('pointerup', { clientX: 112, clientY: 229 });

    assert.deepStrictEqual(Object.keys(S.draft.edits), ['p-001'], 'Only moved block should be in draft.edits');
    assert.strictEqual(S.draft.edits['p-001'].style.freeze_x, 12);
    assert.strictEqual(S.draft.edits['p-001'].style.freeze_y, 22, 'Grid 11pt snap must snap freeze_y to multiple of 11pt');
    assert.strictEqual(S.draft.edits['p-001'].style.freeze_slot_h, 55, 'Moved block in Freeze must keep freeze_slot_h');
    assert.strictEqual(S.draft.edits['p-001'].style.unlocked_in_freeze, true);
    assert.strictEqual(S.draft.edits['p-001'].style.frozen, false);
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Dragging unlocked block in Freeze must trigger auto-render save_workspace');
  }

  // 4. Cut Mode in Freeze splits locally without fetch, and both split pieces start locked
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });
    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-001'), false);

    h.ctx.executeVisualSplit('p-001', 0.5, false, {
      boxEl: findBox(h, 'p-001'),
      cutTarget: { snappedYPt: 222.0, totalLines: 5 }
    });
    await h.flushAsync();

    assert.strictEqual(h.fetchCalls.length, 0, 'Frozen local split must not call save_workspace');
    assert.strictEqual(S.draft.splits.length, 1);
    const newId = S.draft.splits[0].new_id;
    assert(newId, 'Split must create a local newId');
    assert.strictEqual(h.ctx.isBlockFrozenLocked('p-001'), true, 'Left split piece must start locked');
    assert.strictEqual(h.ctx.isBlockFrozenLocked(newId), true, 'Right split piece must start locked');

    // Turn Freeze OFF cleanly without fetch
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    await h.flushAsync();
    assert.strictEqual(S.freezeLayout, false);
    assert.strictEqual(h.fetchCalls.length, 0, 'Turning Freeze OFF must not trigger fetch');
  }

  // 5. Preview Mode toggle ON hides chrome, Escape exits cleanly, zero fetch
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    const appEl = h.elementsById.get('aplikasi');
    const btnPrev = h.elementsById.get('btn-preview-mode');

    btnPrev.dispatch('click');
    await h.flushAsync();
    assert.strictEqual(S.previewMode, true, 'Preview Mode must activate');
    assert.strictEqual(appEl.classList.contains('preview-mode'), true, '#aplikasi must have .preview-mode');
    assert.strictEqual(btnPrev.classList.contains('btn-aktif'), true, '#btn-preview-mode must have .btn-aktif');
    assert.strictEqual(h.fetchCalls.length, 0, 'Preview Mode toggle must not call server');

    h.windowMock.dispatch('keydown', { key: 'Escape' });
    await h.flushAsync();
    assert.strictEqual(S.previewMode, false, 'Escape must exit Preview Mode');
    assert.strictEqual(appEl.classList.contains('preview-mode'), false);
    assert.strictEqual(btnPrev.classList.contains('btn-aktif'), false);
    assert.strictEqual(h.fetchCalls.length, 0, 'Exiting Preview Mode must not call server');
  }

  // 6. Resize unlocked text/paragraph (s, e, nw handles) in Freeze updates leading/freeze_w/freeze_x/freeze_y + freeze_slot_h & auto-renders
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });

    // Resize s handle (dy = +22pt)
    let box1 = findBox(h, 'p-001');
    h.ctx.onBoxHandleDown({ button: 0, clientX: 150, clientY: 255 }, box1, 's');
    h.windowMock.dispatch('pointermove', { clientX: 150, clientY: 277 });
    h.windowMock.dispatch('pointerup', { clientX: 150, clientY: 277 });

    let st1 = S.draft.edits['p-001'].style;
    assert.strictEqual(st1.freeze_slot_h, 55, 's-handle resize must preserve freeze_slot_h=55');
    assert.strictEqual(st1.spacing_above, undefined, 'Freeze text resize must NOT set spacing_above');
    assert.strictEqual(st1.spacing_below, undefined, 'Freeze text resize must NOT set spacing_below');
    assert(st1.leading > 0, 's-handle pull down must increase leading');
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Text s-resize in Freeze must trigger auto-render');

    // Resize e handle (dx = -30pt)
    h.fetchCalls.length = 0;
    box1 = findBox(h, 'p-001');
    h.ctx.onBoxHandleDown({ button: 0, clientX: 290, clientY: 225 }, box1, 'e');
    h.windowMock.dispatch('pointermove', { clientX: 260, clientY: 225 });
    h.windowMock.dispatch('pointerup', { clientX: 260, clientY: 225 });

    st1 = S.draft.edits['p-001'].style;
    assert(Math.abs(st1.freeze_w - 183.6) < 0.2, `e-handle must update freeze_w (~183.6), got ${st1.freeze_w}`);
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Text e-resize in Freeze must trigger auto-render');

    // Resize nw corner (dx = +10pt, dy = +11pt)
    h.fetchCalls.length = 0;
    box1 = findBox(h, 'p-001');
    h.ctx.onBoxHandleDown({ button: 0, clientX: 76.54, clientY: 200 }, box1, 'nw');
    h.windowMock.dispatch('pointermove', { clientX: 86.54, clientY: 211 });
    h.windowMock.dispatch('pointerup', { clientX: 86.54, clientY: 211 });

    st1 = S.draft.edits['p-001'].style;
    assert(st1.freeze_x > 0 && st1.freeze_y > 0, 'nw-handle inward drag must shift freeze_x and freeze_y');
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Text nw-resize in Freeze must trigger auto-render');
  }

  // 7. Resize unlocked figure in Freeze includes freeze_slot_h & triggers auto-render
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    findBox(h, 'fig-001').dispatch('pointerdown', { clientX: 350, clientY: 240 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 240 });

    const figBox = findBox(h, 'fig-001');
    h.ctx.onBoxHandleDown({ button: 0, clientX: 518, clientY: 310 }, figBox, 'se');
    h.windowMock.dispatch('pointermove', { clientX: 480, clientY: 290 });
    h.windowMock.dispatch('pointerup', { clientX: 480, clientY: 290 });

    const stFig = S.draft.edits['fig-001'].style;
    assert.strictEqual(stFig.freeze_slot_h, 110, 'Figure resize in Freeze must preserve freeze_slot_h=110');
    assert.strictEqual(stFig.unlocked_in_freeze, true);
    assert.strictEqual(stFig.frozen, false);
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Figure resize in Freeze must trigger auto-render');
  }

  // 8. Smart Vertical Paragraph Drag in Freeze adjusts leading (keeps freeze_y=0, freeze_slot_h=55) & reverses cleanly
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });
    S.showGrid = true;

    // Pure vertical drag down +11pt (dx=2pt < 8, dy=11pt)
    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointermove', { clientX: 102, clientY: 221 });
    h.windowMock.dispatch('pointerup', { clientX: 102, clientY: 221 });

    let st1 = S.draft.edits['p-001'].style;
    assert.strictEqual(st1.freeze_x, 0, 'Vertical paragraph stretch must keep freeze_x=0');
    assert.strictEqual(st1.freeze_y, 0, 'Vertical paragraph stretch must NOT shift freeze_y');
    assert.strictEqual(st1.freeze_slot_h, 55, 'Vertical paragraph stretch in Freeze must preserve freeze_slot_h=55');
    assert.strictEqual(st1.leading, 2.75, 'Pulling 5-line (55pt) paragraph down 11pt must set leading=2.75');
    assert.strictEqual(st1.spacing_above, undefined, 'Smart stretch must NOT set spacing_above');

    // Second drag back up -11pt before auto-render fires should restore leading=0 cleanly
    const box1After = findBox(h, 'p-001');
    assert.strictEqual(parseFloat(box1After.style.height), 77, 'Stretched overlay height should expand by +11pt (66->77)');
    box1After.dispatch('pointerdown', { clientX: 100, clientY: 221 });
    h.windowMock.dispatch('pointermove', { clientX: 101, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 101, clientY: 210 });

    st1 = S.draft.edits['p-001'].style;
    assert.strictEqual(st1.leading, 0, 'Pulling stretched paragraph back up 11pt must restore leading=0');
    assert.strictEqual(st1.freeze_y, 0, 'Pulling back up must keep freeze_y=0');
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Smart vertical stretch in Freeze must trigger auto-render');
  }

  // 9. Smart Vertical Paragraph Drag in Flow mode adjusts leading (NOT spacing_above), while Figure drag still nudges spacing_above
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    S.showGrid = true;

    // Paragraph vertical drag down +11pt in Flow mode
    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointermove', { clientX: 100, clientY: 221 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 221 });

    const stPara = S.draft.edits['p-001'].style;
    assert.strictEqual(stPara.leading, 2.75, 'Flow mode vertical paragraph drag must adjust leading=2.75');
    assert.strictEqual(stPara.spacing_above, undefined, 'Flow mode vertical paragraph drag must NOT set spacing_above');
    assert.strictEqual(stPara.freeze_y, undefined, 'Flow mode drag must NOT set freeze_y');
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Flow mode paragraph stretch must trigger auto-render');

    // Non-paragraph (figure) vertical drag in Flow mode still uses spacing_above nudge
    h.fetchCalls.length = 0;
    findBox(h, 'fig-001').dispatch('pointerdown', { clientX: 350, clientY: 240 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 251 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 251 });

    const stFigFlow = S.draft.edits['fig-001'].style;
    assert.strictEqual(stFigFlow.spacing_above, 11, 'Figure vertical drag in Flow mode must still nudge spacing_above=11');
  }

  // 10. Smart Vertical Stretch defaults to 11pt grid-snap even when showGrid=false; Shift enables fine stretch
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    S.showGrid = false;

    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 210 });

    // +14pt with showGrid=false -> snaps to +11pt (leading=2.75), NOT off-grid +14pt
    findBox(h, 'p-001').dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointermove', { clientX: 100, clientY: 224 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 224 });

    let st1 = S.draft.edits['p-001'].style;
    assert.strictEqual(st1.leading, 2.75, 'Default Smart Stretch must snap +14pt to +11pt even when showGrid=false');
    assert.strictEqual(st1.freeze_slot_h, 55, 'Default Smart Stretch in Freeze must lock freeze_slot_h=55');

    // Holding Shift disables 11pt snap for fine adjustment (+14pt on top of existing +11pt -> +25pt total)
    const boxAfter = findBox(h, 'p-001');
    boxAfter.dispatch('pointerdown', { clientX: 100, clientY: 210 });
    h.windowMock.dispatch('pointermove', { clientX: 100, clientY: 224, shiftKey: true });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 224, shiftKey: true });

    st1 = S.draft.edits['p-001'].style;
    assert.strictEqual(st1.leading, 6.25, 'Shift+drag Smart Stretch must allow fine un-snapped leading (+3.5 + 2.75)');
  }

  // 11. getFreezeSlotHeight recovers unstretched slot height when server already had leading!=0
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-001', jenis: 'paragraph', judul: 'Paragraf 1', text: 'First. Second. Third.', style: { leading: 2.75, freeze_slot_h: 0 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'p-001', type: 'paragraph', label: 'Paragraf 1', page: 1, column: 1, span: 'column', x: 76.54, y: 200.0, width: 213.6, height: 66.0 }
        ]
      }
    }, false);
    assert.strictEqual(h.ctx.getFreezeSlotHeight('p-001', 66), 55, 'getFreezeSlotHeight must recover base 55pt from 66pt height with leading=2.75');
  }

  // 12. Freeze non-vertical resize handles (e.g. 'e') on unsplit multi-segment paragraph without slot-h are blocked safely
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-multi', jenis: 'paragraph', judul: 'Multi', text: 'Long multi column paragraph.', style: { freeze_x: 0, freeze_y: 0 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'p-multi', type: 'paragraph', label: 'Multi', page: 1, column: 1, span: 'column', x: 76.54, y: 500.0, width: 213.6, height: 88.0 },
          { id: 'p-multi', type: 'paragraph', label: 'Multi', page: 1, column: 2, span: 'column', x: 305.14, y: 102.4, width: 213.6, height: 110.0 }
        ]
      }
    }, false);
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    findBox(h, 'p-multi').dispatch('pointerdown', { clientX: 100, clientY: 520 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 520 });

    const multiBox = findBox(h, 'p-multi');
    h.ctx.onBoxHandleDown({ button: 0, clientX: 290, clientY: 550 }, multiBox, 'e');
    assert.strictEqual(S.pointer, null, 'Freeze horizontal resize handle on unsplit multi-seg paragraph must be blocked');
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Blocked multi-seg horizontal resize must not write draft edits');
  }

  // 13. Direct multi-segment Smart Stretch in Freeze records per-segment seg_leadings & seg_slot_hs cleanly
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-multi', jenis: 'paragraph', judul: 'Multi', text: 'Long multi column paragraph across columns.', style: { freeze_x: 0, freeze_y: 0 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'p-multi', type: 'paragraph', label: 'Multi', page: 1, column: 1, span: 'column', x: 76.54, y: 500.0, width: 213.6, height: 88.0 },
          { id: 'p-multi', type: 'paragraph', label: 'Multi', page: 1, column: 2, span: 'column', x: 305.14, y: 102.4, width: 213.6, height: 110.0 }
        ]
      }
    }, false);
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    let boxes = findBoxes(h, 'p-multi');
    assert.strictEqual(boxes.length, 2, 'Multi-seg workspace must render 2 segment boxes');
    // Unlock p-multi with single click
    boxes[0].dispatch('pointerdown', { clientX: 100, clientY: 520 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 520 });

    // Stretch seg 1 (col 2, height 110pt -> 10 lines / 9 gaps) down by +11pt
    boxes = findBoxes(h, 'p-multi');
    h.fetchCalls.length = 0;
    boxes[1].dispatch('pointerdown', { clientX: 350, clientY: 130 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 141 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 141 });

    const st1 = S.draft.edits['p-multi'].style;
    assert(st1 && st1.seg_leadings, 'Multi-seg Smart Stretch must record seg_leadings');
    assert.strictEqual(st1.seg_leadings['0'], 0, 'Unstretched seg 0 must retain 0 leading');
    assert(st1.seg_leadings['1'] > 1.2 && st1.seg_leadings['1'] < 1.25, `Seg 1 +11pt stretch must set ~1.222 leading, got ${st1.seg_leadings['1']}`);
    assert.deepStrictEqual(JSON.parse(JSON.stringify(st1.seg_slot_hs)), { '0': 88, '1': 110 }, 'Multi-seg Smart Stretch must lock per-segment seg_slot_hs');
    assert.strictEqual(st1.freeze_w, undefined, 'Multi-seg Smart Stretch must NOT set freeze_w');
    assert.strictEqual(st1.freeze_slot_h, undefined, 'Multi-seg Smart Stretch must NOT set single-seg freeze_slot_h');
    const savedSeg1Leading = st1.seg_leadings['1'];

    // Now also stretch seg 0 (col 1, height 88pt -> 8 lines / 7 gaps) down by +11pt
    boxes = findBoxes(h, 'p-multi');
    boxes[0].dispatch('pointerdown', { clientX: 100, clientY: 520 });
    h.windowMock.dispatch('pointermove', { clientX: 100, clientY: 531 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 531 });

    const st2 = S.draft.edits['p-multi'].style;
    assert(st2.seg_leadings['0'] > 1.55 && st2.seg_leadings['0'] < 1.6, `Seg 0 +11pt stretch must set ~1.571 leading, got ${st2.seg_leadings['0']}`);
    assert.strictEqual(st2.seg_leadings['1'], savedSeg1Leading, 'Stretching seg 0 must preserve seg 1 leading');
    assert.deepStrictEqual(JSON.parse(JSON.stringify(st2.seg_slot_hs)), { '0': 88, '1': 110 }, 'Stretching seg 0 must keep seg_slot_hs');
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Multi-seg Smart Stretch must trigger auto-render');
  }

  // 14. Vertical 's' handle on multi-segment paragraph in Freeze updates seg_leadings without freeze_w
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-multi', jenis: 'paragraph', judul: 'Multi', text: 'Long multi column paragraph.', style: { freeze_x: 0, freeze_y: 0 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'p-multi', type: 'paragraph', label: 'Multi', page: 1, column: 1, span: 'column', x: 76.54, y: 500.0, width: 213.6, height: 88.0 },
          { id: 'p-multi', type: 'paragraph', label: 'Multi', page: 1, column: 2, span: 'column', x: 305.14, y: 102.4, width: 213.6, height: 110.0 }
        ]
      }
    }, false);
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    findBoxes(h, 'p-multi')[0].dispatch('pointerdown', { clientX: 100, clientY: 520 });
    h.windowMock.dispatch('pointerup', { clientX: 100, clientY: 520 });

    const boxSeg1 = findBoxes(h, 'p-multi')[1];
    h.fetchCalls.length = 0;
    h.ctx.onBoxHandleDown({ button: 0, clientX: 400, clientY: 212 }, boxSeg1, 's');
    assert(S.pointer && S.pointer.mode === 'resize-text', 'Vertical s-handle must be allowed on multi-seg paragraph in Freeze');
    h.windowMock.dispatch('pointermove', { clientX: 400, clientY: 223 });
    h.windowMock.dispatch('pointerup', { clientX: 400, clientY: 223 });

    const st = S.draft.edits['p-multi'].style;
    assert(st.seg_leadings['1'] > 1.2, 's-handle on multi-seg seg 1 must increase seg_leadings["1"]');
    assert.deepStrictEqual(JSON.parse(JSON.stringify(st.seg_slot_hs)), { '0': 88, '1': 110 });
    assert.strictEqual(st.freeze_w, undefined, 'Vertical multi-seg s-handle must NOT set freeze_w');
    await h.flushAsync();
    assert(h.fetchCalls.some(c => c.url.includes('save_workspace')), 'Multi-seg s-handle stretch must trigger auto-render');
  }

  // 15. Smart Stretch near footer (11pt room) clamps +33pt to +11pt, blocks further down-drag, allows shrink up
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-near', jenis: 'paragraph', judul: 'NearFooter', text: 'Paragraph ending eleven points above footer.', style: { freeze_x: 0, freeze_y: 0 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'p-near', type: 'paragraph', label: 'NearFooter', page: 1, column: 2, span: 'column', x: 305.14, y: 652.4, width: 213.6, height: 99.0 }
        ]
      }
    }, false);
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    findBox(h, 'p-near').dispatch('pointerdown', { clientX: 350, clientY: 670 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 670 });

    // 9 lines (99pt, 8 gaps), 11pt free above 762.4 -> dragging +33pt must clamp to +11pt (leading = 11/8 = 1.375)
    findBox(h, 'p-near').dispatch('pointerdown', { clientX: 350, clientY: 670 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 703 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 703 });

    let st = S.draft.edits['p-near'].style;
    assert.strictEqual(st.leading, 1.375, 'Smart Stretch +33pt near footer must clamp to available +11pt (leading=1.375)');
    assert.strictEqual(st.freeze_slot_h, 99, 'Clamped stretch must lock freeze_slot_h=99');

    // Now bottom is flush at 762.4 -> pulling down +22pt more must clamp to 0pt change
    findBox(h, 'p-near').dispatch('pointerdown', { clientX: 350, clientY: 670 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 692 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 692 });

    st = S.draft.edits['p-near'].style;
    assert.strictEqual(st.leading, 1.375, 'Stretching down when already at 762.4 must not exceed footer');

    // Pulling upward -11pt must shrink back to leading=0
    findBox(h, 'p-near').dispatch('pointerdown', { clientX: 350, clientY: 670 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 659 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 659 });

    st = S.draft.edits['p-near'].style;
    assert.strictEqual(st.leading, 0, 'Shrinking upward -11pt from footer must restore leading=0');
  }

  // 16. Footer, below-object, and kaki_naik guards hold on aggressive (+50pt) drag, 's' handle, and object above
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-flush', jenis: 'paragraph', judul: 'FlushFooter', text: 'Paragraph flush at footer.', style: { freeze_x: 0, freeze_y: 0 } },
        { id: 'p-above', jenis: 'paragraph', judul: 'AboveObj', text: 'Two lines directly above figure.', style: { freeze_x: 0, freeze_y: 0 } },
        { id: 'fig-004', jenis: 'figure', nomor: 4, judul: 'Figure 4', text: 'Cap', style: { freeze_x: 0, freeze_y: 0, span: 'page' } },
        { id: 'p-kaki', jenis: 'paragraph', judul: 'AboveKaki', text: 'Paragraph at raised kaki_naik limit.', style: { freeze_x: 0, freeze_y: 0 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'p-above', type: 'paragraph', label: 'AboveObj', page: 1, column: 2, span: 'column', x: 305.14, y: 542.4, width: 213.6, height: 22.0 },
          { id: 'fig-004', type: 'figure', label: 'Figure 4', nomor: 4, page: 1, column: 0, span: 'page', x: 76.54, y: 570.0, width: 442.2, height: 80.0 },
          { id: 'p-flush', type: 'paragraph', label: 'FlushFooter', page: 1, column: 2, span: 'column', x: 305.14, y: 663.4, width: 213.6, height: 99.0 },
          { id: 'p-kaki', type: 'paragraph', label: 'AboveKaki', page: 1, column: 1, span: 'column', x: 76.54, y: 641.4, width: 213.6, height: 99.0 }
        ]
      }
    }, false);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    // A) Flush at footer: aggressive vertical drag +50pt must NOT fall through to freeze_y=50 and must clamp leading change to 0
    findBox(h, 'p-flush').dispatch('pointerdown', { clientX: 350, clientY: 680 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 680 });
    findBox(h, 'p-flush').dispatch('pointerdown', { clientX: 350, clientY: 680 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 730 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 730 });
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Aggressive +50pt drag when flush at footer must neither stretch nor push freeze_y past footer');

    // B) Single-seg 's' handle at footer (+22pt) must also clamp cleanly
    h.ctx.onBoxHandleDown({ button: 0, clientX: 350, clientY: 762 }, findBox(h, 'p-flush'), 's');
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 784 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 784 });
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 's-handle +22pt when flush at footer must be blocked without draft edit');

    // C) Paragraph directly above Figure 4 (542.4+22=564.4 vs fig top 570): +22pt must clamp to 0pt
    findBox(h, 'p-above').dispatch('pointerdown', { clientX: 350, clientY: 550 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 550 });
    findBox(h, 'p-above').dispatch('pointerdown', { clientX: 350, clientY: 550 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 572 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 572 });
    assert.strictEqual(h.ctx.draftChangeCount(), 0, 'Smart Stretch directly above figure must not overlap below object');

    // D) Positive kaki_naik[1]=2 raises limit to 740.4 -> p-kaki (641.4+99=740.4) must clamp +22pt to 0
    S.draft.kaki_naik[1] = 2;
    findBox(h, 'p-kaki').dispatch('pointerdown', { clientX: 120, clientY: 660 });
    h.windowMock.dispatch('pointerup', { clientX: 120, clientY: 660 });
    findBox(h, 'p-kaki').dispatch('pointerdown', { clientX: 120, clientY: 660 });
    h.windowMock.dispatch('pointermove', { clientX: 120, clientY: 682 });
    h.windowMock.dispatch('pointerup', { clientX: 120, clientY: 682 });
    assert.strictEqual(S.draft.edits['p-kaki'], undefined, 'Positive kaki_naik must constrain bottom stretch limit to 740.4');
  }

  // 17. Real browser cases: PDF.js tight bottom (+0.62pt padding on 1-line gap), Cut Mode clearing stale freeze_slot_h, non-11pt-aligned 's' handle, and negative kaki_naik
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'p-055', jenis: 'paragraph', judul: 'P055', text: 'First cut part words. Second part after cut fills gap below.', style: { freeze_x: 0, freeze_y: 0, freeze_slot_h: 275, leading: 0.5 } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          // Server padded height=275.0 (to 762.4) while PDF.js real text ends 1 line early at bottom=752.02
          { id: 'p-055', type: 'paragraph', label: 'P055', page: 1, column: 2, span: 'column', x: 305.14, y: 487.4, width: 213.6, height: 275.0 }
        ]
      }
    }, false);
    // 17a: Simulate PDF.js extracted lines ending at bottom=752.02 (1 line short of 762.4 -> availDown=10.38pt)
    const linesPdf = [];
    for (let i = 0; i < 24; i++) {
      const top = 487.4 + i * 11.0;
      const bottom = top + 11.62; // includes PDF.js +0.62pt padding
      linesPdf.push({ top, bottom, base: top + 8.8 });
    }
    S.pageTextLines[1] = { 1: [], 2: linesPdf };
    h.ctx.rebuildAllOverlays();
    h.elementsById.get('btn-freeze-layout').dispatch('click');
    findBox(h, 'p-055').dispatch('pointerdown', { clientX: 350, clientY: 510 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 510 });

    // Even with stale server height=275 & +0.62pt PDF.js padding (availDown=10.38pt), +11pt downward stretch MUST succeed!
    // Clear stale server leading/freeze_slot_h mismatch to test tight PDF.js path cleanly as p-055a / fresh block
    S.blocks[0].style = { freeze_x: 0, freeze_y: 0 };
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-055').dispatch('pointerdown', { clientX: 350, clientY: 510 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 521 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 521 });
    assert(S.draft.edits['p-055'] && S.draft.edits['p-055'].style.leading > 0, 'PDF.js 1-line gap with +0.62pt padding (availDown=10.38pt) must allow +11pt downward stretch');

    // 17b: Cut Mode on previously frozen/stretched block (freeze_slot_h=275, leading=0.5) must clear stale slot/leading & allow downward stretch + non-aligned 's' handle
    S.draft.edits = {};
    S.blocks[0].style = { freeze_x: 0, freeze_y: 0, freeze_slot_h: 275, leading: 0.5 };
    S.blocks[0].text = 'One two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen.';
    S.layoutSegments = [{ id: 'p-055', type: 'paragraph', label: 'P055', page: 1, column: 2, span: 'column', x: 305.14, y: 487.9, width: 213.6, height: 275.0 }];
    S.pageTextLines = {};
    h.ctx.rebuildAllOverlays();
    h.ctx.executeVisualSplit('p-055', 0.5, false, {
      boxEl: findBox(h, 'p-055'),
      cutTarget: { snappedYPt: 652.9, totalLines: 25 }
    });
    const newId = S.draft.splits[0].new_id;
    assert.strictEqual(h.ctx.getEffectiveBlock('p-055').style.freeze_slot_h, 0, 'Local split must clear stale freeze_slot_h on upper half');
    assert.strictEqual(h.ctx.getEffectiveBlock(newId).style.freeze_slot_h, 0, 'Local split must clear stale freeze_slot_h on lower half');

    // Unlock p-055 and stretch downward +22pt (room down to 762.4 is 762.4 - (487.9 + 165) = 109.5pt)
    findBox(h, 'p-055').dispatch('pointerdown', { clientX: 350, clientY: 510 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 510 });
    findBox(h, 'p-055').dispatch('pointerdown', { clientX: 350, clientY: 510 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 532 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 532 });
    assert(S.draft.edits['p-055'] && S.draft.edits['p-055'].style.leading > 1.0, 'Cut upper half must stretch downward smoothly');

    // Non-11pt-aligned origTop (487.9): 's' handle pull +11pt must NOT truncate to 0pt
    const leadBeforeHandle = S.draft.edits['p-055'].style.leading;
    h.ctx.onBoxHandleDown({ button: 0, clientX: 350, clientY: 675 }, findBox(h, 'p-055'), 's');
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 686 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 686 });
    assert(S.draft.edits['p-055'].style.leading > leadBeforeHandle, 'Non-11pt-aligned s-handle downward stretch must increase leading');

    // 17c: Negative kaki_naik[1] = -1 drops limit to 773.4 -> block at bottom=762.4 can stretch +11pt down
    S.draft.edits = {};
    S.blocks = [{ id: 'p-neg', jenis: 'paragraph', judul: 'PNeg', text: 'Nine lines flush at 762.4.', style: { freeze_x: 0, freeze_y: 0 } }];
    S.layoutSegments = [{ id: 'p-neg', type: 'paragraph', label: 'PNeg', page: 1, column: 2, span: 'column', x: 305.14, y: 663.4, width: 213.6, height: 99.0 }];
    S.draft.kaki_naik[1] = -1;
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-neg').dispatch('pointerdown', { clientX: 350, clientY: 680 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 680 });
    findBox(h, 'p-neg').dispatch('pointerdown', { clientX: 350, clientY: 680 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 691 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 691 });
    assert(S.draft.edits['p-neg'] && S.draft.edits['p-neg'].style.leading === 1.375, 'Negative kaki_naik=-1 must allow +11pt stretch below 762.4');
  }

  // 18. Stubborn p-055 (~276pt bottom of col) scenarios:
  //     (a) frozen multi-seg with 1-line PDF gap trims to 264pt and allows seg 0 +11pt stretch
  //     (b) Cut Mode near bottom of page 1 must not emit a bogus ghost sliver or lock single-seg stretch
  //     (c) Truly flush 25-line block (availDown=0) blocks downward stretch cleanly, allows 'n' handle inward resize without tracking drift, and unlocks with kaki_naik=-1
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    const fullText = Array.from({ length: 45 }, (_, i) => `Word${i + 1}`).join(' ') + '.';
    const lines24 = [];
    for (let i = 0; i < 24; i++) {
      const top = 487.4 + i * 11.0;
      lines24.push({ top, bottom: top + 11.62, base: top + 8.8 });
    }
    const linesTail2 = [
      { top: 102.4, bottom: 114.02, base: 111.2 },
      { top: 113.4, bottom: 125.02, base: 122.2 }
    ];

    // 18a: Frozen multi-seg with stale server seg_slot_hs['0']=275 & PDF.js 24 lines (bottom=752.02 -> 1-line gap)
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 2,
      halaman_awal: 828,
      blocks: [
        {
          id: 'p-055',
          jenis: 'paragraph',
          judul: 'P055',
          text: fullText,
          style: { freeze_x: 0, freeze_y: 0, seg_slot_hs: { '0': 275, '1': 22 } }
        }
      ],
      layout_map: {
        halaman: 2,
        halaman_awal: 828,
        blocks: [
          { id: 'p-055', type: 'paragraph', label: 'P055', page: 1, column: 2, span: 'column', x: 305.14, y: 487.4, width: 213.6, height: 275.0, segment: 0, frozen: true, freeze_x: 0, freeze_y: 0 },
          { id: 'p-055', type: 'paragraph', label: 'P055', page: 2, column: 1, span: 'column', x: 76.54, y: 102.4, width: 213.6, height: 22.0, segment: 1, frozen: true, freeze_x: 0, freeze_y: 0 }
        ]
      }
    }, false);
    S.pageTextLines = { 1: { 1: [], 2: lines24 }, 2: { 1: linesTail2, 2: [] } };
    h.ctx.rebuildAllOverlays();
    const reconA = h.ctx.getReconstructedSegments().filter(s => s.id === 'p-055');
    assert(reconA[0].height < 266, `Frozen seg 0 with 24 PDF lines must trim below 266pt, got ${reconA[0].height}`);

    h.elementsById.get('btn-freeze-layout').dispatch('click');
    const seg0BoxA = findBoxes(h, 'p-055').find(el => Number(el.dataset.page) === 1);
    seg0BoxA.dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 520 });
    seg0BoxA.dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 531 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 531 });
    assert(
      S.draft.edits['p-055']?.style?.seg_leadings?.['0'] > 0,
      `Multi-seg p-055 seg 0 +11pt stretch must succeed over stale height=275, got ${JSON.stringify(S.draft.edits['p-055'])}`
    );

    // 18b: Cut p-055 at bottom of page 1 (cut_y = 751.62) when server had padded height=275 & leading=-0.5
    S.draft.edits = {};
    S.draft.splits = [];
    S._localSplitTexts = {};
    S._localSplitStyles = {};
    S._localSplitNewIds = {};
    S.blocks = [
      { id: 'p-055', jenis: 'paragraph', judul: 'P055', text: fullText, style: { freeze_x: 0, freeze_y: 0, leading: -0.5, freeze_slot_h: 275 } }
    ];
    S.layoutSegments = [
      { id: 'p-055', type: 'paragraph', label: 'P055', page: 1, column: 2, span: 'column', x: 305.14, y: 487.4, width: 213.6, height: 275.0, segment: 0, frozen: true, freeze_x: 0, freeze_y: 0 },
      { id: 'p-055', type: 'paragraph', label: 'P055', page: 2, column: 1, span: 'column', x: 76.54, y: 102.4, width: 213.6, height: 22.0, segment: 1, frozen: true, freeze_x: 0, freeze_y: 0 }
    ];
    S.pageTextLines = { 1: { 1: [], 2: lines24 }, 2: { 1: linesTail2, 2: [] } };
    h.ctx.rebuildAllOverlays();
    const boxP1 = findBoxes(h, 'p-055').find(el => Number(el.dataset.page) === 1);
    h.ctx.executeVisualSplit('p-055', 0.9, false, {
      boxEl: boxP1,
      cutTarget: { snappedYPt: 751.62, totalLines: 26 }
    });
    const newSplitId = S.draft.splits[0].new_id;
    const p1RightGhost = S.layoutSegments.filter(s => s.id === newSplitId && Number(s.page) === 1);
    assert.strictEqual(p1RightGhost.length, 0, 'Cut at page 1 bottom must not create a bogus ghost sliver of lower half on page 1');

    // Unlock p-055 and stretch +11pt down
    const p55CutBox = findBoxes(h, 'p-055').find(el => Number(el.dataset.page) === 1);
    p55CutBox.dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 520 });
    p55CutBox.dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 531 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 531 });
    assert(S.draft.edits['p-055']?.style?.leading > 0, 'Cut upper half of p-055 must stretch +11pt cleanly into 1-line gap');

    // 18c: Truly bottom-flush 25-line block (275pt at 762.4pt): downward drag stays clamped, 'n' handle moves top inward safely without tracking drift, kaki_naik=-1 unlocks +11pt down
    const lines25 = [];
    for (let i = 0; i < 25; i++) {
      const top = 487.4 + i * 11.0;
      lines25.push({ top, bottom: top + 11.62, base: top + 8.8 });
    }
    S.draft.edits = {};
    S.draft.splits = [];
    S._localSplitTexts = {};
    S._localSplitStyles = {};
    S._localSplitNewIds = {};
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 828,
      blocks: [{ id: 'p-055-flush', jenis: 'paragraph', judul: 'P055Flush', text: fullText, style: { freeze_x: 0, freeze_y: 0 } }],
      layout_map: {
        halaman: 1,
        halaman_awal: 828,
        blocks: [{ id: 'p-055-flush', type: 'paragraph', label: 'P055Flush', page: 1, column: 2, span: 'column', x: 305.14, y: 487.4, width: 213.6, height: 275.0 }]
      }
    }, false);
    S.pageTextLines = { 1: { 1: [], 2: lines25 } };
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-055-flush').dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 520 });
    findBox(h, 'p-055-flush').dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 531 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 531 });
    assert.strictEqual(S.draft.edits['p-055-flush'], undefined, 'Truly flush 25-line p-055 must block downward stretch above footer');

    h.ctx.onBoxHandleDown({ button: 0, clientX: 350, clientY: 487.4 }, findBox(h, 'p-055-flush'), 'n');
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 498.4 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 498.4 });
    const nSt = S.draft.edits['p-055-flush']?.style;
    assert(nSt && Math.abs(nSt.freeze_y - 11.0) <= 0.1 && nSt.leading < 0, 'n-handle inward resize must shift freeze_y=+11 & compress leading while keeping bottom anchored');
    assert.strictEqual(nSt.tracking, 0, 'Pure vertical n-handle resize must not mutate tracking');

    S.draft.edits = {};
    S.draft.kaki_naik[1] = -1;
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-055-flush').dispatch('pointerdown', { clientX: 350, clientY: 520 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 531 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 531 });
    assert(S.draft.edits['p-055-flush']?.style?.leading > 0, 'Lowering kaki_naik[1]=-1 must allow +11pt stretch on flush 275pt block');
  }

  // 19. Paragraph no_indent toggle: inspector visibility, Freeze/Cut Mode persistence, and localStorage sync
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    const wrapNoIndent = h.elementsById.get('wrap-prop-no-indent');
    const propNoIndent = h.elementsById.get('prop-no-indent');

    // Selecting normal paragraph p-001 shows checkbox unchecked
    h.ctx.selectBlockById('p-001');
    assert.strictEqual(wrapNoIndent.hidden, false, '#wrap-prop-no-indent must be visible for paragraph');
    assert.strictEqual(propNoIndent.checked, false, '#prop-no-indent must start unchecked for normal paragraph');

    // Toggle #prop-no-indent to true -> edits + localStorage updated without altering freeze geometry keys
    propNoIndent.checked = true;
    propNoIndent.dispatch('change');
    const st1 = S.draft.edits['p-001']?.style;
    assert.strictEqual(st1?.no_indent, true, 'Toggling #prop-no-indent must record no_indent=true in draft.edits');
    assert.strictEqual(st1.frozen, undefined, 'Toggling no_indent must not add frozen');
    assert.strictEqual(st1.freeze_x, undefined, 'Toggling no_indent must not add freeze_x');
    assert.strictEqual(st1.freeze_y, undefined, 'Toggling no_indent must not add freeze_y');
    assert.strictEqual(st1.freeze_slot_h, undefined, 'Toggling no_indent must not add freeze_slot_h');
    const rawSaved1 = h.ctx.localStorage.getItem('imrecs_draft_' + S.articleId);
    assert(rawSaved1, 'Draft must be persisted in localStorage after toggling no_indent');
    assert.strictEqual(JSON.parse(rawSaved1).edits['p-001'].style.no_indent, true);

    // Cut Mode in Freeze on p-055 producing p-055a, plus heading & reference visibility checks
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 1,
      blocks: [
        { id: 'h-001', jenis: 'heading', judul: 'Heading 1', text: 'Introduction', style: {} },
        { id: 'p-055', jenis: 'paragraph', judul: 'P055', text: 'First cut half words. Second cut half words continue here cleanly.', style: { freeze_x: 0, freeze_y: 0 } },
        { id: 'ref-001', jenis: 'reference', judul: 'Ref 1', text: 'Author, A. (2025). Title.', style: {} }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 1,
        blocks: [
          { id: 'h-001', type: 'heading', label: 'Heading 1', page: 1, column: 1, span: 'column', x: 76.54, y: 120.0, width: 213.6, height: 22.0 },
          { id: 'p-055', type: 'paragraph', label: 'P055', page: 1, column: 1, span: 'column', x: 76.54, y: 150.0, width: 213.6, height: 66.0 },
          { id: 'ref-001', type: 'reference', label: 'Ref 1', page: 1, column: 2, span: 'column', x: 305.14, y: 120.0, width: 213.6, height: 33.0 }
        ]
      }
    }, false);

    h.elementsById.get('btn-freeze-layout').dispatch('click');
    h.ctx.executeVisualSplit('p-055', 0.5, false, {
      boxEl: findBox(h, 'p-055'),
      cutTarget: { snappedYPt: 183.0, totalLines: 6 }
    });
    await h.flushAsync();
    assert.strictEqual(S.draft.splits[0].new_id, 'p-055a', 'Cut Mode on p-055 must produce p-055a');

    // Selecting p-055a shows checked=true, toggling to false persists in Draft Lokal & localStorage
    h.ctx.selectBlockById('p-055a');
    assert.strictEqual(wrapNoIndent.hidden, false);
    assert.strictEqual(propNoIndent.checked, true, 'Split continuation p-055a must start with #prop-no-indent checked=true');

    propNoIndent.checked = false;
    propNoIndent.dispatch('change');
    assert.strictEqual(S.draft.edits['p-055a']?.style?.no_indent, false, 'Unchecking p-055a must record no_indent=false in draft.edits');
    const rawSaved2 = h.ctx.localStorage.getItem('imrecs_draft_' + S.articleId);
    assert(rawSaved2);
    assert.strictEqual(JSON.parse(rawSaved2).edits['p-055a'].style.no_indent, false);

    // Selecting heading or reference hides #wrap-prop-no-indent
    h.ctx.selectBlockById('h-001');
    assert.strictEqual(wrapNoIndent.hidden, true, '#wrap-prop-no-indent must be hidden for heading');
    h.ctx.selectBlockById('ref-001');
    assert.strictEqual(wrapNoIndent.hidden, true, '#wrap-prop-no-indent must be hidden for reference');
  }

  // 20. Article 640 object-clearance guard (11pt above full-width table/figure) in Smart Stretch & aggressive vertical drag
  {
    const h = createHarness();
    const S = loadSampleWorkspace(h);
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 553,
      blocks: [
        { id: 'p-017', jenis: 'paragraph', judul: 'P017', text: 'Nineteen lines ending 22pt above full-width Table 1.', style: { freeze_x: 0, freeze_y: 0 } },
        { id: 'tbl-001', jenis: 'table', nomor: 2, judul: 'Table 1', text: 'Cap 1', style: { freeze_x: 0, freeze_y: 0, span: 'page' } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 553,
        blocks: [
          { id: 'p-017', type: 'paragraph', label: 'P017', page: 1, column: 2, span: 'column', x: 305.14, y: 399.4, width: 213.6, height: 209.0 },
          { id: 'tbl-001', type: 'table', label: 'Table 1', nomor: 2, page: 1, column: 0, span: 'page', x: 76.54, y: 630.4, width: 442.2, height: 132.0 }
        ]
      }
    }, false);
    h.elementsById.get('btn-freeze-layout').dispatch('click');

    // A) Drag p-017 +11pt (608.4 -> 619.4, preserving 11pt clearance above tbl-001 at 630.4) -> succeeds cleanly
    findBox(h, 'p-017').dispatch('pointerdown', { clientX: 350, clientY: 500 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 500 });
    findBox(h, 'p-017').dispatch('pointerdown', { clientX: 350, clientY: 500 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 511 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 511 });
    assert.strictEqual(S.draft.edits['p-017']?.style?.leading, 0.611, 'p-017 +11pt stretch must succeed cleanly above 22pt gap');

    // Reset and drag +33pt -> must clamp strictly at +11pt (0.611, bottom 619.4 = 11pt above tbl-001)
    S.draft.edits = {};
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-017').dispatch('pointerdown', { clientX: 350, clientY: 500 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 533 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 533 });
    assert.strictEqual(S.draft.edits['p-017']?.style?.leading, 0.611, 'p-017 +33pt drag must clamp at 11pt clearance (leading=0.611)');

    // Subsequent +11pt downward drag from 619.4 must clamp to 0pt delta (with object-limit toast)
    const nPrev = S.draft.edits['p-017'].style.leading;
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-017').dispatch('pointerdown', { clientX: 350, clientY: 500 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 511 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 511 });
    assert.strictEqual(S.draft.edits['p-017']?.style?.leading, nPrev, 'Further downward drag at 619.4 must clamp at tbl-001 object boundary');
    const lastToast1 = h.elementsById.get('toast-container')?.children.slice(-1)[0]?.textContent || '';
    assert(lastToast1.includes('menyentuh objek di bawahnya'), `Expected object clamp toast, got: ${lastToast1}`);

    // Dragging upward -11pt from 619.4 shrinks leading back to 0
    findBox(h, 'p-017').dispatch('pointerdown', { clientX: 350, clientY: 500 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 489 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 489 });
    assert.strictEqual(S.draft.edits['p-017']?.style?.leading, 0, 'Upward -11pt drag from object limit must restore leading=0');

    // Aggressive straight-down drag (+100pt, dx=0) on p-017 must clamp freeze_y <= 11.0 (never past 619.4)
    S.draft.edits = {};
    h.ctx.rebuildAllOverlays();
    findBox(h, 'p-017').dispatch('pointerdown', { clientX: 350, clientY: 500 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 600 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 600 });
    assert(
      (S.draft.edits['p-017']?.style?.freeze_y ?? 0) <= 11.01,
      `Aggressive straight-down drag must clamp freeze_y <= 11.0 above tbl-001, got ${JSON.stringify(S.draft.edits['p-017'])}`
    );

    // B) p-019 flush 11pt above tbl-002 (204.4 + 239.0 = 443.4 vs tbl-002 y=454.4) -> downward drag produces 0 draft edits
    S.draft.edits = {};
    h.ctx.applyWorkspaceState({
      versi: 'v1',
      halaman: 1,
      halaman_awal: 554,
      blocks: [
        { id: 'p-019', jenis: 'paragraph', judul: 'P019', text: 'Paragraph ending flush 11pt above Table 2.', style: { freeze_x: 0, freeze_y: 0 } },
        { id: 'tbl-002', jenis: 'table', nomor: 3, judul: 'Table 2', text: 'Cap 2', style: { freeze_x: 0, freeze_y: 0, span: 'page' } }
      ],
      layout_map: {
        halaman: 1,
        halaman_awal: 554,
        blocks: [
          { id: 'p-019', type: 'paragraph', label: 'P019', page: 1, column: 2, span: 'column', x: 305.14, y: 204.4, width: 213.6, height: 239.0 },
          { id: 'tbl-002', type: 'table', label: 'Table 2', nomor: 3, page: 1, column: 0, span: 'page', x: 76.54, y: 454.4, width: 442.2, height: 286.0 }
        ]
      }
    }, false);
    findBox(h, 'p-019').dispatch('pointerdown', { clientX: 350, clientY: 300 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 300 });
    findBox(h, 'p-019').dispatch('pointerdown', { clientX: 350, clientY: 300 });
    h.windowMock.dispatch('pointermove', { clientX: 350, clientY: 311 });
    h.windowMock.dispatch('pointerup', { clientX: 350, clientY: 311 });
    assert.strictEqual(S.draft.edits['p-019'], undefined, 'Flush p-019 above tbl-002 must block downward stretch');
    const lastToast2 = h.elementsById.get('toast-container')?.children.slice(-1)[0]?.textContent || '';
    assert(lastToast2.includes('menyentuh objek di bawahnya'), `Expected object clamp toast for p-019, got: ${lastToast2}`);
  }

  console.log('Freeze & Preview mode: 20 JavaScript regression scenarios passed');
})().catch(err => {
  console.error(err);
  process.exit(1);
});
