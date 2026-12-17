// The settings form, the preview and the PDF. The puzzle itself is made by worker.js (Python, via Pyodide).
"use strict";

const SIDES = ["N", "E", "S", "W"];
const SHAPES = ["rectangle", "octagon", "partition", "l_shape", "cross", "notched", "two_rooms"];

// One entry per setting: [section, key, label, kind, options]. kind: int | num | multi | select | bool | pair.
// Settings marked advanced sit in a closed "More" box. The names match the TOML configs (README).
const FIELDS = [
  ["room", "template", "Room shapes (one is picked per puzzle)", "multi", { choices: SHAPES }],
  ["room", "width", "Width in squares", "int", { min: 9, max: 60 }],
  ["room", "height", "Height in squares", "int", { min: 9, max: 40 }],
  ["room", "interior_walls", "Walls inside the room", "int", { min: 0, max: 12 }],
  ["room", "exit_door", "Exit door", "select", { choices: ["either", "locked", "open"], help: "locked: the target crystal opens it. open: lighting the target does something else." }],
  ["room", "doors", "Doors on these sides", "multi", { choices: SIDES, advanced: true }],
  ["room", "entry", "Party enters by", "select", { choices: SIDES, advanced: true }],
  ["room", "corner_cut", "Corner cut (octagon)", "int", { min: 0, max: 13, advanced: true }],
  ["room", "wall_length", "Inside wall length (shortest, longest)", "pair", { min: 2, max: 36, advanced: true }],

  ["pieces", "plates", "Pressure plates that turn a fixed mirror", "int", { min: 0, max: 8, help: "Needs as many fixed mirrors (a mirror type that can't be pushed or turned)." }],
  ["pieces", "platforms", "Platforms (each with a plate that lowers it)", "int", { min: 0, max: 2 }],
  ["pieces", "gates", "Gates (each with a plate that opens it)", "int", { min: 0, max: 2, help: "Needs a gap in a wall: two_rooms or partition shapes work best." }],
  ["pieces", "filters", "Stained glass (colour filters)", "int", { min: 0, max: 3, help: "The first one colours the beam the target needs, and makes the exit a coloured door." }],
  ["pieces", "decoys", "Decoy crystals", "int", { min: 0, max: 2, help: "Needs stained glass." }],
  ["pieces", "trap_crystals", "Trap crystals", "int", { min: 0, max: 12 }],
  ["pieces", "enemies", "Enemies to place", "int", { min: 0, max: 12 }],
  ["pieces", "pillars", "Stone pillars", "int", { min: 0, max: 30 }],
  ["pieces", "pits", "Pits", "int", { min: 0, max: 20 }],
  ["pieces", "glass", "Glass walls", "int", { min: 0, max: 20 }],
  ["pieces", "reflective_walls", "Mirrored walls", "int", { min: 0, max: 8, advanced: true }],
  ["pieces", "splitters", "Beam splitters", "int", { min: 0, max: 2, advanced: true }],
  ["pieces", "emitters", "Beam sources", "int", { min: 1, max: 2, advanced: true }],
  ["pieces", "targets", "Target crystals", "int", { min: 1, max: 2, advanced: true, help: "Two targets need two beam sources or a splitter." }],

  ["rules", "max_players_on_plates", "PCs who may stand on plates", "int", { min: 0, max: 6 }],
  ["rules", "beam_crossing", "Two beams may cross", "select", { choices: ["allowed", "forbidden"], advanced: true }],
  ["rules", "allow_pull", "Mirrors can be pulled", "bool", { advanced: true }],
  ["rules", "diagonal_walls_reflect", "Angled walls reflect", "bool", { advanced: true }],

  ["difficulty", "party_size", "Party size", "int", { min: 1, max: 8 }],
  ["difficulty", "min_rounds", "Fewest combat rounds", "int", { min: 1, max: 20, help: "Rounds for the party to carry out the answer, once they know it." }],
  ["difficulty", "max_rounds", "Most combat rounds", "int", { min: 1, max: 20 }],
  ["difficulty", "min_mirrors_in_solution", "Mirrors the answer must use", "int", { min: 1, max: 8 }],
  ["difficulty", "min_bends", "Fewest mirrors any answer needs", "int", { min: 0, max: 8, help: "No shortcut: however the party places mirrors, the beam needs at least this many to reach the target." }],
  ["difficulty", "min_moved_mirrors", "Mirrors the party must move", "int", { min: 0, max: 8, help: "Pushed or turned in the cheapest answer." }],
  ["difficulty", "min_spread", "Beam spread (0–1)", "num", { min: 0, max: 1, step: 0.05, help: "How far the solved beam must reach across the room, both ways. 0.5: at least half the rows and half the columns." }],
  ["difficulty", "min_actions", "Fewest pushes and turns", "int", { min: 0, max: 60, advanced: true }],
  ["difficulty", "max_actions", "Most pushes and turns", "int", { min: 0, max: 60, advanced: true }],
  ["difficulty", "keep_in_place", "Mirrors that start in place", "int", { min: 0, max: 7, advanced: true }],
  ["difficulty", "speed", "Speed in squares (30 ft = 6)", "int", { min: 2, max: 12, advanced: true }],
  ["difficulty", "max_attempts", "Attempts before giving up", "int", { min: 1, max: 5000, advanced: true }],
];
const SECTION_NAMES = { room: "Room", pieces: "Pieces", rules: "Rules", difficulty: "Difficulty" };

