// The settings form, the preview and the PDF. The puzzle itself is made by worker.js (Python, via Pyodide).
"use strict";

const SIDES = ["N", "E", "S", "W"];
const SHAPES = ["rectangle", "octagon", "partition", "l_shape", "cross", "notched", "two_rooms"];

// Difficulty levels: how much reasoning the puzzle takes, not how many pushes. The user dropped
// the old Easy and moved the rest down one (2026-12-17); mirrorgen/levels.py has the same table,
// which the Generate button uses. "Custom" is any other mix.
const LEVELS = {
  Easy:   { step_by_step: "any",   min_near_misses: 2, max_near_misses: 3,  near_miss_depth: 2, min_bends: 4, min_moved_mirrors: 3, order_traps: 0 },
  Medium: { step_by_step: "fails", min_near_misses: 3, max_near_misses: 99, near_miss_depth: 2, min_bends: 4, min_moved_mirrors: 3, order_traps: 0 },
  Hard:   { step_by_step: "fails", min_near_misses: 3, max_near_misses: 99, near_miss_depth: 3, min_bends: 4, min_moved_mirrors: 4, order_traps: 2, design: true },
};
// Pieces a level suggests when you pick it in Custom settings. Hard also adds a fixed mirror if there is none.
const LEVEL_PIECES = {
  Easy:   { trap_crystals: 2, decoy_mirrors: 0, filters: 1, decoys: 0, pits: 0, glass: 1, platforms: 0 },
  Medium: { trap_crystals: 3, decoy_mirrors: 0, filters: 1, decoys: 1, pits: 1, glass: 1, platforms: 0 },
  Hard:   { trap_crystals: 4, decoy_mirrors: 1, filters: 1, decoys: 1, pits: 2, glass: 1, platforms: 1 },
};

// Encounter length: how long carrying out the answer takes in combat, apart from how hard it is to find.
const LENGTHS = {
  Short:  { min_rounds: 1, max_rounds: 5,  min_actions: 6,  max_actions: 20 },
  Normal: { min_rounds: 3, max_rounds: 8,  min_actions: 8,  max_actions: 30 },
  Long:   { min_rounds: 5, max_rounds: 10, min_actions: 12, max_actions: 40 },  // as the presets
};

