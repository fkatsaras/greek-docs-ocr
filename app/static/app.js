"use strict";
/* Ψηφιοποίηση εγγράφων — single-page UI (no build step, no external libraries). */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const view = $("#view");

const TYPE_LABELS = { text: "Κείμενο", number: "Αριθμός / ποσό", date: "Ημερομηνία", afm: "ΑΦΜ", amka: "ΑΜΚΑ", iban: "IBAN", phone: "Τηλέφωνο", email: "Email" };
const STATUS = { queued: "Σε αναμονή", processing: "Επεξεργασία…", done: "Προς έλεγχο", reviewed: "Ελέγχθηκε", error: "Σφάλμα" };

const state = {
  health: null, templates: [], types: [], docs: [], filter: "all", selected: new Set(), tray: [],
  threshold: Number(localStorage.getItem("thr")) || 85,
  doc: null, page: 0, tab: null, edits: new Map(), dirty: false, zoom: 1, poll: null,
};

// ---------------------------------------------------------------- helpers
async function api(url, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = { "Content-Type": "application/json" }; delete o.json; }
  const r = await fetch(url, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (_) {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}
let toastTimer;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), err ? 6000 : 2800);
}
function dialog(html, actions = [["close", "Κλείσιμο"]]) {
  const d = $("#dlg");
  $("#dlgContent").innerHTML = html;
  $("#dlgActions").innerHTML = actions.map(([v, label, cls]) => `<button value="${v}" class="${cls || ""}">${label}</button>`).join("");
  d.showModal();
  return new Promise((res) => d.addEventListener("close", () => res(d.returnValue), { once: true }));
}
const fmtDate = (iso) => iso ? new Date(iso).toLocaleString("el-GR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
const tmplName = (id) => (state.templates.find((t) => t.id === id) || {}).name || "—";
function stopPoll() { clearTimeout(state.poll); state.poll = null; }
function statusOf(d) { return d.status === "done" && d.reviewed ? "reviewed" : d.status; }

function displayValue(v, type) {
  if (v === null || v === undefined) return "";
  if (type === "number" && typeof v === "number") return v.toLocaleString("el-GR", { minimumFractionDigits: Number.isInteger(v) ? 0 : 2, maximumFractionDigits: 6 });
  if (type === "date" && /^\d{4}-\d{2}-\d{2}$/.test(v)) { const [y, m, d] = v.split("-"); return `${d}/${m}/${y}`; }
  return String(v);
}

// ---------------------------------------------------------------- routing
let lastHash = location.hash, ignoreHash = false;
window.addEventListener("hashchange", () => {
  if (ignoreHash) { ignoreHash = false; return; }
  if (state.dirty && !confirm("Υπάρχουν αλλαγές που δεν αποθηκεύτηκαν. Να φύγω χωρίς αποθήκευση;")) {
    ignoreHash = true; location.hash = lastHash; return;
  }
  state.dirty = false; lastHash = location.hash; route();
});
window.addEventListener("beforeunload", (e) => { if (state.dirty) { e.preventDefault(); e.returnValue = ""; } });

function route() {
  stopPoll();
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const section = parts[0] === "templates" ? "templates" : "list";
  $$("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === section));
  if (parts[0] === "doc" && parts[1]) return renderReview(parts[1]);
  if (parts[0] === "templates") return renderTemplates(parts[1], parts[2]);
  return renderList();
}

// ---------------------------------------------------------------- list view
function renderList() {
  const tOpts = state.templates.map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("");
  view.innerHTML = `
  <section class="card pad">
    <div class="drop" id="drop">
      <div class="upload-actions">
        <label class="btn primary big">📷 Φωτογραφία<input type="file" id="cam" accept="image/*" capture="environment" hidden></label>
        <label class="btn big">📁 Αρχεία / PDF<input type="file" id="files" accept="image/*,.pdf,.tif,.tiff,.heic,.heif" multiple hidden></label>
      </div>
      <div class="upload-opts">
        <label class="row">Πρότυπο <select id="tmplSel">${tOpts}</select></label>
        <label class="row"><input type="checkbox" id="combine"> Όλες οι εικόνες είναι σελίδες <b>ενός</b> εγγράφου</label>
      </div>
      <div class="tray" id="tray" hidden></div>
      <div class="progress" id="prog" hidden><div></div></div>
      <div class="muted small hide-sm" style="margin-top:.6em">ή σύρετε αρχεία εδώ (JPG, PNG, PDF, TIFF, HEIC)</div>
    </div>
  </section>
  <section class="card" style="margin-top:1em">
    <div class="toolbar">
      <input type="checkbox" id="selAll" title="Επιλογή όλων">
      <div class="filters row">
        <button data-f="all">Όλα</button><button data-f="todo">Προς έλεγχο</button>
        <button data-f="reviewed">Ελέγχθηκαν</button><button data-f="unexported">Χωρίς εξαγωγή</button>
      </div>
      <span class="spacer"></span>
      <button class="primary" id="btnExport">⬇ Εξαγωγή σε Excel</button>
    </div>
    <ul class="doclist" id="docs"><li class="empty">Φόρτωση…</li></ul>
  </section>`;
  const sel = $("#tmplSel");
  sel.value = localStorage.getItem("tmpl") || "general";
  if (!sel.value && state.templates[0]) sel.value = state.templates[0].id;
  sel.onchange = () => localStorage.setItem("tmpl", sel.value);
  $("#combine").checked = localStorage.getItem("combine") === "1";
  $("#combine").onchange = (e) => { localStorage.setItem("combine", e.target.checked ? "1" : "0"); renderTray(); };

  $("#cam").onchange = (e) => {
    const files = [...e.target.files]; e.target.value = "";
    if (!files.length) return;
    if ($("#combine").checked) { state.tray.push(...files); renderTray(); }
    else upload(files, false);
  };
  $("#files").onchange = (e) => { const files = [...e.target.files]; e.target.value = ""; if (files.length) upload(files, $("#combine").checked); };
  const drop = $("#drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); const f = [...e.dataTransfer.files]; if (f.length) upload(f, $("#combine").checked); };

  $$(".filters button").forEach((b) => (b.onclick = () => { state.filter = b.dataset.f; drawDocs(); }));
  $("#selAll").onchange = (e) => { const vis = visibleDocs(); state.selected = new Set(e.target.checked ? vis.map((d) => d.id) : []); drawDocs(); };
  $("#btnExport").onclick = exportExcel;
  renderTray();
  loadDocs();
}

function renderTray() {
  const tray = $("#tray"); if (!tray) return;
  if (!state.tray.length) { tray.hidden = true; tray.innerHTML = ""; return; }
  tray.hidden = false;
  tray.innerHTML = state.tray.map((f) => `<img src="${URL.createObjectURL(f)}" alt="">`).join("") +
    `<button class="primary" id="trayGo">Αποστολή ως 1 έγγραφο (${state.tray.length} σελ.)</button><button id="trayClear">Ακύρωση</button>`;
  $("#trayGo").onclick = () => { const f = state.tray; state.tray = []; upload(f, true); renderTray(); };
  $("#trayClear").onclick = () => { state.tray = []; renderTray(); };
}

function upload(files, combine) {
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f, f.name || "photo.jpg"));
  fd.append("combine", combine ? "true" : "false");
  fd.append("template", $("#tmplSel")?.value || "");
  const prog = $("#prog"), bar = prog.firstElementChild;
  prog.hidden = false; bar.style.width = "0";
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/docs");
  xhr.upload.onprogress = (e) => { if (e.lengthComputable) bar.style.width = (100 * e.loaded / e.total) + "%"; };
  xhr.onload = () => {
    prog.hidden = true;
    if (xhr.status >= 300) { toast("Αποτυχία αποστολής: " + xhr.responseText, true); return; }
    const n = JSON.parse(xhr.responseText).length;
    toast(n === 1 ? "Ανέβηκε — η αναγνώριση ξεκίνησε" : `Ανέβηκαν ${n} έγγραφα`);
    loadDocs();
  };
  xhr.onerror = () => { prog.hidden = true; toast("Αποτυχία σύνδεσης με τον υπολογιστή", true); };
  xhr.send(fd);
}

async function loadDocs() {
  try { state.docs = await api("/api/docs"); } catch (e) { toast(e.message, true); return; }
  drawDocs();
  stopPoll();
  if (state.docs.some((d) => d.status === "queued" || d.status === "processing")) state.poll = setTimeout(loadDocs, 2000);
}

function visibleDocs() {
  return state.docs.filter((d) => state.filter === "all" ||
    (state.filter === "todo" && d.status === "done" && !d.reviewed) ||
    (state.filter === "reviewed" && d.reviewed) ||
    (state.filter === "unexported" && d.status === "done" && !d.exported));
}

function drawDocs() {
  const ul = $("#docs"); if (!ul) return;
  $$(".filters button").forEach((b) => b.classList.toggle("on", b.dataset.f === state.filter));
  const docs = visibleDocs();
  const n = docs.filter((d) => state.selected.has(d.id)).length;
  $("#btnExport").textContent = n ? `⬇ Εξαγωγή επιλεγμένων (${n})` : "⬇ Εξαγωγή σε Excel";
  if (!docs.length) { ul.innerHTML = `<li class="empty">${state.docs.length ? "Κανένα έγγραφο σε αυτό το φίλτρο." : "Δεν υπάρχουν ακόμα έγγραφα. Τραβήξτε μια φωτογραφία ή ανεβάστε αρχεία."}</li>`; return; }
  ul.innerHTML = docs.map((d) => {
    const st = statusOf(d);
    const busy = st === "queued" || st === "processing";
    const warn = [];
    if (d.low_conf) warn.push(`<span title="Λέξεις/κελιά με χαμηλή βεβαιότητα">⚠ ${d.low_conf} αβέβαια</span>`);
    if (d.invalid_fields) warn.push(`<span style="color:var(--bad)" title="Πεδία που απέτυχαν στον έλεγχο">✗ ${d.invalid_fields} άκυρα</span>`);
    return `<li>
      <input type="checkbox" data-sel="${d.id}" ${state.selected.has(d.id) ? "checked" : ""} ${d.status !== "done" ? "disabled" : ""}>
      <div>
        <div class="name">${d.status === "done" ? `<a href="#/doc/${d.id}">${esc(d.name)}</a>` : esc(d.name)}</div>
        <div class="meta"><span class="chip ${st}">${busy ? '<span class="spin"></span> ' : ""}${STATUS[st]}${d.progress ? " " + d.progress : ""}</span>
          <span>${fmtDate(d.created)}</span><span>${d.pages} σελ.</span>${d.tables ? `<span>${d.tables} πίν.</span>` : ""}
          <span>${esc(tmplName(d.template))}</span>${warn.join("")}${d.exported ? `<span title="${fmtDate(d.exported)}">⬇ εξήχθη</span>` : ""}
          ${d.error ? `<span style="color:var(--bad)">${esc(d.error)}</span>` : ""}</div>
      </div>
      <div class="acts">${d.status === "done" ? `<a class="btn" href="#/doc/${d.id}">Έλεγχος</a>` : ""}
        ${d.status === "error" ? `<button data-retry="${d.id}">Ξανά</button>` : ""}
        <button class="ghost danger" data-del="${d.id}" title="Διαγραφή">🗑</button></div>
    </li>`;
  }).join("");
  $$("[data-sel]", ul).forEach((c) => (c.onchange = () => { c.checked ? state.selected.add(c.dataset.sel) : state.selected.delete(c.dataset.sel); drawDocs(); }));
  $$("[data-del]", ul).forEach((b) => (b.onclick = async () => {
    const d = state.docs.find((x) => x.id === b.dataset.del);
    if (await dialog(`<p>Διαγραφή του «${esc(d.name)}»;</p>`, [["no", "Άκυρο"], ["yes", "Διαγραφή", "primary"]]) !== "yes") return;
    await api(`/api/docs/${d.id}`, { method: "DELETE" }); state.selected.delete(d.id); loadDocs();
  }));
  $$("[data-retry]", ul).forEach((b) => (b.onclick = async () => { await api(`/api/docs/${b.dataset.retry}/reprocess`, { method: "POST" }); loadDocs(); }));
}

function exportExcel() {
  let ids = [...state.selected];
  if (!ids.length) ids = visibleDocs().filter((d) => d.status === "done").map((d) => d.id);
  if (!ids.length) { toast("Δεν υπάρχουν ολοκληρωμένα έγγραφα για εξαγωγή", true); return; }
  const unreviewed = state.docs.filter((d) => ids.includes(d.id) && !d.reviewed).length;
  const go = () => { window.location.href = "/api/export?ids=" + ids.join(","); setTimeout(loadDocs, 1500); };
  if (unreviewed) {
    dialog(`<p><b>${unreviewed}</b> από τα ${ids.length} έγγραφα δεν έχουν ελεγχθεί ακόμα.</p><p class="muted small">Στο Excel, οι αβέβαιες τιμές θα είναι κίτρινες και οι άκυρες κόκκινες.</p>`,
      [["no", "Άκυρο"], ["yes", "Εξαγωγή", "primary"]]).then((v) => v === "yes" && go());
  } else go();
}

// ---------------------------------------------------------------- review view
async function renderReview(id) {
  view.innerHTML = `<div class="card pad muted">Φόρτωση…</div>`;
  let doc;
  try { doc = await api(`/api/docs/${id}`); } catch (e) { view.innerHTML = `<div class="card pad">Το έγγραφο δεν βρέθηκε. <a href="#/">Πίσω</a></div>`; return; }
  if (doc.status !== "done") {
    view.innerHTML = `<div class="card pad"><p><a href="#/">← Έγγραφα</a></p><h2>${esc(doc.name)}</h2>
      <p><span class="chip ${doc.status}">${doc.status !== "error" ? '<span class="spin"></span> ' : ""}${STATUS[doc.status]} ${doc.progress || ""}</span></p>
      ${doc.error ? `<p style="color:var(--bad)">${esc(doc.error)}</p><button id="retry">Επανάληψη</button>` : ""}</div>`;
    if (doc.error) $("#retry").onclick = async () => { await api(`/api/docs/${id}/reprocess`, { method: "POST" }); renderReview(id); };
    else state.poll = setTimeout(() => renderReview(id), 2000);
    return;
  }
  state.doc = doc; state.edits = new Map(); state.dirty = false;
  if (state.page >= doc.pages.length || state._docId !== id) { state.page = 0; state.tab = null; state.zoom = 1; }
  state._docId = id;
  const tmpl = state.templates.find((t) => t.id === doc.template);
  const nTables = doc.pages.reduce((a, p) => a + p.tables.length, 0);
  if (!state.tab) state.tab = tmpl && tmpl.fields.length ? "fields" : nTables ? "tables" : "text";
  const tOpts = `<option value="">— χωρίς πρότυπο —</option>` + state.templates.map((t) => `<option value="${esc(t.id)}" ${t.id === doc.template ? "selected" : ""}>${esc(t.name)}</option>`).join("");

  view.innerHTML = `
  <div class="review-top">
    <a href="#/" class="btn">← Έγγραφα</a>
    <span class="title" contenteditable="true" id="docName" spellcheck="false">${esc(doc.name)}</span>
    <span class="chip ${statusOf(doc)}">${STATUS[statusOf(doc)]}</span>
    <span class="spacer"></span>
    <label class="row small">Πρότυπο <select id="docTmpl">${tOpts}</select></label>
  </div>
  <div class="panes">
    <section class="card viewer">
      <div class="vbar">
        <span id="pageTabs" class="row"></span><span class="spacer"></span>
        <label class="row small" title="Επισήμανση αβέβαιων λέξεων πάνω στην εικόνα"><input type="checkbox" id="showLow" checked> αβέβαια</label>
        <button id="zOut" title="Σμίκρυνση">−</button><button id="zIn" title="Μεγέθυνση">+</button>
      </div>
      <div class="imgbox" id="imgbox"><div class="imgwrap" id="imgwrap"><img id="pageImg" alt="σελίδα"><svg id="ovl" preserveAspectRatio="none"></svg></div></div>
    </section>
    <section class="card editor">
      <div class="magnifier"><canvas id="mag"></canvas><div class="hint" id="magHint">Πατήστε ένα πεδίο, κελί ή γραμμή για να δείτε εδώ το πρωτότυπο σε μεγέθυνση</div></div>
      <div class="tabs">
        <button data-tab="fields">Πεδία</button>
        <button data-tab="tables">Πίνακες (${nTables})</button>
        <button data-tab="text">Κείμενο</button>
      </div>
      <div class="tabpane" id="pane"></div>
      <div class="savebar">
        <button class="primary" id="btnSave">Αποθήκευση</button>
        <button class="ok" id="btnDone">✓ Ελέγχθηκε & επόμενο</button>
        <span id="dirty" class="row small muted" hidden><span class="dirty-dot"></span> μη αποθηκευμένες αλλαγές</span>
        <span class="spacer"></span>
        <button class="ghost small" id="btnMore">⋯</button>
      </div>
    </section>
  </div>`;

  $("#docTmpl").onchange = async (e) => {
    try {
      const d = await api(`/api/docs/${id}`, { method: "PUT", json: { edits: [...state.edits.values()], template: e.target.value } });
      state.tab = "fields"; applyDoc(d); toast("Τα πεδία εξήχθησαν ξανά με το νέο πρότυπο");
    } catch (err) { toast(err.message, true); }
  };
  $("#docName").onblur = (e) => { const v = e.target.textContent.trim(); if (v && v !== state.doc.name) api(`/api/docs/${id}`, { method: "PUT", json: { name: v } }).then(() => (state.doc.name = v)); };
  $("#docName").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } };
  $$(".tabs button").forEach((b) => (b.onclick = () => { state.tab = b.dataset.tab; drawPane(); }));
  $("#zIn").onclick = () => setZoom(state.zoom * 1.5);
  $("#zOut").onclick = () => setZoom(state.zoom / 1.5);
  $("#showLow").onchange = (e) => $("#imgwrap").classList.toggle("hide-low", !e.target.checked);
  $("#btnSave").onclick = () => save(false);
  $("#btnDone").onclick = () => save(true);
  $("#btnMore").onclick = moreMenu;
  setPage(state.page);
  drawPane();
}

