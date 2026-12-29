"use strict";
// Zany Label Print designer. The server draws the label; this page edits the design
// (a plain object, sizes in millimetres) and lays draggable boxes over the picture.

const $ = (s) => document.querySelector(s);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
  return el;
}

async function api(path, body, method) {
  const res = await fetch(path, {
    method: method || (body ? "POST" : "GET"),
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.error || `Request failed (${res.status})`);
  return json;
}

let toastTimer;
function toast(msg, isError) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (isError ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ""), isError ? 6000 : 2500);
}
const fail = (e) => toast(e.message || String(e), true);

// ------------------------------------------------------------------ state
const blank = () => ({ label: { width_mm: 50, height_mm: 30, rotate: 0 }, elements: [] });
let app = null; // server state: config, model, sizes, designs
let design = blank();
let sel = -1;
let scale = 12; // screen pixels per millimetre
let fonts = [];
let bulk = null; // {columns, rows}
let rowIdx = 0;
let dirty = false;
const undoStack = [], redoStack = [];
let lastStatus = null; // last printer status we read
let clip = null; // copied element
const stored = (key, dflt) => { try { return JSON.parse(localStorage.getItem(key)) ?? dflt; } catch { return dflt; } };
const iconUrl = (id, size) => `/api/icon.png?id=${encodeURIComponent(id)}&size=${size}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
let lastChange = { key: null, at: 0 };

const snap = (v) => Math.round(v * 2) / 2;
const W = () => +design.label.width_mm, H = () => +design.label.height_mm;

function change(fn, key) {
  const now = Date.now();
  if (!(key && key === lastChange.key && now - lastChange.at < 900)) {
    undoStack.push(JSON.stringify(design));
    if (undoStack.length > 100) undoStack.shift();
    redoStack.length = 0;
  }
  lastChange = { key, at: now };
  fn();
  dirty = true;
  localStorage.setItem("zlp-draft", JSON.stringify({ design, name: $("#designName").value }));
}

function restore(from, to) {
  if (!from.length) return;
  to.push(JSON.stringify(design));
  design = JSON.parse(from.pop());
  sel = Math.min(sel, design.elements.length - 1);
  lastChange.key = null;
  refresh();
}

function setDesign(d, name) {
  design = { label: { width_mm: 50, height_mm: 30, rotate: 0, ...(d.label || {}) }, elements: d.elements || [] };
  sel = -1;
  undoStack.length = redoStack.length = 0;
  dirty = false;
  if (name !== undefined) $("#designName").value = name;
  refresh();
}

// ------------------------------------------------------------------ preview
let previewTimer, previewSeq = 0;
function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(drawPreview, 120);
}
const rowData = () => (bulk ? { ...bulk.rows[rowIdx], n: rowIdx + 1 } : null);

async function drawPreview() {
  const seq = ++previewSeq;
  try {
    const r = await api("/api/render", { design, data: rowData() });
    if (seq !== previewSeq) return;
    $("#preview").src = r.image;
    $("#counterWrap").hidden = !r.uses_counter;
    showWarnings(r.warnings);
  } catch (e) {
    if (seq === previewSeq) showWarnings([e.message]);
  }
}

function showWarnings(list) {
  const across = design.label.rotate % 180 === 0 ? W() : H();
  const extra = [];
  if (app && across > app.model.head_mm + 4)
    extra.push(`This label is ${across} mm across, but the ${app.model.name} prints at most ${app.model.head_mm} mm. ` +
      `Tick "Feeds sideways" or pick a narrower size.`);
  $("#warnings").textContent = [...extra, ...(list || [])].join("  •  ");
}

// ------------------------------------------------------------------ stage
function layoutStage() {
  const stage = $("#stage");
  stage.style.width = W() * scale + "px";
  stage.style.height = H() * scale + "px";
  const ov = $("#overlays");
  ov.replaceChildren();
  // shade what the print head cannot reach
  if (app) {
    const sideways = design.label.rotate % 180 !== 0;
    const across = sideways ? H() : W();
    const strip = (across - app.model.head_mm) / 2;
    if (strip > 0 && strip <= 2) {
      const s = strip * scale + "px";
      for (const side of sideways ? ["top", "bottom"] : ["left", "right"]) {
        const d = h("div", { class: "noprint", title: "The printer cannot print in this strip" });
        Object.assign(d.style, sideways ? { left: 0, right: 0, height: s } : { top: 0, bottom: 0, width: s });
        d.style[side] = 0;
        ov.append(d);
      }
    }
  }
  design.elements.forEach((el, i) => {
    if (el.type === "border" || el.hidden) return;
    const box = h("div", { class: "ov" + (i === sel ? " sel" : "") + (el.locked ? " locked" : "") }, h("div", { class: "handle" }));
    placeOverlay(box, el);
    box.addEventListener("pointerdown", (ev) => startDrag(ev, i, box));
    ov.append(box);
  });
}

function boxOf(el) {
  const x = +el.x || 0, y = +el.y || 0;
  return { x, y, w: el.w != null ? +el.w : W() - x, h: el.h != null ? +el.h : H() - y };
}

function placeOverlay(box, el) {
  const b = boxOf(el);
  Object.assign(box.style, { left: b.x * scale + "px", top: b.y * scale + "px", width: b.w * scale + "px", height: b.h * scale + "px" });
}

function startDrag(ev, i, box) {
  ev.preventDefault();
  ev.stopPropagation();
  if (sel !== i) { sel = i; refresh(); box = $("#overlays").querySelectorAll(".ov")[overlayIndex(i)]; }
  const el = design.elements[i];
  if (el.locked) return;
  const resizing = ev.target.classList.contains("handle");
  const start = { px: ev.clientX, py: ev.clientY, ...boxOf(el) };
  const others = design.elements.filter((o, j) => j !== i && o.type !== "border" && !o.hidden).map(boxOf);
  const xLines = others.flatMap((b) => [b.x, b.x + b.w / 2, b.x + b.w]), yLines = others.flatMap((b) => [b.y, b.y + b.h / 2, b.y + b.h]);
  let moved = false;
  const move = (e) => {
    const dx = (e.clientX - start.px) / scale, dy = (e.clientY - start.py) / scale;
    if (!moved && Math.abs(dx) + Math.abs(dy) < 0.3) return;
    const apply = () => {
      if (resizing) {
        el.w = Math.max(1, snap(start.w + dx));
        el.h = Math.max(1, snap(start.h + dy));
      } else if (e.altKey) {
        el.x = snap(start.x + dx); el.y = snap(start.y + dy);
        el.w = start.w; el.h = start.h;
        showGuides();
      } else {
        const [x, gx] = snapAxis(start.x + dx, start.w, W(), xLines), [y, gy] = snapAxis(start.y + dy, start.h, H(), yLines);
        el.x = x; el.y = y;
        el.w = start.w; el.h = start.h;
        showGuides(gx, gy);
      }
    };
    if (!moved) { change(apply, null); moved = true; } else { apply(); }
    placeOverlay(box, el);
    syncBoxInputs();
    schedulePreview();
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    showGuides();
    if (moved) localStorage.setItem("zlp-draft", JSON.stringify({ design, name: $("#designName").value }));
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
}
const overlayIndex = (i) => design.elements.slice(0, i).filter((e) => e.type !== "border" && !e.hidden).length;

// Snap a dragged box to the label centre and to the edges and centres of the other elements.
function snapAxis(pos, size, total, lines) {
  const tol = 5 / scale;
  let best = null;
  for (const line of [0, total / 2, total, ...lines])
    for (const off of [0, size / 2, size]) {
      const d = line - (pos + off);
      if (Math.abs(d) < tol && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, line };
    }
  return best ? [Math.round((pos + best.d) * 100) / 100, best.line] : [snap(pos), null];
}
function showGuides(gx, gy) {
  document.querySelectorAll(".guide").forEach((g) => g.remove());
  if (gx != null) $("#overlays").append(h("div", { class: "guide", style: `left:${gx * scale}px;top:0;bottom:0;width:1px` }));
  if (gy != null) $("#overlays").append(h("div", { class: "guide", style: `top:${gy * scale}px;left:0;right:0;height:1px` }));
}

$("#stage").addEventListener("pointerdown", () => { if (sel !== -1) { sel = -1; refresh(); } });

// ------------------------------------------------------------------ layers
const LABELS = { text: "Text", image: "Picture", icon: "Icon", qr: "QR code", barcode: "Barcode", table: "Table", rect: "Box", ellipse: "Circle", line: "Line", border: "Border" };
const iconName = (id) => String(id || "").split(":").pop().replaceAll("_", " ");
function describe(el) {
  if (el.type === "text") return (el.text || "").split("\n")[0].slice(0, 24) || "Text";
  if (el.type === "icon") return "Icon: " + iconName(el.name);
  if (el.type === "table") return "Table: " + ((el.rows || [[]])[0] || []).join(", ").slice(0, 18);
  if (el.type === "qr" || el.type === "barcode") return LABELS[el.type] + ": " + (el.data || "").slice(0, 16);
  return LABELS[el.type] || el.type;
}

function renderLayers() {
  const ul = $("#layers");
  ul.replaceChildren();
  if (!design.elements.length) ul.append(h("li", { class: "hint" }, "Empty label"));
  // top-most element first, like a stack of paper
  for (let i = design.elements.length - 1; i >= 0; i--) {
    const el = design.elements[i];
    const flag = (key, on, off, title) => h("button", { title, class: el[key] ? "on" : "", onclick: (e) => { e.stopPropagation(); change(() => { if (el[key]) delete el[key]; else el[key] = true; }); refresh(); } }, el[key] ? on : off);
    ul.append(h("li", { class: (i === sel ? "sel" : "") + (el.hidden ? " off" : ""), onclick: () => { sel = i; refresh(); } },
      h("span", {}, describe(el)),
      flag("hidden", "◌", "👁", el.hidden ? "Hidden: click to show (hidden things do not print)" : "Hide"),
      flag("locked", "🔒", "🔓", el.locked ? "Locked: click to unlock" : "Lock in place"),
      h("button", { title: "Delete", onclick: (e) => { e.stopPropagation(); removeElement(i); } }, "✕")));
  }
}

function removeElement(i) {
  change(() => design.elements.splice(i, 1));
  sel = -1;
  refresh();
}

// ------------------------------------------------------------------ properties
function numInput(el, key, opts = {}) {
  const input = h("input", { type: "number", step: opts.step || 0.5, min: opts.min, max: opts.max, "data-key": key });
  input.value = el[key] ?? opts.fallback ?? "";
  input.addEventListener("input", () => {
    if (input.value === "") return;
    change(() => (el[key] = +input.value), "p:" + key);
    layoutStage(); schedulePreview();
  });
  return input;
}
function textInput(el, key, multiline) {
  const input = multiline ? h("textarea", { rows: 3 }) : h("input", { type: "text" });
  input.value = el[key] ?? "";
  input.addEventListener("input", () => {
    change(() => (el[key] = input.value), "p:" + key);
    renderLayers(); schedulePreview();
  });
  return input;
}
function check(el, key, label, dflt = false) {
  const input = h("input", { type: "checkbox" });
  input.checked = el[key] ?? dflt;
  input.addEventListener("change", () => { change(() => (el[key] = input.checked)); refresh(); });
  return h("label", {}, input, label);
}
function select(el, key, options, dflt) {
  const s = h("select", {}, options.map((o) => h("option", { value: Array.isArray(o) ? o[0] : o }, Array.isArray(o) ? o[1] : o)));
  s.value = el[key] ?? dflt;
  s.addEventListener("change", () => {
    change(() => (el[key] = /^-?\d+$/.test(s.value) ? +s.value : s.value));
    refresh();
  });
  return s;
}
function seg(el, key, options, dflt) {
  return h("div", { class: "seg" }, options.map(([value, label]) =>
    h("button", { type: "button", class: (el[key] ?? dflt) === value ? "on" : "", onclick: () => { change(() => (el[key] = value)); refresh(); } }, label)));
}
function range(el, key, min, max, step, dflt) {
  const input = h("input", { type: "range", min, max, step });
  input.value = el[key] ?? dflt;
  input.addEventListener("input", () => { change(() => (el[key] = +input.value), "p:" + key); schedulePreview(); });
  return input;
}
const field = (label, ...controls) => [h("label", {}, label), ...controls];

function syncBoxInputs() {
  const el = design.elements[sel];
  if (!el) return;
  const b = boxOf(el);
  for (const key of ["x", "y", "w", "h"]) {
    const input = $(`#props input[data-key="${key}"]`);
    if (input && document.activeElement !== input) input.value = b[key];
  }
}

