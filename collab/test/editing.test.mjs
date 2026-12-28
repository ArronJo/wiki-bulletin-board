// 동기화 서버(server.mjs) 공동 편집 시험 — 보안 점검 F13 · F25 · L12.
// 실행: cd collab && npm test   (또는 node --test test/)
//
// - F13: 참여자 정보(awareness)의 이름 · 색은 서버가 로그인 확인 결과로 정하고, 커서 밖의 칸은 버린다
// - F25: '채우기'(마지막 저장본으로 초안 채우기)가 저장본과 다르면 채운 사람을 '고친 사람' 으로 기록한다
// - L12: 'saved:N' 알림은 FastAPI 의 마지막 버전 · 만든 사람과 맞을 때만 다른 화면에 전한다
//
// 진짜 FastAPI 대신 이 파일 안의 가짜 API 를 띄운다. 쿠키 값(wiki_session=a|b)으로 사용자를 정한다.
// 클라이언트는 화면이 쓰는 @hocuspocus/provider 를 frontend 의 패키지에서 빌려 쓴다 — 화면과 같은 판으로 시험하려고.
// 그래서 frontend 패키지가 설치돼 있어야 한다 (없으면 시험이 실패하며 설치 명령을 알려 준다).

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { createServer as netServer } from "node:net";
import { createRequire } from "node:module";
import { existsSync, mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { randomBytes } from "node:crypto";

const HERE = dirname(fileURLToPath(import.meta.url));
const SERVER = process.env.COLLAB_SERVER ?? join(HERE, "..", "server.mjs");
const FRONTEND = join(HERE, "..", "..", "frontend");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let HocuspocusProvider, HocuspocusProviderWebsocket, Y;
let child, api, port, keyDir;
let output = "";

// 가짜 FastAPI
const USERS = {
  a: { user_id: 1, login_id: "kim", display_name: "김진짜", session: "s1" },
  b: { user_id: 2, login_id: "lee", display_name: "이진짜", session: "s2" },
};
const SAVED = {
  title: "제목",
  body: { type: "doc", content: [{ type: "paragraph", content: [
    { type: "text", text: "안녕 ", marks: [{ type: "bold" }] },
    { type: "text", text: "링크", marks: [{ type: "link", attrs: { href: "https://a.example.com" } }] },
  ] }] },
};
// 2차 F22 — 이미지 설명글이 있는 저장본 (page 254)
const SAVED_IMAGE = {
  title: "제목",
  body: { type: "doc", content: [{ type: "image", attrs: { src: "/api/images/a.png", caption: "원래 설명", alt: null } }] },
};
const puts = {}; // 페이지 번호 → 초안 맡기기(PUT) 횟수 (3차 F11)
const slowPut = {}; // 페이지 번호 → 다음 맡기기 응답을 붙잡아 둘 함수 (응답 상태 코드를 돌려준다)
const contributors = {}; // 페이지 번호 → 맡긴 '고친 사람' 합 (FastAPI put_state 처럼 앞 기록과 합친다)
let latest = { version: 3, by: 1 }; // /latest 가 돌려줄 값

function freePort() {
  return new Promise((resolve, reject) => {
    const s = netServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const p = s.address().port;
      s.close(() => resolve(p));
    });
  });
}