function applyDoc(d) {
  state.doc = d; state.edits = new Map(); setDirty(false);
  drawOverlay(); drawPane();
}

function setDirty(v) { state.dirty = v; const el = $("#dirty"); if (el) el.hidden = !v; }

function setZoom(z) {
  state.zoom = Math.max(1, Math.min(4, z));
  $("#imgwrap").style.width = state.zoom * 100 + "%";
}

function setPage(p) {
  state.page = p;
  const doc = state.doc, page = doc.pages[p];
  $("#pageTabs").innerHTML = doc.pages.length > 1 ? doc.pages.map((_, i) => `<button class="${i === p ? "primary" : ""}" data-pg="${i}">${i + 1}</button>`).join("") : `<span class="small muted">1 σελίδα</span>`;
  $$("[data-pg]").forEach((b) => (b.onclick = () => setPage(Number(b.dataset.pg))));
  $("#pageImg").src = `/api/docs/${doc.id}/page/${p}.jpg?v=${encodeURIComponent(doc.updated || "")}`;
  $("#ovl").setAttribute("viewBox", `0 0 ${page.width} ${page.height}`);
  setZoom(state.zoom);
  drawOverlay();
}

function isLowField(f) { return f && f.value !== "" && f.value !== null && !f.edited && (f.conf ?? 100) < state.threshold; }