function renderProps() {
  const root = $("#props");
  const el = design.elements[sel];
  root.replaceChildren();
  if (!el) {
    $("#propsTitle").textContent = "Nothing selected";
    root.append(h("p", { class: "hint" }, "Click something on the label, or add an element from the left."),
      h("p", { class: "hint" }, "Drag to move (it snaps to the centre and to other things; hold Alt to move freely). Drag the corner square to resize."),
      h("p", { class: "hint" }, "Arrow keys nudge · Delete removes · Ctrl+Z undo · Ctrl+C / Ctrl+V copy · Ctrl+D duplicate · paste or drop a picture straight onto the label."));
    return;
  }
  $("#propsTitle").textContent = LABELS[el.type] || el.type;
  const t = el.type;

  if (t === "text") {
    root.append(...field("Text", textInput(el, "text", true)));
    const insert = (code) => () => { change(() => (el.text = (el.text || "") + code)); refresh(); };
    const smart = [["Today", "{{date}}", "Today's date, filled in when you print"], ["+7 days", "{{date+7d}}", "A date 7 days from the print day. Change the 7, or use w, m, y: {{date+3m}}"],
      ["Day Mon", "{{date:DD MMM}}", "Date written your way: DD MM MMM MMMM YYYY dddd"], ["Time", "{{time}}", "The time when you print"], ["Counter", "{{counter:3}}", "A number that goes up with every label: 001, 002…"]];
    root.append(h("div", { class: "chips" }, h("small", {}, "Insert:"),
      smart.map(([label, code, title]) => h("button", { type: "button", title, onclick: insert(code) }, label)),
      bulk ? bulk.columns.map((c) => h("button", { type: "button", class: "col", title: "Insert this column from your list", onclick: insert(`{{${c}}}`) }, c)) : null));
    root.append(...field("Font", select(el, "font", [["", "(default)"], ...fonts], "")));
    const auto = el.size === "auto" || el.size == null;
    const autoBox = h("input", { type: "checkbox" });
    autoBox.checked = auto;
    autoBox.addEventListener("change", () => { change(() => (el.size = autoBox.checked ? "auto" : 14)); refresh(); });
    root.append(...field("Size", h("div", { class: "checks" }, h("label", {}, autoBox, "Fit to box"),
      auto ? null : h("span", {}, numInput(el, "size", { step: 1, min: 4, max: 200 }), " pt"))));
    root.append(h("div", { class: "checks" }, check(el, "bold", "Bold"), check(el, "italic", "Italic"),
      check(el, "invert", "White on black"), check(el, "wrap", "Wrap lines", true)));
    root.append(...field("Align", seg(el, "align", [["left", "Left"], ["center", "Centre"], ["right", "Right"]], "center")));
    root.append(...field("Vertical", seg(el, "valign", [["top", "Top"], ["middle", "Middle"], ["bottom", "Bottom"]], "middle")));
  }
  if (t === "image") {
    root.append(h("div", { class: "actions" }, h("button", { type: "button", onclick: () => pickImage((src) => { change(() => (el.src = src)); refresh(); }) }, "Choose another picture…")));
    root.append(...field("Fit", select(el, "fit", [["contain", "Show all of it"], ["cover", "Fill the box (crop)"], ["stretch", "Stretch"]], "contain")));
    root.append(...field("Convert to black & white", select(el, "mode", [["dither", "Fine dots (photos)"], ["halftone", "Even dots (newspaper look)"], ["threshold", "Solid (logos, drawings)"]], "dither")));
    if (el.mode === "threshold") root.append(...field("Black/white cut-off", range(el, "threshold", 20, 235, 1, 128)));
    root.append(...field("Brightness", range(el, "brightness", 0.4, 2, 0.05, 1)));
    root.append(...field("Contrast", range(el, "contrast", 0.4, 2.5, 0.05, 1)));
    root.append(h("div", { class: "checks" }, check(el, "invert", "Negative")));
  }
  if (t === "icon") {
    root.append(h("button", { type: "button", class: "iconbtn", onclick: () => pickIcon((name) => { change(() => (el.name = name)); refresh(); }) },
      h("img", { src: iconUrl(el.name, 56), alt: "" }), iconName(el.name), h("span", { class: "spacer" }), "Change…"));
  }
  if (t === "qr") {
    root.append(h("div", { class: "actions" }, h("button", { type: "button", onclick: () => qrHelper((data) => { change(() => (el.data = data)); refresh(); }) }, "Wi-Fi, contact, phone, email…")));
    root.append(...field("What the code says (text or web address)", textInput(el, "data", true)));
    root.append(...field("Damage tolerance", select(el, "error", [["l", "Low (smallest code)"], ["m", "Medium"], ["q", "High"], ["h", "Highest"]], "m")));
  }
  if (t === "barcode") {
    root.append(...field("Barcode value", textInput(el, "data")));
    root.append(...field("Type", select(el, "symbology", [["code128", "Code 128 (anything)"], ["code39", "Code 39"], ["ean13", "EAN-13 (12 digits)"], ["ean8", "EAN-8 (7 digits)"], ["upca", "UPC-A (11 digits)"], ["itf", "ITF (digits)"]], "code128")));
    root.append(h("div", { class: "checks" }, check(el, "show_text", "Show the value underneath", true)));
  }
  if (t === "table") {
    const ta = h("textarea", { rows: 6, spellcheck: "false" });
    ta.value = (el.rows || []).map((r) => r.join(" | ")).join("\n");
    ta.addEventListener("input", () => {
      change(() => (el.rows = ta.value.split("\n").filter((l) => l.trim()).map((l) => l.split(/\s*\|\s*|\t/))), "p:rows");
      renderLayers(); schedulePreview();
    });
    root.append(...field("Rows: one per line, cells separated by |", ta));
    root.append(h("div", { class: "checks" }, check(el, "header", "First row is a heading", true), check(el, "bold_first_column", "Bold first column", true)));
    root.append(...field("Lines", select(el, "grid", [["rows", "Between rows"], ["all", "Full grid"], ["outer", "Outline only"], ["none", "None"]], "rows")));
    root.append(...field("Font", select(el, "font", [["", "(default)"], ...fonts], "")));
  }
  if (t === "rect" || t === "ellipse" || t === "line" || t === "border") {
    if (t === "border") {
      root.append(h("button", { type: "button", class: "iconbtn borderbtn", onclick: () => pickBorder((style, extra) => { change(() => Object.assign(el, { style }, extra || {})); refresh(); }) },
        h("img", { src: `/api/border/${encodeURIComponent(el.style || "line_rounded")}.png`, alt: "" }), h("span", { class: "spacer" }), "Change style…"));
      if (el.style === "icon") {
        root.append(h("button", { type: "button", class: "iconbtn", onclick: () => pickIcon((id) => { change(() => (el.icon = id)); refresh(); }) },
          h("img", { src: iconUrl(el.icon || "material:star", 56), alt: "" }), iconName(el.icon || "material:star"), h("span", { class: "spacer" }), "Change icon…"));
        root.append(...field("Shape the icons follow", select(el, "path", borderPaths.map((p) => [p.id, p.name]), "rectangle")));
        root.append(h("div", { class: "row" },
          h("div", {}, h("label", {}, "Icon size (mm, empty = auto)"), numInput(el, "icon_size", { min: 1.5, max: 15, step: 0.5 })),
          h("div", {}, h("label", {}, "Space between"), range(el, "gap", 0, 2, 0.05, 0.25))));
        root.append(h("div", { class: "checks" }, check(el, "line", "Thin line inside the icons")));
      }
      root.append(...field("Distance from edge (mm)", numInput(el, "margin", { min: 0, max: 10, fallback: 1 })));
    }
    if (t === "line") root.append(...field("Direction", select(el, "direction", [["horizontal", "Horizontal"], ["vertical", "Vertical"], ["down", "Diagonal ╲"], ["up", "Diagonal ╱"]], "horizontal")));
    root.append(...field("Line thickness (mm)", numInput(el, "line_width", { step: 0.1, min: 0.1, max: 5, fallback: t === "border" ? 0.5 : 0.4 })));
    if (t === "rect") root.append(...field("Corner rounding (mm)", numInput(el, "radius", { min: 0, max: 20, fallback: 0 })));
    if (t === "rect" || t === "ellipse") root.append(h("div", { class: "checks" }, check(el, "fill", "Filled black")));
  }

  if (t !== "border") {
    const b = boxOf(el);
    for (const k of ["x", "y", "w", "h"]) if (el[k] == null) el[k] = b[k];
    const adv = h("details", { class: "adv" }, h("summary", {}, "Advanced: exact position, size, turn"),
      h("label", {}, "Position and size (mm): left, top, width, height"),
      h("div", { class: "row4" }, numInput(el, "x"), numInput(el, "y"), numInput(el, "w", { min: 1 }), numInput(el, "h", { min: 1 })),
      t !== "line" ? field("Turn", select(el, "rotate", [[0, "Upright"], [90, "90° clockwise"], [180, "Upside down"], [270, "90° anticlockwise"]], 0)) : null,
      h("div", { class: "actions" },
        h("button", { type: "button", title: "Make it as wide as the label", onclick: () => { change(() => { el.x = 1.5; el.w = W() - 3; }); refresh(); } }, "Full width"),
        h("button", { type: "button", title: "Make it fill the label", onclick: () => { change(() => { el.x = 1.5; el.y = 1.5; el.w = W() - 3; el.h = H() - 3; }); refresh(); } }, "Fill label")));
    adv.open = stored("zlp-adv", false);
    adv.addEventListener("toggle", () => localStorage.setItem("zlp-adv", JSON.stringify(adv.open)));
    root.append(adv);
  }

  const i = sel;
  root.append(h("div", { class: "actions" },
    h("button", { type: "button", onclick: () => { change(() => design.elements.splice(i + 1, 0, { ...JSON.parse(JSON.stringify(el)), x: (el.x || 0) + 2, y: (el.y || 0) + 2 })); sel = i + 1; refresh(); } }, "Duplicate"),
    t !== "border" && h("button", { type: "button", onclick: () => { change(() => { const b = boxOf(el); el.x = snap((W() - b.w) / 2); }); refresh(); } }, "Centre ↔"),
    t !== "border" && h("button", { type: "button", onclick: () => { change(() => { const b = boxOf(el); el.y = snap((H() - b.h) / 2); }); refresh(); } }, "Centre ↕"),
    h("button", { type: "button", disabled: i >= design.elements.length - 1, onclick: () => moveLayer(i, 1) }, "Forward"),
    h("button", { type: "button", disabled: i <= 0, onclick: () => moveLayer(i, -1) }, "Back"),
    h("button", { type: "button", class: "danger", onclick: () => removeElement(i) }, "Delete")));
}