function startApi(apiPort) {
  return new Promise((resolve) => {
    api = createServer((rq, rs) => {
      let body = "";
      rq.on("data", (d) => (body += d));
      rq.on("end", () => {
        rs.setHeader("content-type", "application/json");
        const page = /\/internal\/collab\/(\d+)\//.exec(rq.url)?.[1];
        if (rq.url.endsWith("/auth")) {
          const who = /wiki_session=(\w)/.exec(JSON.parse(body).cookie)?.[1];
          if (!USERS[who]) { rs.statusCode = 401; return rs.end("{}"); }
          return rs.end(JSON.stringify(USERS[who]));
        }
        if (rq.url.endsWith("/saved")) return rs.end(JSON.stringify(page === 254 ? SAVED_IMAGE : SAVED));
        if (rq.url.endsWith("/latest")) return rs.end(JSON.stringify(latest));
        if (rq.url.endsWith("/state") && rq.method === "GET") return rs.end(JSON.stringify({ epoch: 0, state: null }));
        if (rq.url.endsWith("/state") && rq.method === "PUT") {
          puts[page] = (puts[page] ?? 0) + 1;
          const hold = slowPut[page];
          delete slowPut[page];
          if (hold) {
            hold(JSON.parse(body).contributors).then((status) => { rs.statusCode = status; rs.end(JSON.stringify({ ok: true })); });
            return;
          }
          contributors[page] = [...new Set([...(contributors[page] ?? []), ...JSON.parse(body).contributors])].sort();
        }
        return rs.end(JSON.stringify({ ok: true, close: [] }));
      });
    }).listen(apiPort, "127.0.0.1", resolve);
  });
}

function client(who, page, onStateless = () => {}) {
  const doc = new Y.Doc();
  const provider = new HocuspocusProvider({
    url: `ws://127.0.0.1:${port}/collab`, name: `page-${page}`, document: doc, token: "x", onStateless,
    // 브라우저처럼 쿠키 · Origin 을 붙인다 (Node 의 WebSocket 은 두 번째 인자로 머리글을 받는다)
    WebSocketPolyfill: class extends WebSocket {
      constructor(u) { super(u, { headers: { cookie: `wiki_session=${who}`, origin: "http://127.0.0.1" } }); }
    },
  });
  return { doc, provider };
}

async function until(fn, ms = 5000) {
  for (let t = 0; t < ms; t += 50) {
    if (fn()) return true;
    await sleep(50);
  }
  return false;
}

before(async () => {
  if (!existsSync(join(FRONTEND, "node_modules", "@hocuspocus", "provider"))) {
    throw new Error("frontend 패키지가 없다 — 먼저 설치한다: cd frontend && npm ci");
  }
  const req = createRequire(join(FRONTEND, "package.json"));
  ({ HocuspocusProvider, HocuspocusProviderWebsocket } = req("@hocuspocus/provider"));
  Y = req("yjs");
  port = await freePort();
  const apiPort = await freePort();
  await startApi(apiPort);
  keyDir = mkdtempSync(join(tmpdir(), "collab-edit-test-"));
  writeFileSync(join(keyDir, "collab.key"), randomBytes(32).toString("hex"), { mode: 0o600 });
  child = spawn(process.execPath, [SERVER], {
    cwd: join(HERE, ".."),
    env: { ...process.env, WIKI_KEY_DIR: keyDir, WIKI_COLLAB_PORT: String(port), WIKI_API_PORT: String(apiPort) },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.on("data", (d) => (output += d));
  child.stderr.on("data", (d) => (output += d));
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`http://127.0.0.1:${port}/healthz`)).status === 200) return;
    } catch { /* 아직 뜨는 중 */ }
    await sleep(100);
  }
  throw new Error(`동기화 서버가 뜨지 않았다:\n${output}`);
});

after(async () => {
  if (child && child.exitCode === null) {
    child.kill("SIGTERM");
    await new Promise((r) => child.once("exit", r));
  }
  api?.close();
  rmSync(keyDir, { recursive: true, force: true });
});

test("F13: 참여자 이름 · 색은 서버가 정하고, 커서 밖의 칸은 버린다", async () => {
  const A = client("a", 13);
  const B = client("b", 13);
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced), `연결 안 됨:\n${output}`);
  A.provider.awareness.setLocalState({ user: { name: "관리자 행세", color: "#000000" }, extra: "x", cursor: null });
  let seen;
  assert.ok(await until(() => {
    B.provider.awareness.getStates().forEach((st, id) => { if (id === A.doc.clientID) seen = st; });
    return seen?.user;
  }), "B 가 A 의 참여자 정보를 받지 못했다");
  assert.deepEqual(seen, { user: { name: "김진짜", color: "#db2777" }, cursor: null });
  A.provider.destroy();
  B.provider.destroy();
});