function drawOverlay() {
  const doc = state.doc, p = state.page, page = doc.pages[p];
  const r = (b, cls, key) => b ? `<rect class="ov ${cls}" data-key="${key}" x="${b[0]}" y="${b[1]}" width="${b[2]}" height="${b[3]}"/>` : "";
  let s = "";
  page.tables.forEach((t, ti) => t.cells.forEach((c, ci) => {
    const low = c.t && !c.edited && c.conf < state.threshold;
    s += r(c.b, "cell" + (low ? " low" : ""), `c:${p}:${ti}:${ci}`);
  }));
  page.lines.forEach((ln, li) => { if (!ln.edited) ln.words.forEach((w) => { if (w.c < state.threshold) s += r(w.b, "low", `l:${p}:${li}`); }); });
  Object.entries(doc.fields || {}).forEach(([name, f]) => {
    if (f.page === p && f.b && f.valid === false && !f.edited) s += r(f.b, "bad", `f:${name}`);
  });
  s += `<rect class="ov focus" id="focusRect" x="0" y="0" width="0" height="0" visibility="hidden"/>`;
  const svg = $("#ovl");
  svg.innerHTML = s;
  svg.onclick = (e) => { const k = e.target.dataset && e.target.dataset.key; if (k) focusKey(k); };
}