const $ = (id) => document.getElementById(id);
let presets = {};
let worker = null;
let workerReady = false;
let current = null; // the last result
let timer = null;

// ---- the form -------------------------------------------------------------------------------

// ---- mirror types: a named mix of push / turn / track, and how many of each ---------------------
// They become [pieces] mirror_types; Python turns them into the piece counts (config.py).

function typeRow(t) {
  const tr = document.createElement("tr");
  const box = (k) => `<td><input type="checkbox" data-k="${k}"${t[k] ? " checked" : ""}></td>`;
  tr.innerHTML = `<td><input type="text" data-k="name" value="${(t.name || "").replace(/"/g, "&quot;")}" required></td>`
    + box("push") + box("turn") + box("track")
    + `<td><input type="number" data-k="count" min="0" max="8" value="${t.count ?? 0}" required></td>`
    + `<td><button type="button" class="small" data-act="copy" title="Copy this type">Copy</button>`
    + `<button type="button" class="small" data-act="delete" title="Remove this type">✕</button></td>`;
  tr.querySelector('[data-act="copy"]').addEventListener("click", () => tr.after(typeRow({ ...readTypeRow(tr), name: readTypeRow(tr).name + " copy", count: 0 })));
  tr.querySelector('[data-act="delete"]').addEventListener("click", () => tr.remove());
  return tr;
}

function readTypeRow(tr) {
  const v = (k) => tr.querySelector(`[data-k="${k}"]`);
  return { name: v("name").value.trim() || "Mirror", push: v("push").checked, turn: v("turn").checked,
           track: v("track").checked, count: Number(v("count").value) };
}

function buildTypes() {
  const fs = document.createElement("fieldset");
  fs.className = "types";
  fs.innerHTML = `<legend>Mirror types</legend>
    <small>By default a mirror is pushed and can't be turned. Give a type <b>turn</b> to let the party turn it,
    <b>track</b> to make it slide on a track, or neither push nor turn for a fixed mirror.</small>
    <table><thead><tr><th>Name</th><th>Push</th><th>Turn</th><th>Track</th><th>How many</th><th></th></tr></thead>
    <tbody id="types"></tbody></table>
    <button type="button" id="new-type" class="small">New type</button>`;
  fs.querySelector("#new-type").addEventListener("click", () => $("types").appendChild(typeRow({ name: "New mirror", push: true, count: 1 })));
  return fs;
}