function moveLayer(i, by) {
  change(() => { const [el] = design.elements.splice(i, 1); design.elements.splice(i + by, 0, el); });
  sel = i + by;
  refresh();
}

function refresh() {
  $("#labelW").value = W();
  $("#labelH").value = H();
  $("#labelRotate").checked = design.label.rotate % 180 !== 0;
  const match = app && app.label_sizes.findIndex((s) => s.width_mm === W() && s.height_mm === H() && (s.rotate || 0) === (design.label.rotate || 0));
  $("#sizeSelect").value = match >= 0 ? match : "custom";
  $("#btnPrint").textContent = bulk ? "Print this one" : "Print label";
  renderLayers();
  renderProps();
  layoutStage();
  schedulePreview();
}

// ------------------------------------------------------------------ dialogs
function dialog(title, build, cls) {
  const dlg = $("#dlg"), body = $("#dlgBody");
  const close = () => dlg.close();
  dlg.className = cls || "";
  body.replaceChildren(h("h2", {}, title), ...[build(close)].flat());
  if (!dlg.open) dlg.showModal();
  return close;
}
const dlgActions = (...buttons) => h("div", { class: "dlg-actions" }, buttons);

function loadImageFile(file, done) {
  const img = new Image();
  img.onload = () => {
    // keep saved designs small: labels never need more than about 1000 dots
    const k = Math.min(1, 1000 / Math.max(img.width, img.height));
    const c = h("canvas", { width: Math.round(img.width * k), height: Math.round(img.height * k) });
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(img, 0, 0, c.width, c.height);
    URL.revokeObjectURL(img.src);
    done(c.toDataURL("image/png"), img.width / img.height);
  };
  img.onerror = () => toast("That file is not a picture this app can read", true);
  img.src = URL.createObjectURL(file);
}