// 저장본(SAVED)과 같은 모양으로 채운다 — text · href 를 바꾸면 저장본과 달라진다
function fill(doc, text, href, firstMarks = { bold: {} }) {
  doc.transact(() => {
    const para = new Y.XmlElement("paragraph");
    const t = new Y.XmlText();
    para.insert(0, [t]);
    doc.getXmlFragment("default").insert(0, [para]);
    t.insert(0, "안녕 ", firstMarks);
    t.insert(3, text, { link: { href } });
    doc.getText("title").insert(0, "제목");
  });
}

async function seed(page, text, href, done, firstMarks) {
  let go = false;
  const { doc, provider } = client("a", page, ({ payload }) => { if (payload === "seed:go") go = true; });
  assert.ok(await until(() => provider.isSynced), `연결 안 됨:\n${output}`);
  provider.sendStateless("seed?");
  assert.ok(await until(() => go), "seed:go 를 받지 못했다");
  fill(doc, text, href, firstMarks);
  await sleep(300);
  if (done === "close") {
    // 2차 F21 — 대조(5초 뒤) 전에 바로 끊는다. 서버는 맡기기 전에 먼저 대조해야 한다
    provider.destroy();
    await until(() => contributors[page] !== undefined, 4000);
    return contributors[page] ?? [];
  }
  if (done) provider.sendStateless("seed:done");
  await sleep(done ? 800 : 5800); // 끝 알림이 없으면 서버가 5초(SEED_TIMEOUT_MS) 뒤에 대조한다
  provider.destroy();
  await until(() => contributors[page] !== undefined, 4000);
  return contributors[page] ?? [];
}

test("F25: 저장본 그대로 채우면 '고친 사람' 이 아니다", { timeout: 20000 }, async () => {
  assert.deepEqual(await seed(251, "링크", "https://a.example.com", true), []);
});

test("4차 F12: 굵게만 풀어 채워도 '고친 사람' 으로 남는다", { timeout: 20000 }, async () => {
  assert.deepEqual(await seed(260, "링크", "https://a.example.com", true, {}), [1]);
});

test("4차 F12: 글자색만 바꿔 채워도 '고친 사람' 으로 남는다", { timeout: 20000 }, async () => {
  assert.deepEqual(await seed(261, "링크", "https://a.example.com", true, { bold: {}, textStyle: { color: "red" } }), [1]);
});

test("F25: 링크 주소만 바꿔 채우면 '고친 사람' 으로 남는다", { timeout: 20000 }, async () => {
  assert.deepEqual(await seed(252, "링크", "https://evil.example.com", true), [1]);
});

test("F25: 글자를 바꾸고 끝 알림을 보내지 않아도 '고친 사람' 으로 남는다", { timeout: 25000 }, async () => {
  assert.deepEqual(await seed(253, "바꾼글", "https://a.example.com", false), [1]);
});

test("2차 F21: 바꿔 채우고 대조 전에 바로 끊어도 '고친 사람' 으로 남는다", { timeout: 20000 }, async () => {
  assert.deepEqual(await seed(255, "바꾼글", "https://a.example.com", "close"), [1]);
});

test("2차 F22: 이미지 설명글만 바꿔 채워도 '고친 사람' 으로 남는다", { timeout: 20000 }, async () => {
  let go = false;
  const page = 254;
  const { doc, provider } = client("a", page, ({ payload }) => { if (payload === "seed:go") go = true; });
  assert.ok(await until(() => provider.isSynced), `연결 안 됨:\n${output}`);
  provider.sendStateless("seed?");
  assert.ok(await until(() => go), "seed:go 를 받지 못했다");
  doc.transact(() => {
    const img = new Y.XmlElement("image");
    img.setAttribute("src", "/api/images/a.png");
    img.setAttribute("caption", "바꾼 설명");
    doc.getXmlFragment("default").insert(0, [img]);
    doc.getText("title").insert(0, "제목");
  });
  await sleep(300);
  provider.sendStateless("seed:done");
  await sleep(800);
  provider.destroy();
  await until(() => contributors[page] !== undefined, 4000);
  assert.deepEqual(contributors[page] ?? [], [1]);
});