// One entry per setting: [section, key, label, kind, options]. kind: int | num | multi | select | bool | pair.
// `box` puts a setting in another section's box; `advanced` puts it in that box's closed "More".
// The names match the TOML configs (README).
const FIELDS = [
  ["room", "template", "Room shapes (one is picked per puzzle)", "multi", { choices: SHAPES, help: "Gates need a gap in a wall: two rooms or partition." }],
  ["room", "width", "Width in squares", "int", { min: 9, max: 60 }],
  ["room", "height", "Height in squares", "int", { min: 9, max: 40 }],
  ["room", "interior_walls", "Walls inside the room", "int", { min: 0, max: 12 }],
  ["room", "exit_door", "Exit door", "select", { choices: ["either", "locked", "open"], help: "locked: the target crystal opens it. open: lighting the target does something else." }],
  ["room", "doors", "Doors on these sides", "multi", { choices: SIDES, advanced: true }],
  ["room", "entry", "Party enters by", "select", { choices: SIDES, advanced: true }],
  ["room", "corner_cut", "Corner cut (octagon)", "int", { min: 0, max: 13, advanced: true }],
  ["room", "wall_length", "Inside wall length (shortest, longest)", "pair", { min: 2, max: 36, advanced: true }],

  ["pieces", "platforms", "Platforms (each with a plate that lowers it)", "int", { min: 0, max: 2 }],
  ["pieces", "gates", "Gates (each with a plate that opens it)", "int", { min: 0, max: 2, help: "Needs the two rooms or partition shape." }],
  ["pieces", "filters", "Stained glass (colour filters)", "int", { min: 0, max: 3, help: "The first one colours the beam the target needs, and makes the exit a coloured door." }],
  ["pieces", "decoy_mirrors", "Decoy fixed mirrors", "int", { min: 0, max: 2, help: "Fixed mirrors the answer doesn't use, where a wrong idea sends the beam." }],
  ["pieces", "decoys", "Decoy crystals", "int", { min: 0, max: 2, help: "Needs stained glass." }],
  ["pieces", "trap_crystals", "Trap crystals", "int", { min: 0, max: 12 }],
  ["pieces", "pillars", "Stone pillars", "int", { min: 0, max: 30 }],
  ["pieces", "pits", "Pits", "int", { min: 0, max: 20 }],
  ["pieces", "glass", "Glass windows", "int", { min: 0, max: 4, help: "2–4 squares of glass set into an inside wall. The beam passes; people don't. The answer may or may not use them." }],
  ["rules", "max_players_on_plates", "PCs who may stand on plates", "int", { min: 0, max: 6, box: "pieces" }],
  ["pieces", "splitters", "Beam splitters", "int", { min: 0, max: 2, advanced: true }],
  ["pieces", "emitters", "Beam sources", "int", { min: 1, max: 2, advanced: true }],
  ["pieces", "targets", "Target crystals", "int", { min: 1, max: 2, advanced: true, help: "Two targets need two beam sources or a splitter." }],
  ["rules", "beam_crossing", "Two beams may cross", "select", { choices: ["allowed", "forbidden"], advanced: true, box: "pieces" }],
  ["rules", "allow_pull", "Mirrors can be pulled", "bool", { advanced: true, box: "pieces" }],
  ["rules", "diagonal_walls_reflect", "Angled walls reflect", "bool", { advanced: true, box: "pieces" }],

  ["difficulty", "party_size", "Party size", "int", { min: 1, max: 8, box: "quick" }],
  ["difficulty", "design", "Designed deception (prototype)", "bool", { advanced: true, help: "Working back from the target must mislead too; gate plates, decoy fixed mirrors and stained glass go where wrong routes go." }],
  ["difficulty", "order_traps", "Wrong-order traps", "int", { min: 0, max: 5, advanced: true, help: "At least this many part-built answers (the right mirrors, some still to place) set off a trap." }],
  ["difficulty", "step_by_step", "Step by step from the light source", "select", { choices: ["works", "fails", "any"], advanced: true, help: "works: placing mirrors one at a time along the beam solves it, with no trap on the way. fails: the first idea is a near miss." }],
  ["difficulty", "min_near_misses", "Near misses", "int", { min: 0, max: 8, advanced: true, help: "Different first moves that lead to a route that almost works. 0 turns the check off." }],
  ["difficulty", "max_near_misses", "Most near misses", "int", { min: 0, max: 99, advanced: true }],
  ["difficulty", "near_miss_depth", "A near miss fails after this many mirrors", "int", { min: 1, max: 4, advanced: true, help: "Near misses that fail sooner don't count." }],
  ["difficulty", "min_rounds", "Fewest combat rounds", "int", { min: 1, max: 20, advanced: true, help: "Rounds for the party to carry out the answer, once they know it." }],
  ["difficulty", "max_rounds", "Most combat rounds", "int", { min: 1, max: 20, advanced: true }],
  ["difficulty", "min_actions", "Fewest pushes and turns", "int", { min: 0, max: 60, advanced: true }],
  ["difficulty", "min_bends", "Fewest mirrors any answer needs", "int", { min: 0, max: 8, advanced: true, help: "No shortcut: however the party places mirrors, the beam needs at least this many to reach the target." }],
  ["difficulty", "min_moved_mirrors", "Mirrors the party must move", "int", { min: 0, max: 8, advanced: true, help: "Pushed or turned in the cheapest answer." }],
  ["difficulty", "min_spread", "Beam spread (0–1)", "num", { min: 0, max: 1, step: 0.05, advanced: true, help: "How far the solved beam must reach across the room, both ways." }],
  ["difficulty", "min_mirrors_in_solution", "Mirrors the answer must use", "int", { min: 1, max: 8, advanced: true }],
  ["difficulty", "max_actions", "Most pushes and turns", "int", { min: 0, max: 60, advanced: true }],
  ["difficulty", "keep_in_place", "Mirrors that start in place", "int", { min: 0, max: 7, advanced: true }],
  ["difficulty", "speed", "Speed in squares (30 ft = 6)", "int", { min: 2, max: 12, advanced: true }],
  ["difficulty", "max_attempts", "Attempts before giving up", "int", { min: 1, max: 5000, advanced: true }],
  ["difficulty", "relax_after", "Loosen a setting after this many failures", "int", { min: 0, max: 5000, advanced: true, help: "The setting that blocks most rooms is loosened one step, and the page says which. 0: never." }],
];
const BOXES = { room: "Room", pieces: "Pieces and rules", difficulty: "Difficulty" };

