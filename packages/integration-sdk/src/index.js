/**
 * FlowMind Integration SDK — minimum runtime helpers (Stage 4).
 * Full TypeScript types: index.d.ts
 */

function validateManifest(manifest) {
  const errors = [];
  if (!manifest || typeof manifest !== "object") {
    return ["manifest must be an object"];
  }
  for (const key of ["slug", "name", "version", "sdkVersion"]) {
    if (!manifest[key] || typeof manifest[key] !== "string") {
      errors.push(`manifest.${key} is required string`);
    }
  }
  if (!Array.isArray(manifest.auth)) errors.push("manifest.auth must be an array");
  if (!Array.isArray(manifest.actions)) errors.push("manifest.actions must be an array");
  if (Array.isArray(manifest.actions)) {
    const keys = new Set();
    for (const a of manifest.actions) {
      if (!a || !a.key) errors.push("action without key");
      else if (keys.has(a.key)) errors.push(`duplicate action key: ${a.key}`);
      else keys.add(a.key);
    }
  }
  return errors;
}

/**
 * Minimal HTTP helper for adapters (no secrets in logs).
 */
async function createHttpClient(fetchImpl = globalThis.fetch) {
  return {
    async request(opts, signal) {
      const headers = { ...(opts.headers || {}) };
      const init = {
        method: (opts.method || "GET").toUpperCase(),
        headers,
        signal: signal || undefined,
      };
      if (opts.body !== undefined && opts.body !== null) {
        if (typeof opts.body === "string") init.body = opts.body;
        else {
          init.body = JSON.stringify(opts.body);
          if (!headers["Content-Type"] && !headers["content-type"]) {
            headers["Content-Type"] = "application/json";
          }
        }
      }
      const ctrl = !signal && opts.timeoutMs ? new AbortController() : null;
      const timer = ctrl
        ? setTimeout(() => ctrl.abort(), opts.timeoutMs)
        : null;
      try {
        const res = await fetchImpl(opts.url, {
          ...init,
          signal: signal || (ctrl && ctrl.signal) || undefined,
        });
        const text = await res.text();
        let data = text;
        try {
          data = text ? JSON.parse(text) : null;
        } catch {
          /* keep text */
        }
        const rh = {};
        res.headers.forEach((v, k) => {
          rh[k] = v;
        });
        return { status: res.status, data, headers: rh };
      } finally {
        if (timer) clearTimeout(timer);
      }
    },
  };
}

module.exports = {
  validateManifest,
  createHttpClient,
};