test("L12: saved:N 은 마지막 버전 · 만든 사람과 맞을 때만 전한다", async () => {
  const got = [];
  const A = client("a", 12);
  const B = client("b", 12, ({ payload }) => got.push(payload));
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced), `연결 안 됨:\n${output}`);
  latest = { version: 3, by: 1 };
  A.provider.sendStateless("saved:99"); // 지어낸 번호
  await sleep(500);
  assert.equal(got.filter((p) => p.startsWith("saved:")).length, 0, "지어낸 번호가 전해졌다");
  A.provider.sendStateless("saved:3"); // 진짜 마지막 버전 · 만든 사람
  assert.ok(await until(() => got.includes("saved:3")), "맞는 알림이 전해지지 않았다");
  B.provider.sendStateless("saved:3"); // 번호는 맞지만 만든 사람이 아니다
  await sleep(500);
  assert.equal(got.filter((p) => p === "saved:3").length, 1);
  A.provider.destroy();
  B.provider.destroy();
});

// ---------- 보안 점검 3차 ----------

test("3차 F3 · F8: page-013 같은 꼴은 받지 않고, 받은 이름을 로그에 찍지 않는다", { timeout: 15000 }, async () => {
  const before = output.length;
  const alias = client("a", "013");
  const forged = client("a", "1\n2026-12-10 FORGED-LOG-LINE");
  await sleep(1500);
  assert.equal(alias.provider.isSynced, false, "앞에 0 을 붙인 이름이 열렸다");
  assert.equal(forged.provider.isSynced, false);
  assert.ok(!output.slice(before).includes("FORGED-LOG-LINE"), `받은 이름이 로그에 찍혔다:\n${output.slice(before)}`);
  alias.provider.destroy();
  forged.provider.destroy();
});

test("3차 F10: 꼴이 맞지 않는 커서는 null 로, 맞는 커서는 그대로 전한다", async () => {
  const A = client("a", 310);
  const B = client("b", 310);
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced), `연결 안 됨:\n${output}`);
  const seen = () => B.provider.awareness.getStates().get(A.doc.clientID);
  A.provider.awareness.setLocalState({ user: {}, cursor: {} });
  assert.ok(await until(() => seen()?.user), "B 가 A 의 상태를 받지 못했다");
  assert.equal(seen().cursor, null);
  const pos = { type: null, tname: "default", item: { client: 5, clock: 3 }, assoc: 0 };
  A.provider.awareness.setLocalState({ user: {}, cursor: { anchor: pos, head: pos } });
  assert.ok(await until(() => seen()?.cursor !== null), "맞는 커서가 전해지지 않았다");
  assert.deepEqual(seen().cursor, { anchor: pos, head: pos });
  A.provider.destroy();
  B.provider.destroy();
});