function pickImage(done) {
  const input = $("#imageFile");
  input.value = "";
  input.onchange = () => { if (input.files[0]) loadImageFile(input.files[0], done); };
  input.click();
}

function addImage(src, ratio) {
  const w = W(), ht = H();
  let bw = w * 0.7, bh = bw / ratio;
  if (bh > ht * 0.8) { bh = ht * 0.8; bw = bh * ratio; }
  change(() => design.elements.push({ type: "image", src, x: snap((w - bw) / 2), y: snap((ht - bh) / 2), w: snap(bw), h: snap(bh), fit: "contain", mode: "dither" }));
  sel = design.elements.length - 1;
  refresh();
}

const chip = (label, on, onclick, title) => h("button", { type: "button", class: "chip" + (on ? " on" : ""), onclick, title }, label);

// Icon picker: search by word, narrow by collection or topic, keep favourites and recent picks.
function pickIcon(done) {
  let timer, set = "", category = "", view = "all", meta = null, seq = 0;
  const favs = () => stored("zlp-icon-favs", []);
  const grid = h("div", { class: "icon-grid" });
  const count = h("span", { class: "hint" });
  const bar = h("div", { class: "chips" });
  const cats = h("select", {}, h("option", { value: "" }, "All topics"));
  const search = h("input", { type: "search", placeholder: "Search 12,000 icons: fridge, cable, fragile, basil, Solanum, pipette…", style: "flex:1" });
  const choose = (id) => {
    localStorage.setItem("zlp-icon-recent", JSON.stringify([id, ...stored("zlp-icon-recent", []).filter((x) => x !== id)].slice(0, 48)));
    close();
    done(id);
  };
  const cell = (id, sci) => {
    const star = h("i", { class: "star" + (favs().includes(id) ? " on" : ""), title: "Favourite", onclick: (e) => {
      e.stopPropagation();
      const list = favs();
      localStorage.setItem("zlp-icon-favs", JSON.stringify(list.includes(id) ? list.filter((x) => x !== id) : [id, ...list]));
      star.classList.toggle("on");
    } }, "★");
    return h("button", { type: "button", title: sci ? `${iconName(id)} (${sci})` : id, onclick: () => choose(id) }, star,
      h("img", { src: iconUrl(id, 48), loading: "lazy", alt: "" }), h("span", {}, iconName(id)), sci ? h("em", {}, sci) : null);
  };
  const drawBar = () => bar.replaceChildren(
    chip("All", view === "all" && !set, () => { view = "all"; set = ""; load(); }),
    chip("★ Favourites", view === "favs", () => { view = "favs"; load(); }),
    chip("Recent", view === "recent", () => { view = "recent"; load(); }),
    h("span", { class: "sep" }),
    ...(meta ? meta.sets.map((s) => chip(s.label, view === "all" && set === s.id, () => { view = "all"; set = s.id; load(); }, `${s.count} icons`)) : []));
  const load = async () => {
    const mine = ++seq;
    drawBar();
    if (view !== "all") {
      const ids = view === "favs" ? favs() : stored("zlp-icon-recent", []);
      count.textContent = ids.length ? plural(ids.length, "icon") : view === "favs" ? "No favourites yet: click the star on any icon." : "Icons you use will show up here.";
      return grid.replaceChildren(...ids.map((id) => cell(id)));
    }
    const q = search.value.trim();
    const r = await api(`/api/icons?q=${encodeURIComponent(q)}&set=${set}&category=${encodeURIComponent(category)}`);
    if (mine !== seq) return;
    if (!meta) {
      meta = r;
      cats.append(...r.categories.map((c) => h("option", { value: c.name }, `${c.name} (${c.count})`)));
      drawBar();
    }
    count.textContent = r.icons.length ? (q || set || category ? `${r.icons.length}${r.icons.length >= 300 ? "+" : ""} found` : `${r.total.toLocaleString()} icons. Type a word, or pick a topic.`) : "Nothing found. Try another word, or fewer words.";
    grid.replaceChildren(...r.icons.map((i) => cell(i.id, i.scientific)));
  };
  search.addEventListener("input", () => { view = "all"; clearTimeout(timer); timer = setTimeout(() => load().catch(fail), 160); });
  cats.addEventListener("change", () => { category = cats.value; view = "all"; load().catch(fail); });
  const close = dialog("Choose an icon", () => [h("div", { class: "pickbar" }, search, cats), bar, count, grid, dlgActions(h("button", {}, "Cancel"))], "wide");
  load().catch(fail);
  search.focus();
}

// Border picker: every frame as a little picture.
let borderPaths = [{ id: "rectangle", name: "Rectangle" }];
function pickBorder(done, simple) {
  let category = "", group = "", timer, meta = null;
  const groups = h("div", { class: "chips sub" });
  const grid = h("div", { class: "border-grid" });
  const bar = h("div", { class: "chips" });
  const count = h("span", { class: "hint" });
  const search = h("input", { type: "search", placeholder: "Search 700 borders: double, hearts, ticket, heart shadow, header two columns…", style: "flex:1" });
  const load = async () => {
    const r = await api(`/api/borders?q=${encodeURIComponent(search.value.trim())}&category=${encodeURIComponent(category)}&group=${encodeURIComponent(group)}`);
    meta = meta || r;
    borderPaths = r.paths;
    bar.replaceChildren(chip("All", !category, () => { category = ""; group = ""; load(); }), ...meta.categories.map((c) => chip(`${c.name} ${c.count}`, category === c.name, () => { category = c.name; group = ""; load(); })));
    const cat = meta.categories.find((c) => c.name === category);
    groups.replaceChildren(...(cat && cat.groups.length ? [chip("All " + cat.name.toLowerCase(), !group, () => { group = ""; load(); }), ...cat.groups.map((g) => chip(g, group === g, () => { group = g; load(); }))] : []));
    count.textContent = r.borders.length ? `${r.borders.length} of ${r.total} borders` : "Nothing found. Try another word.";
    grid.replaceChildren(...r.borders.map((b) => h("button", { type: "button", title: b.name, onclick: () => { close(); done(b.id); } },
      h("img", { src: `/api/border/${b.id}.png`, loading: "lazy", alt: "" }), h("span", {}, b.name))));
  };
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => load().catch(fail), 160); });
  const own = simple ? null : h("button", { type: "button", class: "primary", title: "Repeat any of the 12,000 icons around the label, along a shape you choose", onclick: () => pickIcon((icon) => done("icon", { icon, path: "rectangle" })) }, "★ Make a border from any icon…");
  const close = dialog("Choose a border", () => [h("div", { class: "pickbar" }, search, own), bar, groups, count, grid, dlgActions(h("button", {}, "Cancel"))], "wide");
  load().catch(fail);
  search.focus();
}

