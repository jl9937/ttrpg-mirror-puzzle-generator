// Runs the Python generator (the mirrorgen package) in the browser with Pyodide.
// Messages in: {type: "generate", settings}. Messages out: {type: "ready"}, {type: "result", json}, {type: "failed", message}.
importScripts("https://cdn.jsdelivr.net/pyodide/v0.29.5/full/pyodide.js");

let generateJson = null;

const ready = (async () => {
  const pyodide = await loadPyodide();
  const zip = await fetch("mirrorgen.zip", { cache: "no-cache" });
  if (!zip.ok) throw new Error(`could not load mirrorgen.zip (${zip.status})`);
  pyodide.unpackArchive(await zip.arrayBuffer(), "zip");
  generateJson = pyodide.runPython("from mirrorgen.web import generate_json\ngenerate_json");
})();

ready.then(
  () => postMessage({ type: "ready" }),
  (e) => postMessage({ type: "failed", message: `Python did not load: ${e}` }),
);

onmessage = async (event) => {
  const msg = event.data;
  if (msg.type !== "generate") return;
  try {
    await ready;
    postMessage({ type: "result", json: generateJson(JSON.stringify(msg.settings)) });
  } catch (e) {
    postMessage({ type: "failed", message: String(e) });
  }
};