test("3차 F2: 한 연결이 가질 수 있는 참여자 id 는 8개까지다", { timeout: 15000 }, async () => {
  const req = createRequire(join(FRONTEND, "package.json"));
  const { Awareness, encodeAwarenessUpdate, applyAwarenessUpdate } = req("y-protocols/awareness");
  const A = client("a", 320);
  const B = client("b", 320);
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced), `연결 안 됨:\n${output}`);
  A.provider.awareness.setLocalState({ user: {}, cursor: null });
  const fake = new Awareness(new Y.Doc());
  const ids = [];
  for (let i = 0; i < 30; i++) {
    const id = 900000 + i;
    ids.push(id);
    fake.states.set(id, { user: {}, cursor: null });
    fake.meta.set(id, { clock: 1, lastUpdated: Date.now() });
  }
  applyAwarenessUpdate(A.provider.awareness, encodeAwarenessUpdate(fake, ids), "local");
  await sleep(1500);
  const fromA = [...B.provider.awareness.getStates().keys()].filter((id) => id !== B.doc.clientID);
  assert.ok(fromA.length <= 8, `한 연결에서 온 id 가 ${fromA.length}개다`);
  fake.destroy(); // Awareness 는 주기 타이머를 돌린다 — 지우지 않으면 시험 프로세스가 끝나지 않는다
  A.provider.destroy();
  B.provider.destroy();
});

test("3차 F2 재점검: id 를 지워도 그 연결이 새로 받아 갈 수 있는 수는 늘지 않는다", { timeout: 15000 }, async () => {
  const req = createRequire(join(FRONTEND, "package.json"));
  const { Awareness, encodeAwarenessUpdate, applyAwarenessUpdate, removeAwarenessStates } = req("y-protocols/awareness");
  const A = client("a", 321);
  const B = client("b", 321);
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced), `연결 안 됨:\n${output}`);
  // A 의 연결 하나로 id 를 넣고 지우기를 되풀이한다. 연결이 받아 갈 수 있는 수(8)는 A 자신의 id 까지 센다
  const fake = new Awareness(new Y.Doc());
  const sent = [];
  for (let round = 0; round < 4; round++) {
    const ids = [];
    for (let i = 0; i < 4; i++) {
      const id = 910000 + round * 10 + i;
      ids.push(id);
      fake.states.set(id, { user: {}, cursor: null });
      fake.meta.set(id, { clock: 1, lastUpdated: Date.now() });
    }
    sent.push(...ids);
    applyAwarenessUpdate(A.provider.awareness, encodeAwarenessUpdate(fake, ids), "local");
    await sleep(300);
    removeAwarenessStates(fake, ids, "local");
    applyAwarenessUpdate(A.provider.awareness, encodeAwarenessUpdate(fake, ids), "local");
    await sleep(300);
  }
  // 마지막으로 한 번 더 넣고, B 에게 몇 개가 닿는지 본다 — 이미 8개를 받아 갔으니 하나도 닿지 않아야 한다
  const last = [919001, 919002];
  for (const id of last) {
    fake.states.set(id, { user: {}, cursor: null });
    fake.meta.set(id, { clock: 1, lastUpdated: Date.now() });
  }
  applyAwarenessUpdate(A.provider.awareness, encodeAwarenessUpdate(fake, last), "local");
  await sleep(1000);
  const reached = last.filter((id) => B.provider.awareness.getStates().has(id));
  fake.destroy(); // 단언보다 먼저 정리한다 — 실패해도 타이머 · 연결이 남아 시험 프로세스가 멈추지 않게
  A.provider.destroy();
  B.provider.destroy();
  assert.deepEqual(reached, [], `지운 뒤 새 id 가 ${reached.length}개 닿았다`);
});