// What to loosen when a reason keeps rejecting rooms (generator.py's _Reject messages).
const HINTS = [
  ["near misses", "Pick an easier level, or lower Near misses (Difficulty → More). More mirrors give more routes to go wrong."],
  ["first idea is the answer", "Pick Medium, or add a mirror: more mirrors give more routes to go wrong."],
  ["step by step", "Pick Medium, or use fewer trap crystals and inside walls."],
  ["sets off a trap", "Use fewer trap crystals, or pick Medium."],
  ["too easy", "Pick a shorter encounter length, or add a mirror that can move."],
  ["too few combat rounds", "Pick a shorter encounter length, or add a mirror that can move."],
  ["too many combat rounds", "Pick a longer encounter length, or use fewer mirrors."],
  ["too hard", "Raise Most pushes and turns, or use fewer mirrors."],
  ["shortcut", "The room leaves too little space for a long beam route. Use fewer inside walls (partition and two rooms already have a wall: 2 or fewer), fewer track mirrors or stone pillars, or lower Fewest mirrors any answer needs."],
  ["no place for a gate", "Use the two rooms or partition shape, or set Gates to 0."],
  ["planner", "Use fewer mirrors or a less crowded room (fewer pillars, pits or walls)."],
  ["cheapest plan not proven", "Use fewer mirrors or a less crowded room (fewer pillars, pits or walls)."],
  ["track mirror", "Use fewer track mirrors or fewer stone pillars."],
  ["can't turn has nowhere", "Let one more mirror type turn, or use fewer stone pillars."],
  ["spread", "Lower Beam spread, or use a squarer room."],
  ["crowded", "Use a bigger room or fewer pieces."],
];
const hintFor = (reason) => (HINTS.find(([k]) => reason.includes(k)) || [, "Try another seed or an easier level."])[1];

const $ = (id) => document.getElementById(id);
let presets = {};
let worker = null;
let workerReady = false;
let generating = false;
let current = null; // the result on show
const past = []; // the last few results
let timer = null;
let dirty = false; // the form differs from the preset it was loaded from
let valid = true;

// ---- the form -------------------------------------------------------------------------------

function buildForm() {
  const holder = $("sections");
  $("types-holder").appendChild(buildTypes());
  for (const [sec, key, label, kind, opt] of FIELDS) {
    if (opt.box === "quick") $("party-holder").appendChild(fieldElement(sec, key, label, kind, opt));
  }
  for (const box of Object.keys(BOXES)) {
    const fs = document.createElement("fieldset");
    fs.innerHTML = `<legend>${BOXES[box]}</legend>`;
    if (box === "difficulty") fs.appendChild(levelElement());
    const more = document.createElement("details");
    more.innerHTML = "<summary>More</summary>";
    for (const [sec, key, label, kind, opt] of FIELDS) {
      if ((opt.box || sec) !== box) continue;
      (opt.advanced ? more : fs).appendChild(fieldElement(sec, key, label, kind, opt));
    }
    if (more.children.length > 1) fs.appendChild(more);
    holder.appendChild(fs);
  }
}

function levelElement() {
  const frag = document.createDocumentFragment();
  const menu = (id, label, help, table, then = () => {}) => {
    const div = document.createElement("div");
    div.className = "field";
    div.innerHTML = `<span>${label}<small>${help}</small></span>
      <select id="${id}">${[...Object.keys(table), "Custom"].map((l) => `<option>${l}</option>`).join("")}</select>`;
    div.querySelector("select").addEventListener("change", (e) => {
      const set = table[e.target.value];
      if (!set) return;
      for (const [k, v] of Object.entries(set)) $(`difficulty.${k}`).value = v;
      then(e.target.value);
      changed();
    });
    frag.appendChild(div);
  };
  menu("level", "Level", "How much working out it takes (see the top of the page). Picking a level also suggests pieces; change them as you like.", LEVELS, suggestPieces);
  menu("length", "Encounter length", "How long carrying out the answer takes, in combat rounds and pushes.", LENGTHS);
  return frag;
}