// The types a config describes: its own mirror_types, or ones made from the plain counts.
function typesOf(pieces) {
  if (Array.isArray(pieces.mirror_types) && pieces.mirror_types.length) return pieces.mirror_types;
  const movable = pieces.movable_mirrors ?? 4, track = pieces.track_mirrors ?? 0;
  let turn = pieces.turnable_mirrors ?? 0;
  const turnMovable = Math.min(turn, movable), turnTrack = Math.min(turn - turnMovable, track);
  return [
    { name: "Mirror pillar", push: true, turn: false, track: false, count: movable - turnMovable },
    { name: "Turning mirror", push: true, turn: true, track: false, count: turnMovable },
    { name: "Track mirror", push: true, turn: false, track: true, count: track - turnTrack },
    { name: "Turning track mirror", push: true, turn: true, track: true, count: turnTrack },
    { name: "Pivot mirror", push: false, turn: true, track: false, count: pieces.pivot_mirrors ?? 0 },
    { name: "Fixed mirror", push: false, turn: false, track: false, count: pieces.static_mirrors ?? 0 },
  ].filter((t, i) => t.count > 0 || i < 2);
}

function buildForm() {
  const holder = $("sections");
  holder.appendChild(buildTypes());
  for (const section of Object.keys(SECTION_NAMES)) {
    const fs = document.createElement("fieldset");
    fs.innerHTML = `<legend>${SECTION_NAMES[section]}</legend>`;
    const more = document.createElement("details");
    more.innerHTML = "<summary>More</summary>";
    for (const [sec, key, label, kind, opt] of FIELDS) {
      if (sec !== section) continue;
      (opt.advanced ? more : fs).appendChild(fieldElement(sec, key, label, kind, opt));
    }
    if (more.children.length > 1) fs.appendChild(more);
    holder.appendChild(fs);
  }
}

function fieldElement(sec, key, label, kind, opt) {
  const id = `${sec}.${key}`;
  const div = document.createElement("div");
  div.className = "field" + (kind === "multi" && opt.choices.length > 4 ? " wide" : "");
  const help = opt.help ? `<small>${opt.help}</small>` : "";
  let control;
  if (kind === "int" || kind === "num") {
    control = `<input type="number" id="${id}" min="${opt.min}" max="${opt.max}" step="${opt.step || 1}" required>`;
  } else if (kind === "select") {
    control = `<select id="${id}">${opt.choices.map((c) => `<option>${c}</option>`).join("")}</select>`;
  } else if (kind === "bool") {
    control = `<input type="checkbox" id="${id}">`;
  } else if (kind === "pair") {
    control = `<span class="pair"><input type="number" id="${id}.0" min="${opt.min}" max="${opt.max}" required><input type="number" id="${id}.1" min="${opt.min}" max="${opt.max}" required></span>`;
  } else {
    control = `<span class="choices" id="${id}">${opt.choices.map((c) => `<label><input type="checkbox" value="${c}"> ${c.replace("_", " ")}</label>`).join("")}</span>`;
  }
  div.innerHTML = `<span>${label}${help}</span>${control}`;
  return div;
}

function setForm(raw) {
  $("types").replaceChildren(...typesOf(raw.pieces || {}).map(typeRow));
  for (const [sec, key, , kind] of FIELDS) {
    const value = (raw[sec] || {})[key];
    if (value === undefined) continue;
    const id = `${sec}.${key}`;
    if (kind === "multi") {
      const chosen = Array.isArray(value) ? value : [value];
      for (const box of $(id).querySelectorAll("input")) box.checked = chosen.includes(box.value);
    } else if (kind === "bool") {
      $(id).checked = Boolean(value);
    } else if (kind === "pair") {
      $(`${id}.0`).value = value[0];
      $(`${id}.1`).value = value[1];
    } else {
      $(id).value = value;
    }
  }
}

