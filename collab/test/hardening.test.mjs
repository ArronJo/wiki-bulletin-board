// 동기화 서버(server.mjs) 방어 시험 — 보안 점검 F1 · F8.
// 실행: cd collab && npm test   (또는 node --test test/)
//
// - F1: 깨진 요청 줄(//collab:x 등)을 보내도 프로세스가 살아 있고 /healthz 가 계속 답한다
// - F8: 로그인 확인 전 연결에서 상한(WS_MAX_PAYLOAD)을 넘는 메시지는 1009 로 끊긴다
//
// 진짜 FastAPI 는 띄우지 않는다. 시험은 문서 로그인 확인 전 단계만 보므로, API 대신 WebSocket 전환 확인(page_id 없음)에만
// 답하는 작은 서버를 둔다 (6차 F8 — 쿠키 없는 연결은 전환 단계에서 거절한다).
// 포트는 OS 에게 빈 번호를 받아 쓴다 (고정 번호를 쓰지 않아 운영 3300 · 8310 과 겹치지 않는다).

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { createServer, connect } from "node:net";
import { createServer as createHttpServer } from "node:http";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash, createHmac, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";

const HERE = dirname(fileURLToPath(import.meta.url));
// 다른 파일(예: 고치기 전 사본)을 시험할 때만 COLLAB_SERVER 로 바꾼다
const SERVER = process.env.COLLAB_SERVER ?? join(HERE, "..", "server.mjs");
const MAX_PAYLOAD = 17 * 1024 * 1024; // server.mjs WS_MAX_PAYLOAD 와 같은 값

let child;
let port;
let keyDir;
let output = "";
let api;
// 가짜 API: WebSocket 전환 확인에 쿠키 wiki_session=ok 가 있으면 통과, 그 밖의 확인은 모두 거절
function startApi(apiPort) {
  return new Promise((resolve) => {
    api = createHttpServer((rq, rs) => {
      let body = "";
      rq.on("data", (d) => (body += d));
      rq.on("end", () => {
        let b = {};
        try { b = JSON.parse(body); } catch { /* 빈 본문 */ }
        const ok = rq.url.endsWith("/auth") && b.page_id === null && /wiki_session=ok/.test(b.cookie ?? "");
        rs.statusCode = ok ? 200 : 401;
        rs.setHeader("content-type", "application/json");
        rs.end(ok ? '{"user_id":1}' : "{}");
      });
    }).listen(apiPort, "127.0.0.1", resolve);
  });
}