// QR helper: builds the text that phones understand for Wi-Fi, contacts and so on.
function qrHelper(done) {
  const kinds = {
    wifi: ["Wi-Fi network (scan to join)", [["ssid", "Network name"], ["pass", "Password"], ["sec", "Security", ["WPA", "WEP", "nopass"]]]],
    url: ["Web address", [["url", "Address", null, "https://"]]],
    phone: ["Phone number", [["tel", "Number"]]],
    sms: ["Text message", [["tel", "Number"], ["body", "Message"]]],
    email: ["Email", [["to", "To"], ["subject", "Subject"]]],
    contact: ["Contact card", [["name", "Name"], ["tel", "Phone"], ["mail", "Email"], ["org", "Company"]]],
    geo: ["Map location", [["lat", "Latitude"], ["lon", "Longitude"]]],
  };
  const kind = h("select", {}, Object.entries(kinds).map(([k, v]) => h("option", { value: k }, v[0])));
  const form = h("div", { class: "dlg-form" });
  let inputs = {};
  const draw = () => {
    inputs = {};
    form.replaceChildren(...kinds[kind.value][1].flatMap(([key, label, options, value]) => {
      inputs[key] = options ? h("select", {}, options.map((o) => h("option", {}, o))) : h("input", { type: "text", value: value || "" });
      return [h("label", {}, label), inputs[key]];
    }));
  };
  const esc = (v) => v.replace(/([\\;,:"])/g, "\\$1");
  const build = () => {
    const v = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value.trim()]));
    switch (kind.value) {
      case "wifi": return v.ssid && `WIFI:T:${v.sec};S:${esc(v.ssid)};${v.sec === "nopass" ? "" : `P:${esc(v.pass)};`};`;
      case "url": return v.url.length > 8 && v.url;
      case "phone": return v.tel && `tel:${v.tel.replace(/[^+\d]/g, "")}`;
      case "sms": return v.tel && `SMSTO:${v.tel.replace(/[^+\d]/g, "")}:${v.body}`;
      case "email": return v.to && `mailto:${v.to}${v.subject ? "?subject=" + encodeURIComponent(v.subject) : ""}`;
      case "contact": return v.name && `MECARD:N:${esc(v.name)};${v.tel ? `TEL:${esc(v.tel)};` : ""}${v.mail ? `EMAIL:${esc(v.mail)};` : ""}${v.org ? `ORG:${esc(v.org)};` : ""};`;
      case "geo": return v.lat && v.lon && `geo:${v.lat},${v.lon}`;
    }
  };
  kind.addEventListener("change", draw);
  draw();
  dialog("QR code helper", (close) => [
    h("p", { class: "hint" }, "Pick what the code should do when someone scans it with a phone camera."),
    kind, form,
    dlgActions(h("button", {}, "Cancel"), h("button", { type: "button", class: "primary", onclick: () => {
      const data = build();
      if (!data) return toast("Fill in the first field", true);
      close(); done(data);
    } }, "Use this")),
  ]);
}

// Enter in a one-line field must not close the dialog
$("#dlg").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") e.preventDefault(); });

// ------------------------------------------------------------------ adding
function addElement(type) {
  const w = W(), ht = H();
  const centred = (bw, bh) => ({ x: snap((w - bw) / 2), y: snap((ht - bh) / 2), w: snap(bw), h: snap(bh) });
  const push = (el, atBottom) => {
    // do not hide a new element exactly on top of an existing one
    while (!atBottom && design.elements.some((e) => e.x === el.x && e.y === el.y && e.type === el.type)) { el.x += 2; el.y += 2; }
    change(() => (atBottom ? design.elements.unshift(el) : design.elements.push(el)));
    sel = atBottom ? 0 : design.elements.length - 1;
    refresh();
  };
  const sq = Math.min(w, ht) * 0.6;
  if (type === "text") push({ type, text: "Text", ...centred(w * 0.8, ht * 0.4), size: "auto", bold: true, align: "center", valign: "middle" });
  else if (type === "image") pickImage(addImage);
  else if (type === "table") push({ type, rows: [["Item", "Value"], ["First", "1"], ["Second", "2"]], header: true, grid: "rows", ...centred(w * 0.85, ht * 0.75) });
  else if (type === "icon") pickIcon((name) => push({ type, name, ...centred(sq, sq) }));
  else if (type === "qr") push({ type, data: "https://example.com", ...centred(sq * 1.2, sq * 1.2) });
  else if (type === "barcode") push({ type, data: "12345678", symbology: "code128", show_text: true, ...centred(w * 0.85, ht * 0.45) });
  else if (type === "rect") push({ type, ...centred(w * 0.6, ht * 0.5), line_width: 0.4, radius: 1 });
  else if (type === "ellipse") push({ type, ...centred(sq, sq), line_width: 0.4 });
  else if (type === "line") push({ type, ...centred(w * 0.8, 2), direction: "horizontal", line_width: 0.4 });
  else if (type === "border") pickBorder((style, extra) => push({ type, style, ...(extra || {}), margin: 1.5, line_width: 0.5 }, true));
}
document.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => addElement(b.dataset.add)));

// ------------------------------------------------------------------ label size
$("#sizeSelect").addEventListener("change", (e) => {
  const s = app.label_sizes[+e.target.value];
  if (s) { change(() => Object.assign(design.label, { width_mm: s.width_mm, height_mm: s.height_mm, rotate: s.rotate || 0 })); refresh(); }
});
for (const [id, key] of [["#labelW", "width_mm"], ["#labelH", "height_mm"]])
  $(id).addEventListener("change", (e) => {
    const v = Math.max(4, Math.min(400, +e.target.value || 0));
    change(() => (design.label[key] = v));
    refresh();
  });
$("#labelRotate").addEventListener("change", (e) => { change(() => (design.label.rotate = e.target.checked ? 90 : 0)); refresh(); });
$("#showDots").checked = stored("zlp-dots", false);
$("#preview").classList.toggle("dots", $("#showDots").checked);
$("#showDots").addEventListener("change", (e) => { $("#preview").classList.toggle("dots", e.target.checked); localStorage.setItem("zlp-dots", JSON.stringify(e.target.checked)); });
$("#zoom").addEventListener("input", (e) => { scale = +e.target.value; layoutStage(); });

// ------------------------------------------------------------------ files
$("#btnNew").addEventListener("click", () => {
  if (dirty && !confirm("Start a new label? Unsaved changes will be lost.")) return;
  setDesign(blank(), "");
});

$("#btnSave").addEventListener("click", async () => {
  const name = $("#designName").value.trim();
  if (!name) { $("#designName").focus(); return toast("Type a name for this label first", true); }
  try {
    const r = await api("/api/designs", { name, design });
    app.designs = r.designs;
    dirty = false;
    toast(`Saved "${r.name}"`);
  } catch (e) { fail(e); }
});

$("#btnOpen").addEventListener("click", async () => {
  const lists = await api("/api/designs").catch(fail);
  if (!lists) return;
  const open = async (name, isTemplate, close) => {
    if (dirty && !confirm("Open another label? Unsaved changes will be lost.")) return;
    try {
      const r = await api("/api/designs/" + encodeURIComponent(name));
      setDesign(r.design, isTemplate ? "" : name);
      close();
    } catch (e) { fail(e); }
  };
  const fileInput = h("input", { type: "file", accept: ".json", hidden: true });
  dialog("Open a label", (close) => {
    fileInput.addEventListener("change", async () => {
      try { setDesign(JSON.parse(await fileInput.files[0].text()), fileInput.files[0].name.replace(/\.json$/i, "")); close(); }
      catch { toast("That file is not a label design", true); }
    });
    const card = (name, isTemplate) => h("div", { class: "tcard", "data-name": name.toLowerCase(), title: name, onclick: () => open(name, isTemplate, close) },
      h("img", { src: `/api/design-thumb/${encodeURIComponent(name)}.png`, loading: "lazy", alt: "" }), h("span", {}, name),
      isTemplate ? null : h("button", { type: "button", class: "danger", title: "Delete this saved label", onclick: async (e) => {
        e.stopPropagation();
        if (!confirm(`Delete "${name}"?`)) return;
        await api("/api/designs/" + encodeURIComponent(name), null, "DELETE").catch(fail);
        e.target.closest(".tcard").remove();
      } }, "✕"));
    const search = h("input", { type: "search", placeholder: "Search labels and templates…", style: "flex:1" });
    const body = h("div", { class: "gallery-scroll" },
      h("h3", {}, "My labels"),
      h("div", { class: "gallery" }, lists.designs.length ? lists.designs.map((n) => card(n, false)) : h("p", { class: "hint" }, "Nothing saved yet. Press Save to keep a label here.")),
      h("h3", {}, `Templates (${lists.templates.length})`),
      h("div", { class: "gallery" }, lists.templates.map((n) => card(n, true))));
    search.addEventListener("input", () => body.querySelectorAll(".tcard").forEach((c) => (c.hidden = !search.value.toLowerCase().split(/\s+/).every((w) => c.dataset.name.includes(w)))));
    setTimeout(() => search.focus());
    return [
      h("div", { class: "pickbar" }, search), body, fileInput,
      dlgActions(
        h("button", { type: "button", onclick: () => fileInput.click() }, "Import file…"),
        h("button", { type: "button", onclick: () => download(URL.createObjectURL(new Blob([JSON.stringify(design, null, 1)], { type: "application/json" })), "json") }, "Export current…"),
        h("span", { class: "spacer" }), h("button", {}, "Close")),
    ];
  }, "wide");
});

function download(href, ext) {
  h("a", { href, download: ($("#designName").value.trim() || "label") + "." + ext }).click();
}

