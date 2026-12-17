// Runs the Python generator (the mirrorgen package) in the browser with Pyodide.
// Messages in: {type: "generate", settings}, {type: "random", settings, seed}, {type: "check", settings}.
// Messages out: {type: "ready"}, {type: "progress", attempt, total, top}, {type: "result", json},
// {type: "settings", json}, {type: "checked", json}, {type: "failed", message}.
importScripts("https://cdn.jsdelivr.net/pyodide/v0.29.5/full/pyodide.js");

let generateJson = null;
let randomJson = null;
let checkJson = null;

const ready = (async () => {
  const pyodide = await loadPyodide();
  const zip = await fetch("mirrorgen.zip", { cache: "no-cache" });
  if (!zip.ok) throw new Error(`could not load mirrorgen.zip (${zip.status})`);
  pyodide.unpackArchive(await zip.arrayBuffer(), "zip");
  generateJson = pyodide.runPython("from mirrorgen.web import generate_json\ngenerate_json");
  randomJson = pyodide.runPython("from mirrorgen.web import random_settings_json\nrandom_settings_json");
  checkJson = pyodide.runPython("from mirrorgen.web import check_json\ncheck_json");
})();

ready.then(
  () => postMessage({ type: "ready" }),
  (e) => postMessage({ type: "failed", message: `Python did not load: ${e}` }),
);

onmessage = async (event) => {
  const msg = event.data;
  try {
    await ready;
    if (msg.type === "generate") {
      const progress = (attempt, total, top) => postMessage({ type: "progress", attempt, total, top });
      postMessage({ type: "result", json: generateJson(JSON.stringify(msg.settings), progress) });
    } else if (msg.type === "random") postMessage({ type: "settings", json: randomJson(JSON.stringify(msg.settings), msg.seed) });
    else if (msg.type === "check") postMessage({ type: "checked", json: checkJson(JSON.stringify(msg.settings)) });
  } catch (e) {
    postMessage({ type: "failed", message: String(e) });
  }
};