function suggestPieces(level) {
  for (const [k, v] of Object.entries(LEVEL_PIECES[level] || {})) $(`pieces.${k}`).value = v;
  if (level === "Hard") {
    const types = [...$("types").querySelectorAll("tr")].map(readTypeRow);
    if (!types.some((t) => !t.push && !t.turn && !t.track && t.count > 0)) $("types").appendChild(typeRow({ name: "Fixed mirror", count: 1 }));
  }
  const note = $("hint");
  note.replaceChildren();
  const p = document.createElement("div");
  p.textContent = `${level} also set the trap crystals, decoy fixed mirrors, stained glass, decoys, pits, glass and platforms${level === "Hard" ? " and added a fixed mirror" : ""}. Change them if the room should look different.`;
  note.appendChild(p);
}

function matchLevel() {
  const same = (k, v) => String($(`difficulty.${k}`).value) === String(v);
  const find = (table) => Object.keys(table).find((l) => Object.entries(table[l]).every(([k, v]) => same(k, v)));
  $("level").value = find(LEVELS) || "Custom";
  $("length").value = find(LENGTHS) || "Custom";
}

function fieldElement(sec, key, label, kind, opt) {
  const id = `${sec}.${key}`;
  const div = document.createElement("div");
  div.className = "field" + (kind === "multi" && opt.choices.length > 4 ? " wide" : "");
  div.dataset.field = id;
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
  div.innerHTML = `<span>${label}${help}</span>${control}<div class="field-error" hidden></div>`;
  return div;
}

// ---- mirror types: a named mix of push / turn / track, and how many of each ---------------------
// They become [pieces] mirror_types; Python turns them into the piece counts (config.py).

function meaning(t) {
  if (t.track) return t.turn ? "slides on a track; turns" : "slides on a track; keeps its facing";
  if (t.push) return t.turn ? "pushed and turned" : "pushed; keeps its facing";
  if (t.turn) return "turns where it stands; never moves";
  return t.plate ? "fixed; a pressure plate turns it" : "fixed; never moves";
}

function typeRow(t) {
  const tr = document.createElement("tr");
  const box = (k, title) => `<td><input type="checkbox" data-k="${k}" title="${title}"${t[k] ? " checked" : ""}></td>`;
  tr.innerHTML = `<td><input type="text" data-k="name" value="${(t.name || "").replace(/"/g, "&quot;")}" required>`
    + `<small class="meaning"></small></td>`
    + box("push", "The party can push it") + box("turn", "The party can turn it") + box("track", "It slides on a track")
    + box("plate", "A pressure plate turns it (fixed mirrors only)")
    + `<td><input type="number" data-k="count" min="0" max="8" value="${t.count ?? 0}" required></td>`
    + `<td class="row-buttons"><button type="button" class="small" data-act="copy" title="Copy this type">Copy</button>`
    + `<button type="button" class="small" data-act="delete" title="Remove this type">✕</button></td>`;
  tr.querySelector('[data-act="copy"]').addEventListener("click", () => {
    tr.after(typeRow({ ...readTypeRow(tr), name: readTypeRow(tr).name + " copy", count: 1 }));
    changed();
  });
  tr.querySelector('[data-act="delete"]').addEventListener("click", () => {
    tr.remove();
    changed();
  });
  refreshRow(tr);
  return tr;
}

function refreshRow(tr) {
  const t = readTypeRow(tr);
  const plate = tr.querySelector('[data-k="plate"]');
  plate.disabled = t.push || t.turn || t.track;
  if (plate.disabled) plate.checked = false;
  tr.querySelector(".meaning").textContent = meaning(readTypeRow(tr));
}

function readTypeRow(tr) {
  const v = (k) => tr.querySelector(`[data-k="${k}"]`);
  return { name: v("name").value.trim() || "Mirror", push: v("push").checked, turn: v("turn").checked,
           track: v("track").checked, plate: v("plate").checked, count: Number(v("count").value) };
}

