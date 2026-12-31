// Sonde isolee CodeCheck pour Node.js / JavaScript (executee en lecture seule dans Docker --network none)
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const MARKER = process.env.CODECHECK_PROBE_MARKER || "___CODECHECK_PROBE_JSON___";
const REAL_WRITE = process.stdout.write.bind(process.stdout);

function emit(payload) {
  REAL_WRITE(`\n${MARKER}\n${JSON.stringify(payload)}\n`);
}

function resolveSafeTarget(workspaceRoot, rawTarget) {
  const cleaned = String(rawTarget || "").trim().replace(/\\/g, "/").replace(/^\.\//, "");
  if (!cleaned || cleaned.startsWith("/") || cleaned.includes(":") || cleaned.includes("\0")) {
    throw { code: "InvalidTargetPath", message: "invalid path" };
  }
  const segments = cleaned.split("/").filter(Boolean);
  if (!segments.length || segments.some((s) => s === "." || s === "..")) {
    throw { code: "InvalidTargetPath", message: "path traversal" };
  }
  const candidate = path.join(workspaceRoot, ...segments);
  if (!fs.existsSync(candidate)) {
    throw { code: "FileNotFoundError", message: "target not found" };
  }
  // Verifie absence de liens symboliques sur le fichier et ses parents
  let cur = candidate;
  while (cur.length >= workspaceRoot.length && cur !== path.dirname(cur)) {
    const st = fs.lstatSync(cur);
    if (st.isSymbolicLink()) {
      throw { code: "InvalidTargetPath", message: "symlink forbidden" };
    }
    if (cur === workspaceRoot) break;
    cur = path.dirname(cur);
  }
  const resolved = fs.realpathSync(candidate);
  const rootReal = fs.realpathSync(workspaceRoot);
  if (resolved !== rootReal && !resolved.startsWith(rootReal + path.sep)) {
    throw { code: "InvalidTargetPath", message: "outside workspace" };
  }
  return resolved;
}

function normalizeValue(val) {
  if (val === undefined) return null;
  if (typeof val === "number" && !Number.isFinite(val)) return String(val);
  if (typeof val === "bigint") return Number(val);
  return val;
}

async function loadModuleExport(resolvedFile, funcName) {
  const require = createRequire(resolvedFile);
  let mod = null;
  try {
    mod = require(resolvedFile);
  } catch (cjsErr) {
    // Repli ESM (export function ... / .mjs)
    mod = await import(pathToFileURL(resolvedFile).href);
  }

  if (typeof mod === "function" && (mod.name === funcName || funcName === "default")) {
    return mod;
  }
  if (mod && typeof mod[funcName] === "function") {
    return mod[funcName];
  }
  if (mod && mod.default && typeof mod.default === "function" && mod.default.name === funcName) {
    return mod.default;
  }
  if (mod && mod.default && typeof mod.default === "object" && typeof mod.default[funcName] === "function") {
    return mod.default[funcName];
  }
  throw { code: "AttributeError", message: `Function ${funcName} not exported` };
}

async function main() {
  const [, , targetFile, funcName, argsJson] = process.argv;
  if (!targetFile || !funcName) {
    emit({ ok: false, value: null, exception: "InvalidProbeArgs" });
    return;
  }

  let parsedArgs;
  try {
    parsedArgs = JSON.parse(argsJson || "[]");
    if (!Array.isArray(parsedArgs)) {
      emit({ ok: false, value: null, exception: "InvalidProbeArgs" });
      return;
    }
  } catch {
    emit({ ok: false, value: null, exception: "InvalidProbeArgs" });
    return;
  }

  const workspaceRoot = fs.existsSync("/workspace") ? "/workspace" : process.cwd();
  let resolvedFile;
  try {
    resolvedFile = resolveSafeTarget(workspaceRoot, targetFile);
  } catch (err) {
    emit({ ok: false, value: null, exception: (err && err.code) || "InvalidTargetPath" });
    return;
  }

  // Neutralise stdout/console pendant l'import et l'appel etudiant
  const origLog = console.log;
  const origInfo = console.info;
  const origWarn = console.warn;
  console.log = () => {};
  console.info = () => {};
  console.warn = () => {};
  process.stdout.write = () => true;

  try {
    const fn = await loadModuleExport(resolvedFile, funcName);
    const result = await fn(...parsedArgs);
    emit({ ok: true, value: normalizeValue(result), exception: null });
  } catch (err) {
    const excName =
      (err && typeof err === "object" && (err.code || err.name)) ||
      (err && err.constructor && err.constructor.name) ||
      "Error";
    emit({ ok: false, value: null, exception: String(excName) });
  } finally {
    console.log = origLog;
    console.info = origInfo;
    console.warn = origWarn;
    process.stdout.write = REAL_WRITE;
  }
}

main();