function freePort() {
  return new Promise((resolve, reject) => {
    const s = createServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const p = s.address().port;
      s.close(() => resolve(p));
    });
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function healthz() {
  try {
    const r = await fetch(`http://127.0.0.1:${port}/healthz`);
    return r.status;
  } catch {
    return 0;
  }
}

// 요청 줄을 손으로 써서 보낸다 — fetch 는 "//collab:x" 같은 대상을 고쳐서 보내므로 쓸 수 없다
function rawRequest(text) {
  return new Promise((resolve) => {
    const sock = connect(port, "127.0.0.1");
    let data = "";
    sock.setTimeout(3000, () => sock.destroy());
    sock.on("data", (d) => {
      data += d;
    });
    sock.on("error", () => {});
    sock.on("close", () => resolve(data));
    sock.write(text);
  });
}

const statusOf = (resp) => Number(/^HTTP\/1\.1 (\d{3})/.exec(resp)?.[1] ?? 0);

before(async () => {
  port = await freePort();
  const apiPort = await freePort();
  await startApi(apiPort);
  keyDir = mkdtempSync(join(tmpdir(), "collab-test-"));
  writeFileSync(join(keyDir, "collab.key"), randomBytes(32).toString("hex"), { mode: 0o600 });
  child = spawn(process.execPath, [SERVER], {
    cwd: join(HERE, ".."),
    env: { ...process.env, WIKI_KEY_DIR: keyDir, WIKI_COLLAB_PORT: String(port), WIKI_API_PORT: String(apiPort) },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.on("data", (d) => (output += d));
  child.stderr.on("data", (d) => (output += d));
  for (let i = 0; i < 100; i++) {
    if ((await healthz()) === 200) return;
    if (child.exitCode !== null) break;
    await sleep(100);
  }
  throw new Error(`동기화 서버가 뜨지 않았다:\n${output}`);
});

after(async () => {
  if (child && child.exitCode === null) {
    child.kill("SIGTERM");
    await new Promise((r) => child.once("exit", r));
  }
  rmSync(keyDir, { recursive: true, force: true });
  api?.close();
});

test("F1: 깨진 요청 줄로 프로세스가 죽지 않는다", async () => {
  const targets = ["//collab:x", "//x:y", "/collab%", "//collab:99999999", "//[", "//a b", "http://:x/"];
  for (const t of targets) {
    const resp = await rawRequest(`GET ${t} HTTP/1.1\r\nHost: wiki\r\nConnection: close\r\n\r\n`);
    // 답을 못 하는 경우(node 의 HTTP 파서가 먼저 거절해 연결을 닫음)도 있다 — 살아 있는지가 핵심이다
    const st = statusOf(resp);
    assert.ok(st === 0 || st < 500, `${t} → ${st}`);
    await sleep(200); // 거절이 처리되지 않으면 이 사이에 프로세스가 내려간다
    assert.equal(child.exitCode, null, `${t} 뒤 프로세스가 내려갔다:\n${output}`);
    assert.equal(await healthz(), 200, `${t} 뒤 /healthz 응답 없음`);
  }
  // 대표 사례 //collab:x 는 400 으로 답한다
  const resp = await rawRequest("GET //collab:x HTTP/1.1\r\nHost: wiki\r\nConnection: close\r\n\r\n");
  assert.equal(statusOf(resp), 400);
});

test("F1: 깨진 주소의 WebSocket 업그레이드로도 죽지 않는다", async () => {
  const upgrade = (target, host) =>
    `GET ${target} HTTP/1.1\r\nHost: ${host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n` +
    `Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: ${randomBytes(16).toString("base64")}\r\n\r\n`;
  for (const [t, h] of [["//collab:x", "wiki"], ["/collab", "a:b:c"], ["/collab", "[::1"]]) {
    await rawRequest(upgrade(t, h));
    await sleep(200);
    assert.equal(child.exitCode, null, `업그레이드 ${t} (Host ${h}) 뒤 프로세스가 내려갔다:\n${output}`);
    assert.equal(await healthz(), 200);
  }
});

function wsClose(send, cookie = "wiki_session=ok") {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(`ws://127.0.0.1:${port}/collab`, { headers: { cookie } });
    ws.binaryType = "arraybuffer";
    const timer = setTimeout(() => reject(new Error("10초 안에 끊기지 않았다")), 10_000);
    ws.onopen = () => ws.send(send);
    ws.onclose = (ev) => {
      clearTimeout(timer);
      resolve(ev.code);
    };
    ws.onerror = () => {};
  });
}

test("6차 F8: 로그인 쿠키가 없으면 WebSocket 으로 바꾸지 않는다 (메시지를 받기 전에 거절)", async () => {
  const code = await wsClose(new Uint8Array(10), "");
  assert.equal(code, 1006); // 전환 전에 403 으로 닫혀 열리지 않았다
  assert.equal(child.exitCode, null);
});

test("F8: 로그인 확인 전, 상한을 넘는 메시지는 1009 로 끊긴다", async () => {
  const code = await wsClose(new Uint8Array(MAX_PAYLOAD + 1));
  assert.equal(code, 1009);
  assert.equal(child.exitCode, null);
});

test("F8: 상한 안의 메시지는 1009 로 끊기지 않는다", async () => {
  // 문서 이름(varString) + 종류 0(Sync) 으로 시작하는 2MiB 메시지. 로그인 확인 전이라 대기열(PREAUTH_QUEUE_MAX 1MiB)을
  // 넘어 Hocuspocus 가 끊지만, 그 판정은 메시지를 다 받은 뒤라 1009 가 아니다
  const name = new TextEncoder().encode("page-1");
  const msg = new Uint8Array(2 * 1024 * 1024);
  msg[0] = name.length;
  msg.set(name, 1);
  msg[1 + name.length] = 0;
  const code = await wsClose(msg);
  assert.equal(code, 4205); // Hocuspocus 의 ResetConnection — 대기열 상한에 걸렸다 (1009 가 아니다)
  assert.equal(child.exitCode, null);
});

// 5차 F4 · F14 — 내부 요청은 collab.key 원문이 아니라 요청마다 서명으로 받는다 (짝: backend/app/collab_sig.py)
function sig(method, path, body, { ts = Math.floor(Date.now() / 1000), nonce = randomBytes(16).toString("hex") } = {}) {
  const key = readFileSync(join(keyDir, "collab.key"), "utf8").trim();
  const base = `${method}\n${path}\n${ts}\n${nonce}\n${createHash("sha384").update(body).digest("hex")}`;
  return `v2.${ts}.${nonce}.${createHmac("sha384", key).update(base).digest("hex")}`;
}
const kick = (headers, body = '{"docs":[]}') =>
  fetch(`http://127.0.0.1:${port}/kick`, { method: "POST", headers: { "content-type": "application/json", ...headers }, body });

test("5차 F14: /kick 은 서명한 요청만 받고, 같은 서명 · 오래된 서명 · 원문 키는 받지 않는다", async () => {
  const key = readFileSync(join(keyDir, "collab.key"), "utf8").trim();
  assert.equal((await kick({ "x-collab-secret": key })).status, 403);
  const good = sig("POST", "/kick", '{"docs":[]}');
  assert.equal((await kick({ "x-collab-sig": good })).status, 200);
  assert.equal((await kick({ "x-collab-sig": good })).status, 403); // 같은 서명 두 번
  assert.equal((await kick({ "x-collab-sig": sig("POST", "/kick", '{"docs":["page-1"]}') })).status, 403); // 본문이 다르다
  const old = sig("POST", "/kick", '{"docs":[]}', { ts: Math.floor(Date.now() / 1000) - 600 });
  assert.equal((await kick({ "x-collab-sig": old })).status, 403);
  const reset = await fetch(`http://127.0.0.1:${port}/reset?doc=page-1`, { method: "POST", headers: { "x-collab-sig": sig("POST", "/reset?doc=page-1", "") } });
  assert.equal(reset.status, 200);
});