function typeTotal() {
  const types = [...$("types").querySelectorAll("tr")].map(readTypeRow);
  const n = (f) => types.filter(f).reduce((s, t) => s + t.count, 0);
  const all = n(() => true), move = n((t) => t.push || t.track), turn = n((t) => t.turn), fixed = n((t) => !t.push && !t.track && !t.turn);
  $("types-total").textContent = `${all} mirror${all === 1 ? "" : "s"}: ${move} can move, ${turn} can turn, ${fixed} fixed.`;
}

function buildTypes() {
  const fs = document.createElement("fieldset");
  fs.className = "types";
  fs.dataset.field = "pieces.mirror_types";
  fs.innerHTML = `<legend>Mirror types</legend>
    <small>By default a mirror is pushed and can't be turned. Tick <b>Turn</b> to let the party turn it,
    <b>Track</b> to make it slide on a track, or leave Push and Turn off for a fixed mirror (tick <b>Plate</b> to have a pressure plate turn it).</small>
    <table><thead><tr><th>Name</th><th>Push</th><th>Turn</th><th>Track</th><th>Plate</th><th>How many</th><th></th></tr></thead>
    <tbody id="types"></tbody></table>
    <div class="row"><button type="button" id="new-type" class="small">New type</button><span id="types-total"></span></div>
    <div class="field-error" hidden></div>`;
  fs.querySelector("#new-type").addEventListener("click", () => {
    $("types").appendChild(typeRow({ name: "New mirror", push: true, count: 1 }));
    changed();
  });
  fs.addEventListener("change", (e) => {
    const tr = e.target.closest("tr");
    if (tr) refreshRow(tr);
  });
  return fs;
}

// The types a config describes: its own mirror_types, or ones made from the plain counts.
function typesOf(pieces) {
  if (Array.isArray(pieces.mirror_types) && pieces.mirror_types.length) {
    return pieces.mirror_types.map((t) => (Array.isArray(t) ? Object.fromEntries(t) : t));
  }
  const movable = pieces.movable_mirrors ?? 4, track = pieces.track_mirrors ?? 0, statics = pieces.static_mirrors ?? 0;
  const turn = pieces.turnable_mirrors ?? 0, plates = Math.min(pieces.plates ?? 0, statics);
  const turnMovable = Math.min(turn, movable), turnTrack = Math.min(turn - turnMovable, track);
  return [
    { name: "Mirror pillar", push: true, count: movable - turnMovable },
    { name: "Turning mirror", push: true, turn: true, count: turnMovable },
    { name: "Track mirror", push: true, track: true, count: track - turnTrack },
    { name: "Turning track mirror", push: true, turn: true, track: true, count: turnTrack },
    { name: "Pivot mirror", turn: true, count: pieces.pivot_mirrors ?? 0 },
    { name: "Fixed mirror", count: statics - plates },
    { name: "Plate mirror", plate: true, count: plates },
  ].filter((t, i) => t.count > 0 || i < 2);
}

const MIRROR_KEYS = ["mirror_types", "movable_mirrors", "track_mirrors", "static_mirrors", "turnable_mirrors", "pivot_mirrors"];

function setForm(raw) {
  // settings with no mirrors in them (part of an older saved copy) keep the mirror types already shown
  if (MIRROR_KEYS.some((k) => k in (raw.pieces || {}))) $("types").replaceChildren(...typesOf(raw.pieces).map(typeRow));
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
  if (raw.seed) $("seed").value = raw.seed;
  matchLevel();
  typeTotal();
}

let lastSettings = null; // the settings of the last random room: settings the form doesn't show come from here

function readForm() {
  const base = lastSettings || presets[$("preset").value] || {};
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
  for (const k of ["movable_mirrors", "track_mirrors", "static_mirrors", "turnable_mirrors", "pivot_mirrors", "plates"]) delete raw.pieces[k];
  raw.pieces.mirror_types = types;
  raw.seed = Number($("seed").value) || 1;
  delete raw.count;
  return raw;
}

// ---- checking as you type ---------------------------------------------------------------------

let checkTimer = null;

function changed() {
  dirty = true;
  matchLevel();
  typeTotal();
  clearTimeout(checkTimer);
  checkTimer = setTimeout(check, 250);
}

function check() {
  if (!workerReady || generating) return;
  worker.postMessage({ type: "check", settings: readForm() });
}

