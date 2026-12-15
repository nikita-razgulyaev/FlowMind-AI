"""Исполнение пользовательского JS/TS кода вне API-процесса (Stage 4).

Worker/API вызывает subprocess Node; сеть по умолчанию не режется на уровне OS
(ограничение — timeout + запрет require сетевых модулей в обёртке).
Секреты в код не передаются — только явный input/context без credentials.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

from ..config import settings

log = logging.getLogger("flowmind.code_sandbox")

WRAPPER_JS = r"""
'use strict';
const fs = require('fs');
const path = require('path');

// Block dangerous requires
const Module = require('module');
const originalRequire = Module.prototype.require;
const BLOCKED = new Set([
  'child_process', 'cluster', 'dgram', 'dns', 'http', 'http2', 'https',
  'net', 'tls', 'worker_threads', 'vm', 'v8', 'inspector', 'fs/promises'
]);
Module.prototype.require = function(id) {
  const base = String(id).split('/')[0].replace(/^node:/, '');
  if (BLOCKED.has(base) || BLOCKED.has(id)) {
    throw new Error('Module not allowed in sandbox: ' + id);
  }
  // allow relative requires only inside workdir later if needed
  if (String(id).startsWith('.') || String(id).startsWith('/')) {
    throw new Error('Relative requires not allowed in sandbox');
  }
  return originalRequire.apply(this, arguments);
};

const inputPath = process.argv[2];
const sourcePath = process.argv[3];
const payload = JSON.parse(fs.readFileSync(inputPath, 'utf8'));
const source = fs.readFileSync(sourcePath, 'utf8');

async function main() {
  const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
  // User code can be: expression, or full body with return
  let body = source.trim();
  if (!/\breturn\b/.test(body) && !body.startsWith('async ') && body.indexOf('=>') === -1) {
    // treat as expression
    body = 'return (' + body + ');';
  } else if (!/\breturn\b/.test(body) && body.indexOf('=>') === -1) {
    body = body + '\n;return undefined;';
  }
  const fn = new AsyncFunction('input', 'context', 'console', body);
  const logs = [];
  const sandboxConsole = {
    log: (...args) => logs.push(args.map(a => {
      try { return typeof a === 'string' ? a : JSON.stringify(a); } catch { return String(a); }
    }).join(' ')),
    error: (...args) => logs.push('[error] ' + args.map(String).join(' ')),
    warn: (...args) => logs.push('[warn] ' + args.map(String).join(' ')),
  };
  const result = await fn(payload.input, payload.context || {}, sandboxConsole);
  process.stdout.write(JSON.stringify({ ok: true, result, logs }));
}

main().catch((err) => {
  process.stdout.write(JSON.stringify({
    ok: false,
    error: String(err && err.message ? err.message : err),
    stack: err && err.stack ? String(err.stack).slice(0, 2000) : null
  }));
  process.exitCode = 0; // result carried in JSON
});
"""


def _find_node() -> Optional[str]:
    return shutil.which("node")


def run_js_sandbox(
    source: str,
    *,
    input_data: Any = None,
    context: Optional[dict] = None,
    timeout: Optional[int] = None,
    language: str = "javascript",
) -> dict:
    """
    Запускает код в отдельном процессе Node.
    language: javascript | typescript (TS требует transpile — MVP: только JS; TS strip types naive).
    """
    if not settings.code_sandbox_allowed:
        return {"ok": False, "error": "Code sandbox disabled (in cloud enable CODE_SANDBOX_ALLOW_IN_CLOUD=true)"}
    node = _find_node()
    if not node:
        return {"ok": False, "error": "Node.js not found on worker host"}

    src = (source or "").strip()
    if not src:
        return {"ok": False, "error": "Empty code"}
    if len(src) > settings.code_node_max_source_chars:
        return {"ok": False, "error": f"Source exceeds {settings.code_node_max_source_chars} chars"}

    if language in ("typescript", "ts"):
        src = _strip_ts_types_naive(src)

    timeout = timeout or settings.code_sandbox_timeout_seconds
    work = tempfile.mkdtemp(prefix="fm_code_")
    try:
        input_path = Path(work) / "input.json"
        source_path = Path(work) / "user.js"
        wrapper_path = Path(work) / "wrapper.js"
        payload = {
            "input": input_data,
            "context": _sanitize_context(context or {}),
        }
        input_path.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
        source_path.write_text(src, encoding="utf-8")
        wrapper_path.write_text(WRAPPER_JS, encoding="utf-8")

        env = {
            "PATH": os.environ.get("PATH", ""),
            "NODE_OPTIONS": "--max-old-space-size=128",
            "NO_COLOR": "1",
            "HOME": work,
        }
        proc = subprocess.run(
            [node, str(wrapper_path), str(input_path), str(source_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=work,
            env=env,
        )
        out = (proc.stdout or "").strip()
        if not out:
            err = (proc.stderr or "").strip()[:2000]
            return {"ok": False, "error": err or f"empty sandbox output (exit {proc.returncode})"}
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return {"ok": False, "error": "invalid sandbox JSON", "raw": out[:1000]}
        if not isinstance(data, dict):
            return {"ok": False, "error": "sandbox returned non-object"}
        # truncate large result
        raw = json.dumps(data.get("result"), ensure_ascii=False, default=str)
        if len(raw) > settings.code_sandbox_max_output_chars:
            data["result"] = raw[: settings.code_sandbox_max_output_chars] + "…"
            data["truncated"] = True
        return data
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Code execution timed out after {timeout}s"}
    except Exception as exc:
        log.exception("sandbox failure")
        return {"ok": False, "error": str(exc)}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _sanitize_context(ctx: dict) -> dict:
    """Убирает потенциальные секреты из контекста перед передачей в sandbox."""
    blocked_keys = {"password", "secret", "token", "api_key", "apikey", "authorization", "credential"}
    out = {}
    for k, v in (ctx or {}).items():
        lk = str(k).lower()
        if any(b in lk for b in blocked_keys):
            out[k] = "***"
        elif isinstance(v, dict):
            out[k] = _sanitize_context(v)
        else:
            out[k] = v
    return out


def _strip_ts_types_naive(source: str) -> str:
    """Очень упрощённый strip типов для MVP (не полноценный tsc)."""
    import re
    s = re.sub(r":\s*[A-Za-z_][\w<>\[\]|&,\s]*(?=[,)=;])", "", source)
    s = re.sub(r"\bas\s+[A-Za-z_][\w<>\[\]|&\s]*", "", s)
    s = re.sub(r"\binterface\s+\w+\s*\{[^}]*\}", "", s, flags=re.S)
    s = re.sub(r"\btype\s+\w+\s*=\s*[^;]+;", "", s)
    return s