function focusKey(key) {
  const tab = key[0] === "f" ? "fields" : key[0] === "c" ? "tables" : "text";
  if (state.tab !== tab) { state.tab = tab; drawPane(); }
  const el = $(`[data-key="${CSS.escape(key)}"]`, $("#pane"));
  if (el) { el.scrollIntoView({ block: "center", behavior: "smooth" }); el.focus({ preventScroll: true }); }
}

function magnify(p, b) {
  const hint = $("#magHint");
  if (!b) { hint.hidden = false; hint.textContent = "Δεν υπάρχει θέση στην εικόνα για αυτό το στοιχείο"; clearMag(); return; }
  if (p !== state.page) setPage(p);
  const img = $("#pageImg");
  if (!img.complete || !img.naturalWidth) { img.addEventListener("load", () => magnify(p, b), { once: true }); return; }
  hint.hidden = true;
  const page = state.doc.pages[p];
  const s = img.naturalWidth / page.width;
  const [x, y, w, h] = b;
  const padX = Math.max(40, w * 0.12), padY = Math.max(18, h * 0.5);
  let sx = Math.max(0, (x - padX) * s), sy = Math.max(0, (y - padY) * s);
  let sw = Math.min(img.naturalWidth - sx, (w + 2 * padX) * s), sh = Math.min(img.naturalHeight - sy, (h + 2 * padY) * s);
  const c = $("#mag"), dpr = window.devicePixelRatio || 1;
  c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);
  const k = Math.min(c.width / sw, c.height / sh);
  const dw = sw * k, dh = sh * k, dx = (c.width - dw) / 2, dy = (c.height - dh) / 2;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, sx, sy, sw, sh, dx, dy, dw, dh);
  ctx.strokeStyle = "rgba(47,128,237,.9)"; ctx.lineWidth = 2 * dpr;
  ctx.strokeRect(dx + (x * s - sx) * k, dy + (y * s - sy) * k, w * s * k, h * s * k);
  const fr = $("#focusRect");
  if (fr) { fr.setAttribute("x", x); fr.setAttribute("y", y); fr.setAttribute("width", w); fr.setAttribute("height", h); fr.setAttribute("visibility", "visible"); }
  const box = $("#imgbox"), ds = $("#imgwrap").clientWidth / page.width;
  box.scrollTo({ top: y * ds - box.clientHeight / 3, left: Math.max(0, x * ds - 30), behavior: "smooth" });
}
function clearMag() { const c = $("#mag"); c.getContext("2d").clearRect(0, 0, c.width, c.height); }