test("3차 F2 재점검: 종류 번호를 길게 늘여 쓴 큰 접속자 표시 메시지는 연결을 끊는다", { timeout: 15000 }, async () => {
  const A = client("a", 322);
  assert.ok(await until(() => A.provider.isSynced), `연결 안 됨:\n${output}`);
  // 상한에 걸리면 Hocuspocus 가 그 문서 연결을 닫고 서버 출력에 까닭을 남긴다 (hocuspocus-server.esm.js processMessages)
  const ws = A.provider.configuration.websocketProvider.webSocket;
  const from = output.length;
  // 문서 이름(varString) + 종류 1 을 0x81 0x80 ×9 0x00 으로 (lib0 는 1 로 읽는다) + 64KiB 넘는 진짜 접속자 표시 변경(varUint8Array)
  const req = createRequire(join(FRONTEND, "package.json"));
  const { Awareness, encodeAwarenessUpdate } = req("y-protocols/awareness");
  const fake = new Awareness(new Y.Doc());
  fake.states.set(929001, { user: {}, cursor: null, pad: "x".repeat(70 * 1024) });
  fake.meta.set(929001, { clock: 1, lastUpdated: Date.now() });
  const update = Buffer.from(encodeAwarenessUpdate(fake, [929001]));
  fake.destroy();
  const varUint = (n) => { const out = []; while (n > 0x7f) { out.push(0x80 | (n & 0x7f)); n = Math.floor(n / 128); } out.push(n); return Buffer.from(out); };
  const name = Buffer.from("page-322");
  ws.send(Buffer.concat([varUint(name.length), name, Buffer.from([0x81, ...Array(9).fill(0x80), 0x00]), varUint(update.length), update]));
  try {
    assert.ok(await until(() => output.slice(from).includes("접속자 표시 메시지가 너무 크다"), 5000),
      `긴 꼴로 쓴 큰 메시지가 상한에 걸리지 않았다:\n${output.slice(from)}`);
  } finally {
    A.provider.destroy();
  }
});

test("4차 F6: 객체가 아닌 접속자 상태(글자)는 다른 사람에게 전하지 않는다", { timeout: 15000 }, async () => {
  const req = createRequire(join(FRONTEND, "package.json"));
  const { Awareness, encodeAwarenessUpdate, applyAwarenessUpdate } = req("y-protocols/awareness");
  const A = client("a", 323);
  const B = client("b", 323);
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced), `연결 안 됨:\n${output}`);
  const fake = new Awareness(new Y.Doc());
  fake.states.set(939001, "x".repeat(1000));
  fake.states.set(939002, { user: {}, cursor: null }); // 비교용 — 객체는 전한다
  for (const id of [939001, 939002]) fake.meta.set(id, { clock: 1, lastUpdated: Date.now() });
  applyAwarenessUpdate(A.provider.awareness, encodeAwarenessUpdate(fake, [939001, 939002]), "local");
  const gotObject = await until(() => B.provider.awareness.getStates().has(939002), 3000);
  const gotString = B.provider.awareness.getStates().has(939001);
  fake.destroy();
  A.provider.destroy();
  B.provider.destroy();
  assert.ok(gotObject, "객체 상태가 닿지 않았다 (시험 자체가 동작하지 않는다)");
  assert.equal(gotString, false, "글자 상태가 다른 사람에게 닿았다");
});

test("4차 F10: 소켓 하나에 문서 연결은 4개까지만 실린다", { timeout: 15000 }, async () => {
  const ws = new HocuspocusProviderWebsocket({
    url: `ws://127.0.0.1:${port}/collab`,
    WebSocketPolyfill: class extends WebSocket {
      constructor(u) { super(u, { headers: { cookie: "wiki_session=a", origin: "http://127.0.0.1" } }); }
    },
  });
  const ps = [331, 332, 333, 334, 335].map((n) => new HocuspocusProvider({ websocketProvider: ws, name: `page-${n}`, document: new Y.Doc(), token: "x" }));
  ps.forEach((p) => p.attach()); // 소켓을 함께 쓰는 provider 는 직접 붙인다
  await until(() => ps.filter((p) => p.isSynced).length >= 4, 5000);
  await sleep(1000);
  const synced = ps.filter((p) => p.isSynced).length;
  ps.forEach((p) => p.destroy());
  ws.destroy();
  assert.equal(synced, 4, `한 소켓에 동기화된 문서가 ${synced}개다`);
});