// ------------------------------------------------------------------ quick label
// The simple way in: type the words, pick a look, done. Everything stays editable afterwards.
function quickDesign(q) {
  const w = W(), ht = H(), m = q.border ? 3.5 : 1.5;
  const els = [];
  if (q.border) els.push({ type: "border", style: q.border, margin: 1.5, line_width: 0.5 });
  let x = m, y = m, bw = w - 2 * m, bh = ht - 2 * m;
  if (q.layout === "icon-left" && q.icon) {
    const side = snap(Math.min(bh, bw * 0.34));
    els.push({ type: "icon", name: q.icon, x, y: snap((ht - side) / 2), w: side, h: side });
    x += side + 1.5; bw -= side + 1.5;
  } else if (q.layout === "icon-top" && q.icon) {
    const side = snap(bh * 0.46);
    els.push({ type: "icon", name: q.icon, x: snap((w - side) / 2), y, w: side, h: side });
    y += side + 0.5; bh -= side + 0.5;
  } else if (q.layout === "qr-right" && q.qr) {
    const side = snap(Math.min(bh, bw * 0.42));
    els.push({ type: "qr", data: q.qr, x: w - m - side, y: snap((ht - side) / 2), w: side, h: side });
    bw -= side + 1.5;
  }
  const align = q.layout === "icon-left" || q.layout === "qr-right" ? "left" : "center";
  const lines = (q.text || "").split("\n").filter((l) => l.trim());
  if (lines.length > 1 && q.title) {
    const top = snap(bh * 0.52);
    els.push({ type: "text", text: lines[0], x, y, w: bw, h: top, size: "auto", bold: true, align, valign: "middle", wrap: false });
    els.push({ type: "text", text: lines.slice(1).join("\n"), x, y: y + top, w: bw, h: bh - top, size: "auto", align, valign: "middle", wrap: false });
  } else {
    els.push({ type: "text", text: lines.join("\n") || "Text", x, y, w: bw, h: bh, size: "auto", bold: true, align, valign: "middle" });
  }
  return { label: { ...design.label }, elements: els };
}

$("#btnQuick").addEventListener("click", () => {
  const q = stored("zlp-quick", { text: "", layout: "text", icon: "label:fragile_glass", border: "line_rounded", qr: "https://", title: true });
  const text = h("textarea", { rows: 3, placeholder: "What should the label say?\nA second line becomes smaller text." });
  text.value = q.text;
  const img = h("img", { class: "quick-preview", alt: "Preview" });
  const options = h("div", {});
  let timer, seq = 0;
  const update = () => {
    q.text = text.value;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++seq;
      const r = await api("/api/render", { design: quickDesign(q), data: null }).catch(() => null);
      if (r && mine === seq) img.src = r.image;
    }, 120);
  };
  const layouts = [["text", "Words only"], ["icon-left", "Icon at the left"], ["icon-top", "Icon on top"], ["qr-right", "QR code at the right"]];
  const draw = () => {
    const qrIn = h("input", { type: "text", value: q.qr, style: "width:100%", oninput: (e) => { q.qr = e.target.value; update(); } });
    options.replaceChildren(...[
      h("label", {}, "Layout"),
      h("div", { class: "chips" }, layouts.map(([id, label]) => chip(label, q.layout === id, () => { q.layout = id; draw(); }))),
      q.layout.startsWith("icon") ? h("button", { type: "button", class: "iconbtn", onclick: () => pickIcon((id) => { q.icon = id; reopen(); }) },
        h("img", { src: iconUrl(q.icon, 56), alt: "" }), iconName(q.icon), h("span", { class: "spacer" }), "Change icon…") : null,
      q.layout === "qr-right" ? h("div", {}, h("label", {}, "The QR code opens"), qrIn,
        h("button", { type: "button", style: "margin-top:6px", onclick: () => qrHelper((data) => { q.qr = data; reopen(); }) }, "Wi-Fi, contact, phone…")) : null,
      h("label", {}, "Border"),
      h("div", { class: "chips" },
        chip("None", !q.border, () => { q.border = ""; draw(); }),
        ...["line_rounded", "double_rounded", "thick_thin_rounded", "dashed_rounded", "corner_brackets", "header_band", "hazard"].map((b) =>
          h("button", { type: "button", class: "chip bchip" + (q.border === b ? " on" : ""), title: b.replaceAll("_", " "), onclick: () => { q.border = b; draw(); } }, h("img", { src: `/api/border/${b}.png`, alt: b }))),
        chip("More…", false, () => pickBorder((b) => { q.border = b; reopen(); }, true))),
      h("div", { class: "checks" }, h("label", {}, h("input", { type: "checkbox", checked: q.title, onchange: (e) => { q.title = e.target.checked; update(); } }), "Make the first line a big title"))].filter(Boolean));
    update();
  };
  const reopen = () => { localStorage.setItem("zlp-quick", JSON.stringify(q)); $("#btnQuick").click(); };
  text.addEventListener("input", update);
  dialog("Quick label", (close) => [
    h("div", { class: "quick" },
      h("div", {}, text, options),
      h("div", { class: "quick-side" }, img, h("p", { class: "hint" }, `${W()} × ${H()} mm. Change the size at the top of the main screen.`))),
    dlgActions(h("button", {}, "Cancel"),
      h("button", { type: "button", title: "Open it in the designer to move things around", onclick: () => use(close, false) }, "Edit in designer"),
      h("button", { type: "button", class: "primary", onclick: () => use(close, true) }, "Print it")),
  ], "wide");
  const use = (close, print) => {
    if (!text.value.trim()) return toast("Type what the label should say", true);
    if (dirty && !confirm("Replace the label you are working on?")) return;
    localStorage.setItem("zlp-quick", JSON.stringify(q));
    const d = quickDesign(q);
    setBulkQuiet();
    setDesign(d, text.value.split("\n")[0].slice(0, 40));
    dirty = true;
    close();
    if (print) startPrint({ copies: +$("#copies").value || 1, data: null });
  };
  draw();
  text.focus();
});
const setBulkQuiet = () => { if (bulk) setBulk(null); };

// ------------------------------------------------------------------ history and export
$("#btnHistory").addEventListener("click", async () => {
  const r = await api("/api/history").catch(fail);
  if (!r) return;
  dialog("Print history", (close) => [
    h("p", { class: "hint" }, r.history.length ? "Everything you printed lately. Print it again, or open it to change it." : "Nothing printed yet. Labels you print will be listed here."),
    h("div", { class: "list tall" }, r.history.map((e) => h("div", { class: "item hist" },
      h("img", { src: `/api/history/${e.id}.png`, alt: "" }),
      h("span", {}, h("b", {}, e.title || "Untitled label"), h("br"), h("small", {}, `${e.time} · ${plural(e.labels, "label")}${e.rows ? ` from ${plural(e.rows, "row")}` : ""}`)),
      h("button", { type: "button", onclick: async () => {
        if (dirty && !confirm("Open this label? Unsaved changes will be lost.")) return;
        const full = await api("/api/history/" + e.id).catch(fail);
        if (!full) return;
        setBulkQuiet();
        setDesign(full.design, full.title || "");
        close();
      } }, "Open"),
      h("button", { type: "button", class: "primary", onclick: () => {
        if (!confirm(`Print ${plural(e.labels, "label")} again?`)) return;
        close();
        runJob(() => api("/api/history/" + e.id, {}));
      } }, "Print again")))),
    dlgActions(r.history.length ? h("button", { type: "button", class: "danger", onclick: async () => { if (confirm("Forget all printed labels?")) { await api("/api/history", null, "DELETE").catch(fail); close(); } } }, "Clear history") : null,
      h("span", { class: "spacer" }), h("button", {}, "Close")),
  ]);
});

$("#btnExport").addEventListener("click", () => {
  const go = async (format, all, close) => {
    try {
      const r = await api("/api/export", { design, format, ...(all ? { rows: bulk.rows } : { data: rowData() }) });
      download(r.data, r.ext);
      toast(r.ext === "pdf" ? `Saved a PDF with ${plural(r.pages, "page")}` : "Saved the picture");
      close();
    } catch (e) { fail(e); }
  };
  dialog("Export", (close) => [
    h("p", { class: "hint" }, "Save the label exactly as it would print, to share it or print it somewhere else."),
    h("div", { class: "dlg-form col" },
      h("button", { type: "button", onclick: () => go("png", false, close) }, "Picture (PNG) of this label"),
      h("button", { type: "button", onclick: () => go("pdf", false, close) }, "PDF of this label, at true size"),
      bulk ? h("button", { type: "button", onclick: () => go("pdf", true, close) }, `PDF of all ${bulk.rows.length} labels in the list, one per page`) : null),
    dlgActions(h("button", {}, "Close")),
  ]);
});