function drawPane() {
  $$(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === state.tab));
  const pane = $("#pane");
  const legend = `<div class="legend"><span><i class="sw low"></i>αβέβαιο</span><span><i class="sw bad"></i>άκυρο</span><span><i class="sw ed"></i>διορθώθηκε</span>
    <label class="row">όριο βεβαιότητας <input type="range" id="thr" min="50" max="99" value="${state.threshold}" style="width:90px"> <b id="thrv">${state.threshold}</b></label></div>`;
  if (state.tab === "fields") pane.innerHTML = legend + fieldsHtml();
  else if (state.tab === "tables") pane.innerHTML = legend + tablesHtml();
  else pane.innerHTML = legend + textHtml();
  $("#thr").oninput = (e) => { $("#thrv").textContent = e.target.value; };
  $("#thr").onchange = (e) => { state.threshold = Number(e.target.value); localStorage.setItem("thr", state.threshold); drawOverlay(); drawPane(); };
  wirePane();
}

function fieldsHtml() {
  const doc = state.doc, tmpl = state.templates.find((t) => t.id === doc.template);
  const defs = tmpl ? tmpl.fields : [];
  const names = defs.map((f) => f.name).concat(Object.keys(doc.fields || {}).filter((n) => !defs.some((f) => f.name === n)));
  if (!names.length) {
    return `<p class="muted">Δεν έχει επιλεγεί πρότυπο με πεδία. Το πρότυπο ορίζει ποιες τιμές (π.χ. ΑΦΜ, Ημερομηνία, Σύνολο) γίνονται στήλες στο φύλλο «Έγγραφα» του Excel.</p>
      <a class="btn primary" href="#/templates/new/${doc.id}">＋ Νέο πρότυπο από αυτό το έγγραφο</a>`;
  }
  const rows = names.map((name) => {
    const def = defs.find((f) => f.name === name) || { type: "text" };
    const f = (doc.fields || {})[name] || {};
    const edit = state.edits.get("f:" + name);
    const val = edit ? edit.value : displayValue(f.value, def.type);
    let st = `<span class="fstate muted">— δεν βρέθηκε</span>`, cls = "";
    if (edit) st = `<span class="fstate muted">αλλαγμένο</span>`;
    else if (f.valid === false && f.value !== "") { st = `<span class="fstate bad">✗ άκυρο</span>`; cls = "bad"; }
    else if (isLowField(f)) { st = `<span class="fstate low">⚠ ελέγξτε</span>`; cls = "low"; }
    else if (f.valid === true) st = `<span class="fstate ok">✓ έγκυρο</span>`;
    else if (f.value !== undefined && f.value !== "") st = `<span class="fstate ok">✓</span>`;
    return `<label for="f_${esc(name)}">${esc(name)} <span class="muted small">${TYPE_LABELS[def.type] || ""}</span></label>
      <input type="text" id="f_${esc(name)}" class="${cls}" data-key="f:${esc(name)}" data-name="${esc(name)}" value="${esc(val)}" ${def.type === "number" || def.type === "afm" || def.type === "amka" ? 'inputmode="decimal"' : ""}>
      ${st}`;
  }).join("");
  return `<div class="fields">${rows}</div>
    <div class="row" style="margin-top:1em"><button id="reextract">↻ Εξαγωγή πεδίων ξανά</button>
    <a class="btn" href="#/templates/${esc(doc.template || "")}">✎ Επεξεργασία προτύπου</a></div>`;
}

function headerRows(t) {
  const rows = {};
  t.cells.forEach((c) => (rows[c.r] = rows[c.r] || []).push(c.t));
  const isNum = (s) => /^[-−]?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?\s*[%€]?$/.test((s || "").trim());
  for (let r = 0; r < Math.min(4, t.rows); r++) if ((rows[r] || []).some(isNum)) return r;
  return 0;
}