test("4차 F11: 로그인 전 메시지의 문서 이름은 줄바꿈 없이 잘려 로그에 남는다", { timeout: 15000 }, async () => {
  const from = output.length;
  // 로그인한 쿠키는 있어야 WebSocket 으로 바뀐다 (6차 F8). 문서 로그인 확인(Auth 메시지)은 보내지 않는다
  const ws = new WebSocket(`ws://127.0.0.1:${port}/collab`, { headers: { origin: "http://127.0.0.1", cookie: "wiki_session=a" } });
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  const name = Buffer.from("page-1\nFORGED LOG LINE " + "y".repeat(10000));
  const len = []; for (let n = name.length; ; n = Math.floor(n / 128)) { if (n < 128) { len.push(n); break; } len.push(0x80 | (n & 0x7f)); }
  // 종류 0(Sync) 로 1MiB 를 넘겨 Hocuspocus 의 '로그인 전 대기열 초과' 경고가 문서 이름을 찍게 한다
  ws.send(Buffer.concat([Buffer.from(len), name, Buffer.from([0]), Buffer.alloc(1100 * 1024)]));
  await until(() => output.length > from && output.slice(from).includes("FORGED"), 3000);
  ws.close();
  const logged = output.slice(from);
  assert.ok(logged.includes("FORGED"), `경고가 찍히지 않았다 (시험 자체가 동작하지 않는다):\n${logged.slice(0, 300)}`);
  assert.ok(!/\nFORGED/.test(logged), "문서 이름의 줄바꿈이 로그에 그대로 남았다");
  assert.ok(logged.length < 5000, `로그가 ${logged.length}자다`);
});

test("5차 F1: 빈 문단이 아주 많은 채우기도 서버를 멈추지 않는다", { timeout: 30000 }, async () => {
  let go = false;
  const { doc, provider } = client("a", 262, ({ payload }) => { if (payload === "seed:go") go = true; });
  assert.ok(await until(() => provider.isSynced), `연결 안 됨:\n${output}`);
  provider.sendStateless("seed?");
  assert.ok(await until(() => go), "seed:go 를 받지 못했다");
  doc.transact(() => {
    const f = doc.getXmlFragment("default");
    f.insert(0, Array.from({ length: 60000 }, () => new Y.XmlElement("paragraph"))); // 예전 정규식은 이 크기에서 약 7초 멈췄다
    const last = new Y.XmlElement("paragraph");
    last.insert(0, [new Y.XmlText("x")]);
    f.insert(f.length, [last]);
  });
  await sleep(500);
  provider.sendStateless("seed:done"); // 대조(trimTail)가 이 뒤에 돈다
  // 대조가 도는 동안(몇 초) 상태 확인을 거듭 보내 가장 늦은 응답을 잰다
  let took = 0;
  for (const end = Date.now() + 4000; Date.now() < end;) {
    const t0 = Date.now();
    await fetch(`http://127.0.0.1:${port}/healthz`);
    took = Math.max(took, Date.now() - t0);
    await sleep(100);
  }
  provider.destroy();
  assert.ok(took < 2000, `대조 중 서버가 ${took}ms 동안 답하지 않았다`);
});

test("5차 F16: 끊긴 편집자의 참여자 id 를 다른 사람이 가져가지 못한다", { timeout: 15000 }, async () => {
  const req = createRequire(join(FRONTEND, "package.json"));
  const { Awareness, encodeAwarenessUpdate, applyAwarenessUpdate } = req("y-protocols/awareness");
  const A = client("a", 324);
  const B = client("b", 324);
  const C = client("a", 324); // 지켜보는 쪽
  assert.ok(await until(() => A.provider.isSynced && B.provider.isSynced && C.provider.isSynced), `연결 안 됨:\n${output}`);
  const id = A.doc.clientID;
  A.provider.awareness.setLocalState({ user: {}, cursor: null });
  assert.ok(await until(() => C.provider.awareness.getStates().has(id)), "A 의 표시가 닿지 않았다");
  A.provider.destroy();
  assert.ok(await until(() => !C.provider.awareness.getStates().has(id)), "A 가 끊겼는데 표시가 남았다");
  // B 가 A 의 id 로 상태를 보낸다
  const fake = new Awareness(new Y.Doc());
  fake.states.set(id, { user: {}, cursor: null });
  fake.meta.set(id, { clock: 99, lastUpdated: Date.now() });
  applyAwarenessUpdate(B.provider.awareness, encodeAwarenessUpdate(fake, [id]), "local");
  await sleep(1000);
  const taken = C.provider.awareness.getStates().has(id);
  fake.destroy();
  B.provider.destroy();
  C.provider.destroy();
  assert.equal(taken, false, "다른 사람이 끊긴 편집자의 id 를 가져갔다");
});

