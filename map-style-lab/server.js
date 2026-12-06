#!/usr/bin/env node
/**
 * Independent graphical entry point for Map Style Lab.
 *
 * No third-party dependencies: node:http serves the static canvas UI from
 * ./web and proxies /api calls to the long-lived Python engine over
 * line-delimited JSON (mapstyle/bridge.py). Run:  node server.js [port]
 */

const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");

const ROOT = __dirname;
const PORT = Number(process.argv[2] || process.env.PORT || 8127);
const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".json": "application/json; charset=utf-8",
};

const python = spawn("python3", [path.join(ROOT, "mapstyle", "bridge.py")], {
  cwd: ROOT,
  stdio: ["pipe", "pipe", "inherit"],
});

let nextId = 1;
const pending = new Map();
let buffer = "";

python.stdout.setEncoding("utf8");
python.stdout.on("data", (chunk) => {
  buffer += chunk;
  let newline;
  while ((newline = buffer.indexOf("\n")) >= 0) {
    const line = buffer.slice(0, newline).trim();
    buffer = buffer.slice(newline + 1);
    if (!line) continue;
    const message = JSON.parse(line);
    const resolver = pending.get(String(message.id));
    if (resolver) {
      pending.delete(String(message.id));
      message.ok ? resolver.resolve(message.data) : resolver.reject(new Error(message.error));
    }
  }
});

python.on("exit", (code) => {
  for (const { reject } of pending.values()) reject(new Error(`engine exited (${code})`));
  pending.clear();
});

function callEngine(op, args = {}) {
  return new Promise((resolve, reject) => {
    const id = String(nextId++);
    pending.set(id, { resolve, reject });
    python.stdin.write(JSON.stringify({ id, op, args }) + "\n");
  });
}

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);
  if (url.pathname.startsWith("/api/")) {
    try {
      const op = url.pathname.slice("/api/".length);
      const args = req.method === "POST" ? await readBody(req) : Object.fromEntries(url.searchParams);
      normalizeArgs(args);
      const data = await callEngine(op, args);
      sendJson(res, 200, { ok: true, data });
    } catch (error) {
      sendJson(res, 500, { ok: false, error: String(error.message || error) });
    }
    return;
  }
  serveStatic(url.pathname, res);
});

function normalizeArgs(args) {
  for (const key of ["x", "y", "zoom", "index", "tolerance"]) {
    if (key in args && args[key] !== undefined && args[key] !== "") {
      args[key] = Number(args[key]);
    }
  }
  // "value" may legitimately be null/"" /false/0; only convert numeric strings.
  if ("value" in args && args.value !== "" && args.value !== null &&
      typeof args.value === "string" && !Number.isNaN(Number(args.value))) {
    args.value = Number(args.value);
  }
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => resolve(raw ? JSON.parse(raw) : {}));
    req.on("error", reject);
  });
}

function serveStatic(pathname, res) {
  const relative = pathname === "/" ? "index.html" : pathname.replace(/^\/+/, "");
  const filePath = path.join(ROOT, "web", relative);
  if (!filePath.startsWith(path.join(ROOT, "web"))) {
    res.writeHead(403);
    return res.end("forbidden");
  }
  fs.readFile(filePath, (error, data) => {
    if (error) {
      res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      return res.end("not found");
    }
    res.writeHead(200, { "Content-Type": MIME[path.extname(filePath)] || "application/octet-stream" });
    res.end(data);
  });
}

server.listen(PORT, () => {
  console.log(`Map Style Lab graphical entry: http://localhost:${PORT}`);
});

function shutdown() {
  python.kill();
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 500).unref();
}
process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