function tablesHtml() {
  const doc = state.doc;
  let out = "", k = 0;
  doc.pages.forEach((p, pi) => p.tables.forEach((t, ti) => {
    k++;
    const hdr = headerRows(t);
    const start = {};
    t.cells.forEach((c, ci) => (start[c.r + ":" + c.c] = ci));
    const covered = new Set();
    t.cells.forEach((c) => { for (let r = c.r; r < c.r + c.rs; r++) for (let q = c.c; q < c.c + c.cs; q++) if (r !== c.r || q !== c.c) covered.add(r + ":" + q); });
    let rows = "";
    for (let r = 0; r < t.rows; r++) {
      rows += "<tr>";
      for (let q = 0; q < t.cols; q++) {
        const ci = start[r + ":" + q];
        if (ci === undefined) { if (!covered.has(r + ":" + q)) rows += "<td></td>"; continue; }
        const c = t.cells[ci], key = `c:${pi}:${ti}:${ci}`;
        const edit = state.edits.get(key);
        const low = c.t && !c.edited && !edit && c.conf < state.threshold;
        const num = /^[-−]?[\d.,]+\s*[%€]?$/.test((c.t || "").trim());
        const cls = [r < hdr ? "hdr" : "", low ? "low" : "", c.edited || edit ? "edited" : "", num && r >= hdr ? "num" : ""].join(" ");
        rows += `<td class="${cls}" ${c.rs > 1 ? `rowspan="${c.rs}"` : ""} ${c.cs > 1 ? `colspan="${c.cs}"` : ""} contenteditable="true" spellcheck="false"
          data-key="${key}" data-r="${r}" data-c="${q}" data-t="${pi}:${ti}">${esc(edit ? edit.text : c.t)}</td>`;
      }
      rows += "</tr>";
    }
    out += `<h3 class="small muted">Πίνακας ${k} · σελίδα ${pi + 1} · ${t.rows}×${t.cols}</h3><div class="tblwrap"><table class="grid">${rows}</table></div>`;
  }));
  return out || `<p class="muted">Δεν εντοπίστηκαν πίνακες με γραμμές σε αυτό το έγγραφο.</p>`;
}

function textHtml() {
  const doc = state.doc;
  return `<div class="lines">` + doc.pages.map((p, pi) => (doc.pages.length > 1 ? `<h3 class="small muted">Σελίδα ${pi + 1}</h3>` : "") +
    p.lines.map((ln, li) => {
      const key = `l:${pi}:${li}`, edit = state.edits.get(key);
      const html = edit ? esc(edit.text) : ln.edited ? esc(ln.t) : ln.words.map((w) => w.c < state.threshold ? `<span class="w-low">${esc(w.t)}</span>` : esc(w.t)).join(" ");
      return `<div class="ln ${ln.edited || edit ? "edited" : ""}" contenteditable="true" spellcheck="false" data-key="${key}">${html}</div>`;
    }).join("")).join("") + `</div>`;
}

function wirePane() {
  const doc = state.doc, pane = $("#pane");
  $$("[data-key]", pane).forEach((el) => {
    const key = el.dataset.key;
    el.addEventListener("focus", () => {
      const [kind, a, b, c] = key.split(":");
      if (kind === "f") { const f = doc.fields[key.slice(2)] || {}; magnify(f.page ?? state.page, f.b); }
      else if (kind === "c") { const cell = doc.pages[a].tables[b].cells[c]; magnify(Number(a), cell.b); }
      else if (kind === "l") { const ln = doc.pages[a].lines[b]; magnify(Number(a), ln.b); }
    });
    el.addEventListener("input", () => {
      const [kind, a, b, c] = key.split(":");
      if (kind === "f") state.edits.set(key, { kind: "field", name: el.dataset.name, value: el.value });
      else if (kind === "c") state.edits.set(key, { kind: "cell", page: +a, table: +b, cell: +c, text: el.textContent });
      else state.edits.set(key, { kind: "line", page: +a, line: +b, text: el.textContent });
      el.classList.remove("low", "bad"); el.classList.add("edited");
      setDirty(true);
    });
    if (el.tagName === "TD") el.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const r = Number(el.dataset.r) + (e.shiftKey ? -1 : 1);
      const next = $(`td[data-t="${el.dataset.t}"][data-c="${el.dataset.c}"][data-r="${r}"]`, pane);
      (next || el).focus();
    });
    if (el.classList.contains("ln")) el.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); el.blur(); } });
  });
  const re = $("#reextract");
  if (re) re.onclick = async () => {
    try { applyDoc(await api(`/api/docs/${doc.id}`, { method: "PUT", json: { edits: [...state.edits.values()], reextract: true } })); toast("Τα πεδία εξήχθησαν ξανά (οι χειροκίνητες τιμές κρατήθηκαν)"); }
    catch (e) { toast(e.message, true); }
  };
}

async function save(reviewed) {
  const doc = state.doc;
  try {
    const body = { edits: [...state.edits.values()] };
    if (reviewed) body.reviewed = true;
    const d = await api(`/api/docs/${doc.id}`, { method: "PUT", json: body });
    applyDoc(d);
    if (!reviewed) { toast("Αποθηκεύτηκε"); return; }
    const docs = await api("/api/docs");
    const next = docs.filter((x) => x.status === "done" && !x.reviewed && x.id !== doc.id).pop();
    toast(next ? "✓ Ελέγχθηκε — επόμενο έγγραφο" : "✓ Ελέγχθηκε — δεν υπάρχουν άλλα για έλεγχο");
    location.hash = next ? `#/doc/${next.id}` : "#/";
  } catch (e) { toast("Η αποθήκευση απέτυχε: " + e.message, true); }
}