// Config errors name settings as in the TOML files ("[difficulty] min_moved_mirrors"): use the page's labels.
function plainError(message) {
  let text = message.replace(/^\[\w+\] /, "");
  for (const [, key, label] of FIELDS) text = text.replace(new RegExp(`\\b${key}\\b`, "g"), `"${label}"`);
  return text[0].toUpperCase() + text.slice(1);
}

function showCheck(out) {
  if (out.error) out.error = plainError(out.error);
  for (const el of document.querySelectorAll(".field-error")) el.hidden = true;
  for (const el of document.querySelectorAll(".has-error")) el.classList.remove("has-error");
  valid = !out.error;
  if (out.error) {
    const holder = out.field && document.querySelector(`[data-field="${out.field}"]`);
    const box = holder ? holder.querySelector(":scope > .field-error") : null;
    if (box) {
      box.textContent = out.error;
      box.hidden = false;
      holder.classList.add("has-error");
      holder.closest("details")?.setAttribute("open", "");
      setStatus("Fix the setting marked in red first.", true);
    } else {
      setStatus(out.error, true);
    }
  } else if ($("status").classList.contains("error")) {
    setStatus("");
  }
  idle();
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
      check();
    } else if (msg.type === "checked") {
      showCheck(JSON.parse(msg.json));
    } else if (msg.type === "progress") {
      progress = msg;
    } else if (msg.type === "result") {
      finish();
      const out = JSON.parse(msg.json);
      if (out.error) failed(out);
      else show(out, true);
    } else if (msg.type === "failed") {
      finish();
      setStatus(msg.message, true);
    }
  };
  for (const b of document.querySelectorAll(".needs-python")) b.disabled = true;
  $("generate-random").textContent = "Loading…";
  setStatus("Loading Python in your browser (the first time takes a few seconds)…");
}

let progress = null;

function idle() {
  generating = false;
  for (const b of document.querySelectorAll(".needs-python")) b.disabled = !workerReady;
  $("generate").disabled = !workerReady || !valid;
  $("generate-random").textContent = "Generate";
  $("cancel").hidden = true;
}

function finish() {
  clearInterval(timer);
  idle();
}

function setStatus(text, error = false) {
  $("status").textContent = text;
  $("status").className = error ? "error" : "";
  $("hint").replaceChildren();
}

const newSeed = () => ($("seed").value = 1 + Math.floor(Math.random() * 99999));

function busy() {
  generating = true;
  for (const b of document.querySelectorAll(".needs-python")) b.disabled = true;
  $("generate-random").textContent = "Generating…";
}

function generate(event) {
  event?.preventDefault();
  const bad = $("settings").querySelector(":invalid");
  if (bad) {
    bad.closest("details")?.setAttribute("open", "");  // a closed "More" hides the browser's message
    $("settings").reportValidity();
    setStatus("A setting is empty or out of range: it is marked above.", true);
    return;
  }
  if (!workerReady || !valid) return;
  if ($("new-seed").checked) newSeed();
  run({ type: "generate", settings: readForm() });
}

// The main button: a new random room at the chosen difficulty, length and party size (levels.py).
function generateRandom() {
  const party = Number($("difficulty.party_size").value);
  if (!workerReady || generating) return;
  if (!(party >= 1 && party <= 8)) {
    setStatus("Party size must be 1–8.", true);
    return;
  }
  const message = { type: "level", level: $("quick-level").value, length: $("quick-length").value, party };
  const ready = pool.filter((p) => p.ready);
  if (!ready.length) return run({ ...message, seed: newRandomSeed() });  // helpers still loading: just the main worker
  // a race: each helper draws its own room, the first one found is shown (2026-12-17: Hard took minutes)
  race = { left: ready.length, racers: ready, errors: [] };
  run(null);
  for (const p of ready) p.w.postMessage({ ...message, seed: newRandomSeed() });
}

const newRandomSeed = () => 1 + Math.floor(Math.random() * 99999);

// ---- helper workers: random rooms are searched by several at once ---------------------------