test("3차 F11: flush 를 몰아 보내도 초안 맡기기는 1초에 한 번으로 합쳐진다", { timeout: 15000 }, async () => {
  const page = 330;
  const got = [];
  const A = client("a", page, ({ payload }) => got.push(payload));
  assert.ok(await until(() => A.provider.isSynced), `연결 안 됨:\n${output}`);
  A.doc.getText("title").insert(0, "x");
  const before = puts[page] ?? 0;
  for (let i = 0; i < 30; i++) A.provider.sendStateless("flush");
  assert.ok(await until(() => got.filter((p) => p === "flush:ok").length === 30, 5000), "flush:ok 를 모두 받지 못했다");
  assert.ok((puts[page] ?? 0) - before <= 3, `맡기기가 ${(puts[page] ?? 0) - before}번 일어났다`);
  A.provider.destroy();
});

test("3차 F9: 대조가 끝난 뒤 남은 예외 시간에 고친 것도 '고친 사람' 으로 남는다", { timeout: 20000 }, async () => {
  const page = 256;
  let go = false;
  const { doc, provider } = client("a", page, ({ payload }) => { if (payload === "seed:go") go = true; });
  assert.ok(await until(() => provider.isSynced), `연결 안 됨:\n${output}`);
  provider.sendStateless("seed?");
  assert.ok(await until(() => go), "seed:go 를 받지 못했다");
  fill(doc, "링크", "https://a.example.com"); // 저장본 그대로
  await sleep(2600); // 맡기기(2초 뒤)가 먼저 대조한다
  doc.getText("title").insert(2, "바꿈"); // 5초 안 · 변경 4개 안
  await sleep(2600);
  provider.destroy();
  await until(() => (contributors[page] ?? []).length > 0, 4000);
  assert.deepEqual(contributors[page] ?? [], [1]);
});

test("6차 F13: 사용자 한 명이 동시에 열 수 있는 문서 연결은 6개까지다", { timeout: 20000 }, async () => {
  const cs = Array.from({ length: 7 }, (_, i) => client("b", 900 + i));
  await until(() => cs.filter((c) => c.provider.isSynced).length >= 6, 8000);
  await sleep(1000);
  const synced = cs.filter((c) => c.provider.isSynced).length;
  cs.forEach((c) => c.provider.destroy());
  assert.equal(synced, 6, `동기화된 연결이 ${synced}개다`);
});

for (const status of [200, 500]) {
  test(`맡기기 응답(${status})을 기다리는 사이 고친 사람도, 맡기지 못한 사람도 기록에 남는다`, async () => {
    const page = String(9000 + status);
    const A = client("a", page);
    await until(() => A.provider.isSynced);
    const held = [];
    slowPut[page] = async (who) => {
      held.push(who);
      A.doc.getText("title").insert(1, "나중"); // 응답을 기다리는 사이에 고친다
      await sleep(300);
      return status;
    };
    A.doc.getText("title").insert(0, "가");
    A.provider.sendStateless("flush");
    try {
      assert.ok(await until(() => contributors[page]?.length, 15000), "다시 맡기지 않았다");
      assert.deepEqual(held, [[1]]);
      assert.deepEqual(contributors[page], [1]);
    } finally {
      A.provider.destroy(); // 실패해도 닫는다 — 열려 있으면 시험이 끝나지 않는다
    }
  });
}