async function moreMenu() {
  const doc = state.doc;
  const v = await dialog(`<h3 style="margin-top:0">${esc(doc.name)}</h3>
    <p class="small muted">Εντοπίστηκε: ${doc.pages.map((p) => p.steps.join(", ") || "—").join(" | ")}</p>`,
    [["txt", "Λήψη κειμένου (.txt)"], ["xlsx", "Excel μόνο για αυτό"], ["redo", "Νέα αναγνώριση"], ["unrev", "Σήμανση ως μη ελεγμένο"], ["close", "Κλείσιμο"]]);
  if (v === "txt") window.open(`/api/docs/${doc.id}/text`);
  if (v === "xlsx") window.location.href = `/api/export?ids=${doc.id}`;
  if (v === "unrev") applyDoc(await api(`/api/docs/${doc.id}`, { method: "PUT", json: { reviewed: false } }));
  if (v === "redo") {
    if (await dialog("<p>Νέα αναγνώριση από την αρχή; Οι διορθώσεις σε αυτό το έγγραφο θα χαθούν.</p>", [["no", "Άκυρο"], ["yes", "Ναι", "primary"]]) !== "yes") return;
    await api(`/api/docs/${doc.id}/reprocess`, { method: "POST" }); state.dirty = false; renderReview(doc.id);
  }
}

document.addEventListener("keydown", (e) => {
  if (!state.doc || !location.hash.startsWith("#/doc/")) return;
  if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(false); }
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); save(true); }
});