// ------------------------------------------------------------------ bulk
function setBulk(data) {
  bulk = data;
  rowIdx = 0;
  $("#bulkBody").hidden = !bulk;
  $("#btnBulkClear").hidden = !bulk;
  if (bulk) {
    const cc = $("#copiesColumn");
    cc.replaceChildren(h("option", { value: "" }, "(same for all)"), ...bulk.columns.map((c) => h("option", { value: c }, c)));
    cc.value = bulk.columns.find((c) => ["copies", "qty", "quantity", "count"].includes(c.toLowerCase())) || "";
    drawBulkTable();
  }
  refresh();
}

function drawBulkTable() {
  const shown = bulk.rows.slice(0, 300);
  $("#bulkTable").replaceChildren(
    h("thead", {}, h("tr", {}, h("th", {}, "#"), bulk.columns.map((c) => h("th", {}, c)))),
    h("tbody", {}, shown.map((row, i) => h("tr", { class: i === rowIdx ? "cur" : "", onclick: () => gotoRow(i) },
      h("td", {}, String(i + 1)), bulk.columns.map((c) => h("td", {}, row[c] ?? ""))))));
  $("#rowInfo").textContent = `Previewing label ${rowIdx + 1} of ${bulk.rows.length}`;
  $("#btnPrintAll").textContent = `Print all ${bulk.rows.length}`;
}

function gotoRow(i) {
  rowIdx = Math.max(0, Math.min(bulk.rows.length - 1, i));
  drawBulkTable();
  schedulePreview();
}
$("#rowPrev").addEventListener("click", () => gotoRow(rowIdx - 1));
$("#rowNext").addEventListener("click", () => gotoRow(rowIdx + 1));
$("#btnBulkClear").addEventListener("click", () => setBulk(null));

async function loadBulk(body) {
  try {
    const r = await api("/api/bulk/parse", body);
    setBulk(r);
    toast(`${r.rows.length} rows loaded. Use ${r.columns.map((c) => `{{${c}}}`).slice(0, 3).join(", ")} in your label.`);
    return true;
  } catch (e) { fail(e); return false; }
}

$("#btnPaste").addEventListener("click", () => {
  const ta = h("textarea", { rows: 9, placeholder: "name,room\nAda,101\nGrace,102" });
  dialog("Paste a list", (close) => [
    h("p", { class: "hint" }, "Copy rows from Excel or Google Sheets and paste them here. The first row must be the column names."),
    ta,
    dlgActions(h("button", {}, "Cancel"), h("button", { type: "button", class: "primary", onclick: async () => { if (await loadBulk({ text: ta.value })) close(); } }, "Use this list")),
  ]);
  ta.focus();
});

$("#btnFile").addEventListener("click", () => { $("#bulkFile").value = ""; $("#bulkFile").click(); });
$("#bulkFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  if (/\.xlsx$/i.test(file.name)) {
    const reader = new FileReader();
    reader.onload = () => loadBulk({ xlsx: reader.result });
    reader.readAsDataURL(file);
  } else loadBulk({ text: await file.text() });
});

$("#btnSeq").addEventListener("click", () => {
  const f = { prefix: h("input", { type: "text", value: "BOX-", style: "width:110px" }), start: h("input", { type: "number", value: 1 }),
    count: h("input", { type: "number", value: 10, min: 1 }), step: h("input", { type: "number", value: 1 }),
    pad: h("input", { type: "number", value: 3, min: 0, max: 12 }), suffix: h("input", { type: "text", style: "width:110px" }) };
  const lab = (text, input) => h("div", {}, h("label", {}, text), input);
  dialog("Number sequence", (close) => [
    h("p", { class: "hint" }, "Makes a list like BOX-001, BOX-002… Put {{value}} in your label where the number should go."),
    h("div", { class: "dlg-form" }, h("div", { class: "row" }, lab("Before", f.prefix), lab("Start at", f.start), lab("How many", f.count), lab("Step", f.step), lab("Digits", f.pad), lab("After", f.suffix))),
    dlgActions(h("button", {}, "Cancel"), h("button", { type: "button", class: "primary", onclick: async () => {
      const sequence = { prefix: f.prefix.value, suffix: f.suffix.value, start: +f.start.value, count: +f.count.value, step: +f.step.value, pad: +f.pad.value };
      if (await loadBulk({ sequence })) close();
    } }, "Make list")),
  ]);
});

// ------------------------------------------------------------------ printing
let jobTimer = null, jobId = null;
function setJobStatus(text, isError) {
  const s = $("#jobStatus");
  s.textContent = text;
  s.className = isError ? "err" : "";
}

async function runJob(start) {
  if (jobTimer) return toast("A print job is already running", true);
  $("#btnPrint").disabled = $("#btnPrintAll").disabled = true;
  setJobStatus("Connecting to the printer…");
  const finish = () => {
    clearInterval(jobTimer);
    jobTimer = null;
    $("#btnPrint").disabled = $("#btnPrintAll").disabled = false;
    $("#btnCancel").hidden = true;
  };
  try {
    const job = await start();
    jobId = job.id;
    $("#btnCancel").hidden = false;
    jobTimer = setInterval(async () => {
      try {
        const j = await api("/api/jobs/" + jobId);
        if (j.state === "printing") return setJobStatus(j.done ? `Printing ${j.done} of ${j.total}…` : `Sending to the printer… (${plural(j.total, "label")})`);
        finish();
        if (j.state === "done") {
          setJobStatus(`Printed ${plural(j.total, "label")}`);
          refreshPrinter(true);
          api("/api/state").then((st) => { app = st; $("#counter").value = app.config.counter; }).catch(() => {});
        } else setJobStatus(j.error || "Printing stopped", true);
      } catch (e) { finish(); setJobStatus(e.message, true); }
    }, 500);
  } catch (e) { finish(); setJobStatus(e.message, true); }
}
const startPrint = (body) => runJob(() => api("/api/print", { ...body, design, density: +$("#density").value, title: $("#designName").value.trim() }));

$("#btnPrint").addEventListener("click", () => startPrint({ copies: +$("#copies").value || 1, data: rowData() }));
$("#btnPrintAll").addEventListener("click", () => {
  const copies = +$("#copies").value || 1, column = $("#copiesColumn").value;
  const total = bulk.rows.reduce((sum, r) => sum + (column && String(r[column]).trim() !== "" ? Math.max(0, parseInt(r[column]) || 0) : copies), 0);
  const left = lastStatus && lastStatus.label_roll ? lastStatus.label_roll.labels_left : null;
  const short = left != null && left < total ? `\n\nThe roll in the printer only has about ${plural(left, "label")} left, so it will run out part-way.` : "";
  if (!confirm(`Print ${plural(total, "label")} from ${plural(bulk.rows.length, "row")}?${short}`)) return;
  startPrint({ copies, rows: bulk.rows, copies_column: column || null });
});
$("#btnCancel").addEventListener("click", () => jobId && api("/api/jobs/" + jobId, null, "DELETE").catch(fail));

$("#counter").addEventListener("change", (e) => api("/api/config", { counter: Math.max(0, +e.target.value || 0) }).then((st) => (app = st)).catch(fail));
$("#density").addEventListener("input", (e) => ($("#densityVal").textContent = e.target.value));
$("#density").addEventListener("change", (e) => api("/api/config", { density: +e.target.value }).catch(fail));

// ------------------------------------------------------------------ printer
function showPrinter() {
  const p = app.config.printer;
  $("#printerLabel").textContent = p.address ? `${p.name || p.address}` : "Choose printer";
  $("#btnPrinter .dot").className = "dot" + (p.address ? " ok" : "");
}