// Helpers that race to find a room: one per core but one, up to 8. Each loads its own Python
// (roughly 100–200 MB), so devices that report little memory (phones) get fewer. (Chrome reports
// at most 8 GB, so anything above 4 counts as plenty.)
const MEMORY_CAP = navigator.deviceMemory && navigator.deviceMemory <= 4 ? 2 : 8;
const POOL = Math.max(1, Math.min(MEMORY_CAP, (navigator.hardwareConcurrency || 2) - 1));
let pool = []; // {w: Worker, ready: bool}
let race = null; // the random search under way: {left, racers, errors}

function helper() {
  const p = { w: new Worker("worker.js"), ready: false };
  p.w.onmessage = (event) => helperMessage(p, event.data);
  return p;
}

function startPool() {
  pool = Array.from({ length: POOL }, helper);
}

// Stop helpers still searching (they can't be interrupted) and start fresh ones in their place.
function replaceHelpers(keep = null) {
  pool = pool.map((p) => {
    if (p === keep || !race?.racers.includes(p)) return p;
    p.w.terminate();
    return helper();
  });
}

function helperMessage(p, msg) {
  if (msg.type === "ready") {
    p.ready = true;
    return;
  }
  if (!race || !race.racers.includes(p)) return;
  if (msg.type === "progress") {
    progress = msg;
    return;
  }
  if (msg.type !== "result" && msg.type !== "failed") return;
  const out = msg.type === "result" ? JSON.parse(msg.json) : { error: msg.message, random: true };
  if (!out.error) {
    replaceHelpers(p);
    race = null;
    finish();
    show(out, true);
    return;
  }
  race.errors.push(out);
  race.racers = race.racers.filter((r) => r !== p);
  if (--race.left === 0) {
    race = null;
    finish();
    failed(out);
  }
}

function run(message) {
  const started = Date.now();
  progress = null;
  busy();
  $("cancel").hidden = false;
  if (message?.type === "generate") saveToUrl();
  const tick = () => {
    const s = Math.round((Date.now() - started) / 1000);
    // a spinner and the time: each helper counts its own attempts, so a shared count jumps about
    const spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[Math.floor((Date.now() - started) / 100) % 10];
    setStatus(`${spin} Generating… ${s} s`);
  };
  tick();
  timer = setInterval(tick, 100);
  if (message) worker.postMessage(message);
}

function failed(out) {
  setStatus(out.error, true);
  showRelaxed(out.relaxed);
  const reasons = Object.entries(out.reasons || {}).sort((a, b) => b[1] - a[1]).slice(0, 2);
  const tips = [...new Set(reasons.map(([r]) => hintFor(r)))];
  const hint = $("hint");
  const p = document.createElement("div");
  p.textContent = "What to try: " + (tips.join(" ") || "another seed, or an easier level.");
  hint.appendChild(p);
  const names = Object.keys(LEVELS);
  const random = out.random;
  const menu = random ? $("quick-level") : $("level");
  const at = names.indexOf(menu.value);
  if (at > 0) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = `Try ${names[at - 1]} and generate`;
    b.addEventListener("click", () => {
      menu.value = names[at - 1];
      if (random) return generateRandom();
      menu.dispatchEvent(new Event("change"));
      setTimeout(generate, 400); // after the check comes back
    });
    hint.appendChild(b);
  }
}

function cancel() {
  clearInterval(timer);
  if (race) {
    replaceHelpers();
    race = null;
    idle();
    setStatus("Cancelled.");
    return;
  }
  worker.terminate();
  startWorker();
  setStatus("Cancelled.");
}

function show(out, fresh = false) {
  current = out;
  if (fresh) {
    past.unshift(out);
    past.length = Math.min(past.length, 8);
    drawHistory();
  }
  $("result").hidden = false;
  $("result-title").textContent = out.name;
  $("result-meta").textContent = `${out.cost} actions (${out.pushes} pushes), about ${out.rounds} rounds for ${out.party_size} PCs`;
  $("initial-map").innerHTML = out.initial_svg;
  $("solution-map").innerHTML = out.solution_svg;
  $("notes").innerHTML = markdownToHtml(out.notes);
  for (const b of $("history").querySelectorAll("button")) b.classList.toggle("current", b.dataset.name === out.name);
  if (fresh && out.settings) {
    lastSettings = out.settings;
    setForm(out.settings);  // Custom settings now show what made this room
    dirty = true;
    saveToUrl();
  }
  if (fresh) {
    setStatus(out.settings ? "Open Custom settings to see or change what made this room." : "");
    showRelaxed(out.relaxed);
    $("result").scrollIntoView({ behavior: "smooth" });
  }
}