// ---------------------------------------------------------------- templates
async function renderTemplates(id, fromDoc) {
  await loadTemplates();
  if (!id) {
    view.innerHTML = `<section class="card pad"><div class="row"><h2 style="margin:0">Πρότυπα</h2><span class="spacer"></span>
      <a class="btn primary" href="#/templates/new">＋ Νέο πρότυπο</a></div>
      <div class="help">Ένα πρότυπο λέει ποιες τιμές να βρει σε κάθε έγγραφο (π.χ. ΑΦΜ, Ημερομηνία, Σύνολο). Κάθε πεδίο γίνεται στήλη στο φύλλο «Έγγραφα» του Excel, μία γραμμή ανά έγγραφο. Οι πίνακες εξάγονται πάντα, με ή χωρίς πρότυπο.</div>
      <div class="tmpl-list">${state.templates.map((t) => `<div class="card" data-id="${esc(t.id)}"><b>${esc(t.name)}</b><div class="small muted">${t.fields.length ? t.fields.map((f) => esc(f.name)).join(" · ") : "χωρίς πεδία"}</div></div>`).join("")}</div></section>`;
    $$(".tmpl-list .card").forEach((c) => (c.onclick = () => (location.hash = `#/templates/${c.dataset.id}`)));
    return;
  }
  const t = id === "new" ? { id: "", name: "", fields: [] } : structuredClone(state.templates.find((x) => x.id === id) || { id: "", name: "", fields: [] });
  const docs = (await api("/api/docs")).filter((d) => d.status === "done");
  view.innerHTML = `<section class="card pad">
    <p><a href="#/templates">← Πρότυπα</a></p>
    <label class="row"><b>Όνομα προτύπου</b> <input type="text" id="tName" value="${esc(t.name)}" placeholder="π.χ. Τιμολόγια προμηθευτών" style="flex:1"></label>
    <div class="help"><b>Ετικέτες στο έγγραφο:</b> γράψτε το κείμενο όπως είναι τυπωμένο δίπλα ή πάνω από την τιμή (π.χ. «Α.Φ.Μ.»). Μπορείτε να βάλετε πολλές, χωρισμένες με κόμμα. Τόνοι, κεφαλαία, τελείες και μικρά λάθη αναγνώρισης δεν πειράζουν.
      Ο <b>τύπος</b> ελέγχει την τιμή: ο ΑΦΜ και ο ΑΜΚΑ ελέγχονται με το ψηφίο ελέγχου τους, τα ποσά γίνονται αριθμοί και οι ημερομηνίες ημερομηνίες στο Excel.</div>
    <table class="ftable"><thead><tr><th style="width:24%">Στήλη στο Excel</th><th>Ετικέτες στο έγγραφο</th><th style="width:17%">Τύπος</th><th style="width:16%">Regex (προαιρ.)</th><th></th></tr></thead><tbody id="fRows"></tbody></table>
    <div class="row" style="margin-top:.6em"><button id="addF">＋ Πεδίο</button>
      ${docs.length ? `<span class="spacer"></span><select id="sugDoc"><option value="">Πρόταση πεδίων από έγγραφο…</option>${docs.map((d) => `<option value="${d.id}" ${d.id === fromDoc ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>` : ""}</div>
    <div class="row" style="margin-top:1.2em"><button class="primary" id="tSave">Αποθήκευση</button>
      ${t.id && t.id !== "general" ? `<button class="danger" id="tDel">Διαγραφή</button>` : ""}</div>
  </section>`;
  const typeOpts = (sel) => state.types.map((ty) => `<option value="${ty}" ${ty === sel ? "selected" : ""}>${TYPE_LABELS[ty] || ty}</option>`).join("");
  const draw = () => {
    $("#fRows").innerHTML = t.fields.map((f, i) => `<tr>
      <td><input type="text" data-i="${i}" data-k="name" value="${esc(f.name)}" placeholder="π.χ. ΑΦΜ"></td>
      <td><input type="text" data-i="${i}" data-k="anchors" value="${esc((f.anchors || []).join(", "))}" placeholder="π.χ. ΑΦΜ, Α.Φ.Μ."></td>
      <td><select data-i="${i}" data-k="type">${typeOpts(f.type || "text")}</select></td>
      <td><input type="text" data-i="${i}" data-k="regex" value="${esc(f.regex || "")}" placeholder="regex (προαιρετικό)"></td>
      <td><button class="ghost danger" data-rm="${i}" title="Αφαίρεση">✕</button></td></tr>`).join("") ||
      `<tr><td colspan="5" class="muted small">Χωρίς πεδία — θα εξάγονται μόνο πίνακες και κείμενο.</td></tr>`;
    $$("#fRows [data-k]").forEach((el) => (el.oninput = () => {
      const f = t.fields[el.dataset.i];
      f[el.dataset.k] = el.dataset.k === "anchors" ? el.value.split(",").map((s) => s.trim()).filter(Boolean) : el.value;
    }));
    $$("#fRows [data-rm]").forEach((b) => (b.onclick = () => { t.fields.splice(Number(b.dataset.rm), 1); draw(); }));
  };
  draw();
  $("#addF").onclick = () => { t.fields.push({ name: "", anchors: [], type: "text" }); draw(); $$("#fRows input[data-k=name]").pop().focus(); };
  const sug = $("#sugDoc");
  const suggest = async (docId) => {
    if (!docId) return;
    const list = await api(`/api/docs/${docId}/suggest-fields`);
    if (!list.length) { toast("Δεν βρέθηκαν ζεύγη «ετικέτα: τιμή» σε αυτό το έγγραφο"); return; }
    const v = await dialog(`<h3 style="margin-top:0">Προτεινόμενα πεδία</h3><p class="small muted">Επιλέξτε ποια θέλετε ως στήλες.</p>
      <div style="max-height:50vh;overflow:auto">${list.map((s, i) => `<label class="row" style="padding:.25em 0"><input type="checkbox" data-s="${i}" checked>
      <b>${esc(s.name)}</b> <span class="muted small">${esc(s.example).slice(0, 40)} · ${TYPE_LABELS[s.type]}</span></label>`).join("")}</div>`,
      [["no", "Άκυρο"], ["yes", "Προσθήκη", "primary"]]);
    if (v !== "yes") return;
    $$("#dlgContent [data-s]").forEach((c) => { if (c.checked) { const s = list[c.dataset.s]; t.fields.push({ name: s.name, anchors: s.anchors, type: s.type }); } });
    if (!t.name) { const d = docs.find((x) => x.id === docId); $("#tName").value = t.name = d ? "Πρότυπο: " + d.name : ""; }
    draw();
  };
  if (sug) { sug.onchange = () => suggest(sug.value); if (fromDoc) suggest(fromDoc); }
  $("#tName").oninput = (e) => (t.name = e.target.value);
  $("#tSave").onclick = async () => {
    t.name = $("#tName").value.trim();
    if (!t.name) { toast("Δώστε όνομα στο πρότυπο", true); return; }
    try {
      const saved = await api("/api/templates", { method: "POST", json: t });
      await loadTemplates(); toast("Το πρότυπο αποθηκεύτηκε");
      if (fromDoc) { await api(`/api/docs/${fromDoc}`, { method: "PUT", json: { template: saved.id } }); location.hash = `#/doc/${fromDoc}`; }
      else location.hash = "#/templates";
    } catch (e) { toast(e.message, true); }
  };
  const del = $("#tDel");
  if (del) del.onclick = async () => {
    if (await dialog(`<p>Διαγραφή του προτύπου «${esc(t.name)}»;</p>`, [["no", "Άκυρο"], ["yes", "Διαγραφή", "primary"]]) !== "yes") return;
    await api(`/api/templates/${t.id}`, { method: "DELETE" }); await loadTemplates(); location.hash = "#/templates";
  };
}

async function loadTemplates() {
  const r = await api("/api/templates");
  state.templates = r.templates; state.types = r.types;
}

// ---------------------------------------------------------------- start
$("#btnQr").onclick = async () => {
  const h = state.health || {};
  dialog(`<h3 style="margin-top:0">Άνοιγμα από κινητό</h3><p>Σκανάρετε τον κωδικό με την κάμερα του κινητού. Το κινητό πρέπει να είναι συνδεδεμένο στο <b>ίδιο Wi‑Fi</b> με αυτόν τον υπολογιστή.</p>
    <img class="qr" src="/api/qr.svg" alt="QR"><p style="text-align:center"><code>${esc(h.lan_url || "")}</code></p>
    <p class="small muted">Αν δεν ανοίγει, επιτρέψτε τη θύρα στο τείχος προστασίας των Windows (δείτε README).</p>`);
};

(async function init() {
  try {
    state.health = await api("/api/health");
    $("#btnQr").hidden = !state.health.lan;
    if (!state.health.ok) {
      const b = $("#banner"); b.hidden = false;
      b.textContent = state.health.error || `Λείπουν γλώσσες του Tesseract: ${state.health.missing.join(", ")} — η αναγνώριση ελληνικών δεν θα δουλέψει σωστά. Δείτε το README.`;
    }
    if (!localStorage.getItem("thr")) state.threshold = state.health.conf_threshold || 85;
  } catch (e) { toast("Ο διακομιστής δεν απαντά", true); }
  await loadTemplates();
  route();
})();