async function refreshPrinter(quiet) {
  try {
    const s = lastStatus = await api("/api/printer/status");
    const roll = s.label_roll && s.label_roll.labels_left != null ? ` · ${s.label_roll.labels_left} labels left` : "";
    const batt = s.battery_percent != null ? ` · battery ${s.battery_percent}%` : "";
    $("#printerLabel").textContent = `${s.name}${batt}${roll}`;
    $("#btnPrinter .dot").className = "dot ok";
    return s;
  } catch (e) {
    $("#btnPrinter .dot").className = "dot bad";
    if (!quiet) throw e;
  }
}

$("#btnPrinter").addEventListener("click", () => {
  const list = h("div", { class: "list" }, h("div", { class: "item hint" }, "Press “Find printers” with the printer switched on."));
  const info = h("div", { class: "kv" });
  const model = h("select", {}, app.models.map((m) => h("option", { value: m.name }, m.name + (m.verified ? "" : " (untested)"))));
  model.value = app.model.name;
  const offX = h("input", { type: "number", step: 0.5, value: app.config.offset_x_mm }), offY = h("input", { type: "number", step: 0.5, value: app.config.offset_y_mm });
  const choose = async (p) => {
    try {
      app = await api("/api/printer/select", { address: p.address, name: p.name, model: p.model || model.value });
      model.value = app.model.name;
      showPrinter(); refresh();
      toast(`Using ${p.name}`);
    } catch (e) { fail(e); }
  };
  const find = async (btn) => {
    btn.disabled = true; btn.textContent = "Searching…";
    try {
      const r = await api("/api/printers/scan");
      list.replaceChildren(...(r.printers.length ? r.printers.map((p) => h("div", { class: "item", onclick: () => choose(p) },
        h("span", {}, p.name), h("small", {}, `${p.model || "?"} · signal ${p.rssi}`))) :
        [h("div", { class: "item hint" }, "No printer found. Switch it on, keep it close, and close the phone app.")]));
    } catch (e) { fail(e); }
    btn.disabled = false; btn.textContent = "Find printers";
  };
  const check = async (btn) => {
    btn.disabled = true;
    info.replaceChildren("Connecting…");
    try {
      const s = await refreshPrinter(false);
      const rows = [["Printer", `${s.name} (${s.model})`], ["Battery", s.battery_percent != null ? s.battery_percent + "%" : "?"],
        ["Lid", s.lid_closed === false ? "open" : "closed"], ["Labels", s.paper_loaded === false ? "none loaded" :
          s.label_roll && s.label_roll.labels_left != null ? `${s.label_roll.labels_left} of ${s.label_roll.labels_total} left` : "loaded"],
        ["Firmware", s.firmware ?? "?"]];
      info.replaceChildren(...rows.flatMap(([k, v]) => [h("b", {}, k), h("span", {}, String(v))]));
    } catch (e) { info.replaceChildren(h("span", { style: "color:var(--danger)" }, e.message)); }
    btn.disabled = false;
  };
  dialog("Printer", () => [
    h("p", { class: "hint" }, app.config.printer.address ? `Current: ${app.config.printer.name || app.config.printer.address}` : "No printer chosen yet."),
    h("div", { class: "dlg-form" },
      h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: (e) => find(e.target) }, "Find printers"),
        h("button", { type: "button", onclick: (e) => check(e.target) }, "Check status")),
      list, info,
      h("div", { class: "row" },
        h("div", {}, h("label", {}, "Model"), model),
        h("div", {}, h("label", {}, "Shift print right (mm)"), offX),
        h("div", {}, h("label", {}, "Shift print down (mm)"), offY)),
      h("p", { class: "hint" }, "The shift settings fix prints that come out off-centre. The test label has a frame that should sit 1 mm from every edge."),
      h("div", { class: "row" }, h("button", { type: "button", onclick: async () => {
        if (!confirm("Print one test label?")) return;
        try { await api("/api/config", { offset_x_mm: +offX.value || 0, offset_y_mm: +offY.value || 0 }); } catch (e) { return fail(e); }
        $("#dlg").close();
        runJob(() => api("/api/alignment", { label: design.label, density: +$("#density").value }));
      } }, "Print alignment test"))),
    dlgActions(h("button", { type: "button", onclick: async () => {
      try {
        const p = app.config.printer;
        if (p.address && model.value !== app.model.name) app = await api("/api/printer/select", { ...p, model: model.value });
        app = await api("/api/config", { offset_x_mm: +offX.value || 0, offset_y_mm: +offY.value || 0 });
        showPrinter(); refresh(); $("#dlg").close();
      } catch (e) { fail(e); }
    } }, "Done")),
  ]);
});

// ------------------------------------------------------------------ keyboard
$("#btnUndo").addEventListener("click", () => restore(undoStack, redoStack));
$("#btnRedo").addEventListener("click", () => restore(redoStack, undoStack));
window.addEventListener("keydown", (e) => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || $("#dlg").open;
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); $("#btnSave").click(); return; }
  if (typing) return;
  if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); restore(e.shiftKey ? redoStack : undoStack, e.shiftKey ? undoStack : redoStack); return; }
  if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); restore(redoStack, undoStack); return; }
  if (mod && e.key.toLowerCase() === "v" && clip) { e.preventDefault(); pasteElement(JSON.parse(clip)); return; }
  const el = design.elements[sel];
  if (!el) return;
  if (mod && e.key.toLowerCase() === "c") { clip = JSON.stringify(el); toast("Copied"); return; }
  if (mod && e.key.toLowerCase() === "x") { clip = JSON.stringify(el); removeElement(sel); return; }
  if (mod && e.key.toLowerCase() === "d") { e.preventDefault(); pasteElement(JSON.parse(JSON.stringify(el))); return; }
  if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); removeElement(sel); }
  else if (e.key === "Escape") { sel = -1; refresh(); }
  else if (e.key.startsWith("Arrow") && el.type !== "border") {
    e.preventDefault();
    const step = e.shiftKey ? 2 : 0.5;
    const b = boxOf(el);
    change(() => {
      if (e.key === "ArrowLeft") el.x = b.x - step;
      if (e.key === "ArrowRight") el.x = b.x + step;
      if (e.key === "ArrowUp") el.y = b.y - step;
      if (e.key === "ArrowDown") el.y = b.y + step;
    }, "nudge");
    layoutStage(); syncBoxInputs(); schedulePreview();
  }
});
function pasteElement(el) {
  if (el.type !== "border") { el.x = (+el.x || 0) + 2; el.y = (+el.y || 0) + 2; }
  delete el.locked;
  change(() => design.elements.push(el));
  sel = design.elements.length - 1;
  clip = JSON.stringify(el); // the next paste lands a step further on
  refresh();
}

// pictures: paste from the clipboard or drop a file on the label
window.addEventListener("paste", (e) => {
  if ($("#dlg").open) return;
  const file = [...(e.clipboardData?.files || [])].find((f) => f.type.startsWith("image/"));
  if (file) { e.preventDefault(); loadImageFile(file, addImage); }
});
const dropZone = document.querySelector(".stage-wrap");
dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("drop"); });
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drop"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("drop");
  const file = [...e.dataTransfer.files].find((f) => f.type.startsWith("image/"));
  if (file) loadImageFile(file, addImage);
  else toast("Drop a picture file (PNG, JPG…)", true);
});

window.addEventListener("beforeunload", (e) => { if (dirty) e.preventDefault(); });
$("#designName").addEventListener("input", () => localStorage.setItem("zlp-draft", JSON.stringify({ design, name: $("#designName").value })));

// ------------------------------------------------------------------ start
(async function init() {
  try {
    app = await api("/api/state");
  } catch (e) { return fail(e); }
  $("#sizeSelect").replaceChildren(...app.label_sizes.map((s, i) => h("option", { value: i }, s.name)), h("option", { value: "custom" }, "Custom size"));
  $("#counter").value = app.config.counter;
  $("#density").max = app.model.max_density;
  $("#density").value = $("#densityVal").textContent = Math.min(app.config.density, app.model.max_density);
  showPrinter();
  try {
    const draft = JSON.parse(localStorage.getItem("zlp-draft") || "null");
    if (draft && draft.design && draft.design.elements.length) { setDesign(draft.design, draft.name || ""); }
    else setDesign((await api("/api/designs/" + encodeURIComponent("Simple text"))).design, "");
  } catch { setDesign(blank(), ""); }
  api("/api/fonts").then((r) => { fonts = r.fonts; if (sel >= 0) renderProps(); }).catch(() => {});
})();