function readForm() {
  const base = presets[$("preset").value] || {};
  const raw = JSON.parse(JSON.stringify(base)); // keep settings the form does not show
  for (const [sec, key, , kind] of FIELDS) {
    const id = `${sec}.${key}`;
    raw[sec] = raw[sec] || {};
    if (kind === "multi") {
      // keep the preset's order, so a seed gives the same puzzle here as on the command line
      const before = [].concat(raw[sec][key] ?? []);
      const rank = (v) => (before.includes(v) ? before.indexOf(v) : before.length);
      const chosen = [...$(id).querySelectorAll("input:checked")].map((b) => b.value).sort((a, b) => rank(a) - rank(b));
      raw[sec][key] = key === "template" && chosen.length === 1 ? chosen[0] : chosen;
    } else if (kind === "bool") {
      raw[sec][key] = $(id).checked;
    } else if (kind === "pair") {
      raw[sec][key] = [Number($(`${id}.0`).value), Number($(`${id}.1`).value)];
    } else if (kind === "int" || kind === "num") {
      raw[sec][key] = Number($(id).value);
    } else {
      raw[sec][key] = $(id).value;
    }
  }
  const types = [...$("types").querySelectorAll("tr")].map(readTypeRow);
  for (const k of ["movable_mirrors", "track_mirrors", "static_mirrors", "turnable_mirrors", "pivot_mirrors"]) delete raw.pieces[k];
  raw.pieces.mirror_types = types;
  raw.seed = Number($("seed").value) || 1;
  delete raw.count;
  return raw;
}

// ---- generating -----------------------------------------------------------------------------

function startWorker() {
  workerReady = false;
  worker = new Worker("worker.js");
  worker.onmessage = (event) => {
    const msg = event.data;
    if (msg.type === "ready") {
      workerReady = true;
      setStatus("");
      idle();
    } else if (msg.type === "result") {
      finish();
      const out = JSON.parse(msg.json);
      if (out.error) setStatus(out.error, true);
      else show(out);
    } else if (msg.type === "settings") {
      const out = JSON.parse(msg.json);
      if (out.error) {
        finish();
        setStatus(out.error, true);
        return;
      }
      setForm(out);
      if (msg.then) run();
      else {
        finish();
        setStatus("Random settings picked: press Generate, or change them first.");
      }
    } else if (msg.type === "failed") {
      finish();
      setStatus(msg.message, true);
    }
  };
  $("generate").disabled = true;
  $("generate").textContent = "Loading…";
  setStatus("Loading Python in your browser (the first time takes a few seconds)…");
}

function idle() {
  $("generate").disabled = !workerReady;
  for (const b of document.querySelectorAll(".needs-python")) b.disabled = !workerReady;
  $("generate").textContent = "Generate";
  $("cancel").hidden = true;
}

function finish() {
  clearInterval(timer);
  idle();
}

function setStatus(text, error = false) {
  $("status").textContent = text;
  $("status").className = error ? "error" : "";
}

const newSeed = () => ($("seed").value = 1 + Math.floor(Math.random() * 99999));

function busy() {
  $("generate").disabled = true;
  for (const b of document.querySelectorAll(".needs-python")) b.disabled = true;
}

function generate(event) {
  event?.preventDefault();
  if (!$("settings").reportValidity() || !workerReady) return;
  run();
}

// Random settings from the form's current ones (Python picks them, so they are always valid).
function randomSettings(thenGenerate) {
  if (!workerReady) return;
  newSeed();
  busy();
  if (thenGenerate) $("cancel").hidden = false;
  setStatus("Picking random settings…");
  worker.postMessage({ type: "random", settings: readForm(), seed: Number($("seed").value), then: thenGenerate });
}

function run() {
  const started = Date.now();
  busy();
  $("cancel").hidden = false;
  const tick = () => setStatus(`Generating and solving… ${Math.round((Date.now() - started) / 1000)} s (big rooms with many pieces can take a minute)`);
  tick();
  timer = setInterval(tick, 1000);
  worker.postMessage({ type: "generate", settings: readForm() });
}