// What the generator loosened to find a room (generator._loosen). The form keeps your settings.
function showRelaxed(relaxed) {
  if (!relaxed || !relaxed.length) return;
  const p = document.createElement("div");
  p.textContent = `To find a room, the generator removed: ${relaxed.join("; ")}. Your settings above are unchanged.`;
  $("hint").appendChild(p);
}

function drawHistory() {
  $("history-row").hidden = past.length < 2;
  $("history").replaceChildren(...past.map((h) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "small";
    b.dataset.name = h.name;
    b.textContent = `${h.name} · ${h.cost} actions`;
    b.addEventListener("click", () => show(h));
    return b;
  }));
}

// ---- keeping the settings: in the page address, so a reload or a bookmark keeps them -------

function saveToUrl() {
  const state = { preset: $("preset").value, level: $("quick-level").value, length: $("quick-length").value, settings: readForm() };
  history_replace("#" + encodeURIComponent(JSON.stringify(state)));
}

function history_replace(hash) {
  window.history.replaceState(null, "", hash);
}

function loadFromUrl() {
  if (location.hash.length < 2) return false;
  try {
    const state = JSON.parse(decodeURIComponent(location.hash.slice(1)));
    if (presets[state.preset]) $("preset").value = state.preset;
    if (state.level in LEVELS) $("quick-level").value = state.level;
    if (state.length in LENGTHS) $("quick-length").value = state.length;
    // the preset first, so a setting the saved copy doesn't have (an older page) isn't left blank
    setForm(presets[$("preset").value]);
    setForm(state.settings);
    lastSettings = state.settings;
    dirty = true;
    return true;
  } catch {
    return false;
  }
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
  startPool();
  const res = await fetch("presets.json", { cache: "no-cache" });
  presets = await res.json();
  const names = Object.keys(presets);
  const first = names.includes("default") ? "default" : names[0];
  $("preset").innerHTML = names.map((n) => `<option${n === first ? " selected" : ""}>${n}</option>`).join("");
  let shown = $("preset").value;
  const load = () => {
    lastSettings = null;
    setForm(presets[$("preset").value]);
    $("seed").value = presets[$("preset").value].seed || 1;
    shown = $("preset").value;
    dirty = false;
    check();
  };
  if (!loadFromUrl()) load();
  shown = $("preset").value;
  $("preset").addEventListener("change", () => {
    if (dirty && !confirm(`Replace your changes with the ${$("preset").value} preset?`)) {
      $("preset").value = shown;
      return;
    }
    load();
  });
  $("reset").addEventListener("click", () => {
    if (!dirty || confirm(`Undo your changes and go back to the ${$("preset").value} preset?`)) load();
  });
  // The level and preset menus have their own handlers: if they counted as an edit, the level
  // would be worked out again from the old values before the new level is applied.
  $("settings").addEventListener("input", (e) => {
    if (!["level", "length", "preset", "quick-level", "quick-length"].includes(e.target.id)) changed();
  });
  $("settings").addEventListener("change", (e) => {
    if (!["level", "length", "preset", "quick-level", "quick-length"].includes(e.target.id)) changed();
  });
  $("generate-random").addEventListener("click", generateRandom);
  // Hard and Short is too slow to find (mirrorgen/levels.py BLOCKED)
  const blockShortHard = () => {
    const hard = $("quick-level").value === "Hard";
    $("quick-length").querySelector('[value="Short"]').disabled = hard;
    if (hard && $("quick-length").value === "Short") $("quick-length").value = "Normal";
  };
  blockShortHard();
  for (const id of ["quick-level", "quick-length"]) $(id).addEventListener("change", () => { blockShortHard(); saveToUrl(); });
  $("settings").addEventListener("submit", generate);
  $("cancel").addEventListener("click", cancel);
  $("pdf").addEventListener("click", () => makePdf().catch((e) => setStatus(`PDF failed: ${e}`, true)));
  $("md").addEventListener("click", () => download(`${current.name}.md`, new Blob([current.notes], { type: "text/markdown" })));
}

main().catch((e) => setStatus(String(e), true));
