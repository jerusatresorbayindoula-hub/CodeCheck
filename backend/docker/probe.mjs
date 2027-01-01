// Sonde isolee CodeCheck pour Node.js / JavaScript (executee en lecture seule dans Docker --network none)
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const DEFAULT_MARKER = "___CODECHECK_PROBE_JSON___";

function emit(marker, payload) {
  process.stdout.write(`\n${marker}\n${JSON.stringify(payload)}\n`);
}

function resolveSafeTarget(workspaceRoot, rawTarget) {
  const cleaned = String(rawTarget || "").trim().replace(/\\/g, "/").replace(/^(?:\.\/)+/, "");
  if (!cleaned || cleaned.startsWith("/") || cleaned.includes(":") || cleaned.includes("\0")) {
    throw { code: "InvalidTargetPath", message: "invalid path" };
  }
  const segments = cleaned.split("/").filter(Boolean);
  if (!segments.length || segments.some((s) => s === "." || s === "..")) {
    throw { code: "InvalidTargetPath", message: "path traversal" };
  }
  const candidate = path.join(workspaceRoot, ...segments);
  if (!fs.existsSync(candidate)) {
    throw { code: "TargetFileNotFoundError", message: "target not found" };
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
  if (Array.isArray(val)) return val.map(normalizeValue);
  if (val && typeof val === "object" && Object.getPrototypeOf(val) === Object.prototype) {
    const out = {};
    for (const [k, v] of Object.entries(val)) {
      out[k] = normalizeValue(v);
    }
    return out;
  }
  return val;
}

function shouldFallbackToEsm(cjsErr) {
  if (!cjsErr || typeof cjsErr !== "object") return false;
  if (cjsErr.code === "ERR_REQUIRE_ESM") return true;
  if (cjsErr instanceof SyntaxError || cjsErr.name === "SyntaxError") {
    const msg = String(cjsErr.message || "");
    return /\b(?:import|export)\b|Cannot use import statement|Unexpected token 'export'/i.test(msg);
  }
  return false;
}

async function loadModuleExport(resolvedFile, funcName) {
  let mod = null;
  if (resolvedFile.toLowerCase().endsWith(".mjs")) {
    mod = await import(pathToFileURL(resolvedFile).href);
  } else {
    const require = createRequire(resolvedFile);
    try {
      mod = require(resolvedFile);
    } catch (cjsErr) {
      // A28 : ne bascule vers import() ESM qu'en cas d'ERR_REQUIRE_ESM ou de syntaxe import/export
      if (shouldFallbackToEsm(cjsErr)) {
        mod = await import(pathToFileURL(resolvedFile).href);
      } else {
        throw cjsErr;
      }
    }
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

function extractExceptionName(err) {
  // A28 : privilegie err.name pour les erreurs JS standard (TypeError, RangeError, etc.)
  if (err && typeof err === "object") {
    if (err instanceof Error && typeof err.name === "string" && err.name && err.name !== "Error") {
      return err.name;
    }
    if (typeof err.code === "string" && err.code) {
      return err.code;
    }
    if (typeof err.name === "string" && err.name) {
      return err.name;
    }
    if (err.constructor && err.constructor.name) {
      return err.constructor.name;
    }
  }
  return "Error";
}

function writeWorkerResult(payload, useFd3, realWrite) {
  const line = `${JSON.stringify(payload)}\n`;
  if (useFd3) {
    fs.writeSync(3, line);
  } else {
    realWrite(line);
  }
}

async function runWorker() {
  const [, , , resolvedFile, funcName, argsJson, fdMode] = process.argv;
  const useFd3 = fdMode === "fd3";
  const realWrite = process.stdout.write.bind(process.stdout);

  let parsedArgs;
  try {
    parsedArgs = JSON.parse(argsJson || "[]");
    if (!Array.isArray(parsedArgs)) {
      writeWorkerResult({ ok: false, value: null, exception: "InvalidProbeArgs" }, useFd3, realWrite);
      return;
    }
  } catch {
    writeWorkerResult({ ok: false, value: null, exception: "InvalidProbeArgs" }, useFd3, realWrite);
    return;
  }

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
    writeWorkerResult({ ok: true, value: normalizeValue(result), exception: null }, useFd3, realWrite);
  } catch (err) {
    writeWorkerResult({ ok: false, value: null, exception: String(extractExceptionName(err)) }, useFd3, realWrite);
  } finally {
    console.log = origLog;
    console.info = origInfo;
    console.warn = origWarn;
    process.stdout.write = realWrite;
  }
}

async function main() {
  if (process.argv[2] === "--worker") {
    await runWorker();
    return;
  }

  // A02 : le marqueur aleatoire est retire de l'environnement et n'est JAMAIS transmis au processus enfant
  const marker = process.env.CODECHECK_PROBE_MARKER || DEFAULT_MARKER;
  delete process.env.CODECHECK_PROBE_MARKER;

  const [, , targetFile, funcName, argsJson] = process.argv;
  if (!targetFile || !funcName) {
    emit(marker, { ok: false, value: null, exception: "InvalidProbeArgs" });
    return;
  }

  try {
    const parsedArgs = JSON.parse(argsJson || "[]");
    if (!Array.isArray(parsedArgs)) {
      emit(marker, { ok: false, value: null, exception: "InvalidProbeArgs" });
      return;
    }
  } catch {
    emit(marker, { ok: false, value: null, exception: "InvalidProbeArgs" });
    return;
  }

  const workspaceRoot = fs.existsSync("/workspace") ? "/workspace" : process.cwd();
  let resolvedFile;
  try {
    resolvedFile = resolveSafeTarget(workspaceRoot, targetFile);
  } catch (err) {
    emit(marker, { ok: false, value: null, exception: (err && err.code) || "InvalidTargetPath" });
    return;
  }

  const cleanEnv = { ...process.env };
  delete cleanEnv.CODECHECK_PROBE_MARKER;

  const scriptPath = fileURLToPath(import.meta.url);
  const useFd3 = process.platform !== "win32";
  const stdio = useFd3 ? ["ignore", "ignore", "pipe", "pipe"] : ["ignore", "pipe", "pipe"];
  const child = spawnSync(
    process.execPath,
    [scriptPath, "--worker", resolvedFile, funcName, argsJson || "[]", useFd3 ? "fd3" : "stdout"],
    {
      env: cleanEnv,
      stdio,
      encoding: "utf8",
      timeout: 15000,
    }
  );

  if (child.error && child.error.code === "ETIMEDOUT") {
    emit(marker, { ok: false, value: null, exception: "TimeoutError" });
    return;
  }
  if (child.error || child.status !== 0) {
    emit(marker, { ok: false, value: null, exception: "ExecutionError" });
    return;
  }

  const rawOut = useFd3 ? String((child.output && child.output[3]) || "") : String(child.stdout || "");
  const lines = rawOut
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (!lines.length) {
    emit(marker, { ok: false, value: null, exception: "ExecutionError" });
    return;
  }

  try {
    const parsed = JSON.parse(lines[lines.length - 1]);
    if (!parsed || typeof parsed !== "object" || !("ok" in parsed)) {
      throw new Error("invalid worker json");
    }
    emit(marker, parsed);
  } catch {
    emit(marker, { ok: false, value: null, exception: "ExecutionError" });
  }
}

main();