function cancel() {
  clearInterval(timer);
  worker.terminate();
  startWorker();
  setStatus("Cancelled.");
}

function show(out) {
  current = out;
  $("result").hidden = false;
  $("result-title").textContent = out.name;
  $("result-meta").textContent = `${out.cost} actions (${out.pushes} pushes), about ${out.rounds} rounds for ${out.party_size} PCs`;
  $("initial-map").innerHTML = out.initial_svg;
  $("solution-map").innerHTML = out.solution_svg;
  $("notes").innerHTML = markdownToHtml(out.notes);
  setStatus("");
  $("result").scrollIntoView({ behavior: "smooth" });
}

// ---- the notes as HTML ----------------------------------------------------------------------

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function markdownToHtml(md) {
  const out = [];
  let list = null;
  let table = null;
  const close = () => {
    if (list) out.push(`</${list}>`);
    if (table) out.push("</table>");
    list = table = null;
  };
  for (const line of md.split("\n")) {
    let m;
    if (line.startsWith("|")) {
      if (/^\|[-| ]+\|$/.test(line)) continue;
      const cells = line.slice(1, -1).split("|").map((c) => esc(c.trim()));
      if (!table) {
        close();
        table = true;
        out.push(`<table><tr>${cells.map((c) => `<th>${c}</th>`).join("")}</tr>`);
      } else out.push(`<tr>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`);
      continue;
    }
    if ((m = /^(- |\d+\. )(.*)$/.exec(line))) {
      const kind = m[1] === "- " ? "ul" : "ol";
      if (list !== kind) {
        close();
        list = kind;
        out.push(`<${kind}>`);
      }
      out.push(`<li>${esc(m[2])}</li>`);
      continue;
    }
    close();
    if ((m = /^(#{1,3}) (.*)$/.exec(line))) out.push(`<h${m[1].length + 1}>${esc(m[2])}</h${m[1].length + 1}>`);
    else if (line.startsWith("> ")) out.push(`<blockquote>${esc(line.slice(2))}</blockquote>`);
    else if (line.trim()) out.push(`<p>${esc(line)}</p>`);
  }
  close();
  return out.join("\n");
}

// ---- downloads ------------------------------------------------------------------------------

function download(name, blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function svgToPng(svgText, scale = 2.5) {
  const url = URL.createObjectURL(new Blob([svgText], { type: "image/svg+xml" }));
  try {
    const img = new Image();
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = () => reject(new Error("could not draw the map"));
      img.src = url;
    });
    const w = img.naturalWidth, h = img.naturalHeight;
    const canvas = document.createElement("canvas");
    canvas.width = w * scale;
    canvas.height = h * scale;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return { data: canvas.toDataURL("image/png"), w, h };
  } finally {
    URL.revokeObjectURL(url);
  }
}

// The PDF's built-in fonts cover Western European text only.
const pdfText = (s) => s.replace(/→/g, "->").replace(/[^\x00-\xff–—‘’“”•…]/g, "?");

async function makePdf() {
  if (!current) return;
  const { jsPDF } = window.jspdf;
  const doc = new jsPDF({ unit: "mm", format: "a4" });
  const pageW = 210, pageH = 297, margin = 12;
  const maps = [["Start (for the GM)", current.initial_svg], ["Solution", current.solution_svg]];
  for (let i = 0; i < maps.length; i++) {
    if (i) doc.addPage();
    const [caption, svg] = maps[i];
    doc.setFont("helvetica", "bold").setFontSize(14).text(pdfText(`${current.name}: ${caption}`), margin, margin + 4);
    const png = await svgToPng(svg);
    const maxW = pageW - 2 * margin, maxH = pageH - 2 * margin - 10;
    const k = Math.min(maxW / png.w, maxH / png.h);
    doc.addImage(png.data, "PNG", margin, margin + 9, png.w * k, png.h * k, undefined, "FAST");
  }
  doc.addPage();
  notesToPdf(doc, current.notes, { pageH, margin, width: pageW - 2 * margin });
  doc.save(`${current.name}.pdf`);
}

function notesToPdf(doc, md, { pageH, margin, width }) {
  let y = margin + 4;
  const room = (h) => {
    if (y + h > pageH - margin) {
      doc.addPage();
      y = margin + 4;
    }
  };
  const write = (text, { size = 10, style = "normal", indent = 0, bullet = "", gap = 1.2, keep = 0 } = {}) => {
    doc.setFont("helvetica", style).setFontSize(size);
    const lh = size * 0.42;
    const lines = doc.splitTextToSize(pdfText(text), width - indent - (bullet ? 5 : 0));
    room(lines.length * lh + keep); // keep: space for what follows (a heading stays with its text)
    if (bullet) doc.text(bullet, margin + indent, y);
    doc.text(lines, margin + indent + (bullet ? 5 : 0), y);
    y += lines.length * lh + gap;
  };
  let rows = [];
  const flushTable = () => {
    if (!rows.length) return;
    const cols = rows[0].length;
    const colW = width / cols;
    rows.forEach((cells, r) => {
      doc.setFont("helvetica", r === 0 ? "bold" : "normal").setFontSize(9);
      const wrapped = cells.map((c) => doc.splitTextToSize(pdfText(c), colW - 2));
      const h = Math.max(...wrapped.map((w) => w.length)) * 3.8 + 1;
      room(h);
      wrapped.forEach((w, i) => doc.text(w, margin + i * colW, y));
      y += h;
    });
    y += 2;
    rows = [];
  };
  for (const line of md.split("\n")) {
    let m;
    if (line.startsWith("|")) {
      if (!/^\|[-| ]+\|$/.test(line)) rows.push(line.slice(1, -1).split("|").map((c) => c.trim()));
      continue;
    }
    flushTable();
    if (!line.trim()) y += 1.5;
    else if ((m = /^(#{1,3}) (.*)$/.exec(line))) {
      y += 2;
      write(m[2], { size: [16, 13, 11.5][m[1].length - 1], style: "bold", gap: 2, keep: 15 });
    } else if (line.startsWith("> ")) write(line.slice(2), { style: "italic", indent: 4 });
    else if ((m = /^- (.*)$/.exec(line))) write(m[1], { bullet: "•" });
    else if ((m = /^(\d+\.) (.*)$/.exec(line))) write(m[2], { bullet: m[1] });
    else write(line);
  }
  flushTable();
}

// ---- start ----------------------------------------------------------------------------------

async function main() {
  buildForm();
  startWorker();
  const res = await fetch("presets.json", { cache: "no-cache" });
  presets = await res.json();
  const names = Object.keys(presets);
  const first = names.includes("default") ? "default" : names[0];
  $("preset").innerHTML = names.map((n) => `<option${n === first ? " selected" : ""}>${n}</option>`).join("");
  const load = () => {
    setForm(presets[$("preset").value]);
    $("seed").value = presets[$("preset").value].seed || 1;
  };
  load();
  $("preset").addEventListener("change", load);
  $("random-seed").addEventListener("click", newSeed);
  $("seed-generate").addEventListener("click", () => {
    newSeed();
    generate();
  });
  $("random-settings").addEventListener("click", () => randomSettings(false));
  $("random-generate").addEventListener("click", () => randomSettings(true));
  $("settings").addEventListener("submit", generate);
  $("cancel").addEventListener("click", cancel);
  $("pdf").addEventListener("click", () => makePdf().catch((e) => setStatus(`PDF failed: ${e}`, true)));
  $("md").addEventListener("click", () => download(`${current.name}.md`, new Blob([current.notes], { type: "text/markdown" })));
}

main().catch((e) => setStatus(String(e), true));
