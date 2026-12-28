// 공동 편집 동기화 서버 (Hocuspocus). 설명: docs/design/03. 아키텍처.md §10
//
// 하는 일: 같은 페이지를 편집하는 화면끼리 글자 단위 변경(Yjs)을 주고받고, 초안을 FastAPI 에 맡긴다.
// 하지 않는 일: 로그인 · 권한 판정 · 버전 저장 — 모두 FastAPI 가 한다 (판정이 두 곳이 되지 않게).
//
// - 127.0.0.1 에만 연다. 브라우저는 nginx 의 /collab 경로로만 닿는다.
// - FastAPI 내부 API(/internal/collab/*)는 키 폴더의 collab.key 비밀값으로 부른다. 키는 FastAPI 가 기동 때 만든다.
// - 문서 이름은 page-<페이지 id>.

import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Server } from "@hocuspocus/server";
import * as Y from "yjs";

// 콘솔 출력의 글자에서 제어 문자(줄바꿈 포함)를 지우고 길이를 자른다. Hocuspocus 4.8.0 은 로그인 확인 전에 받은 문서 이름을
// 경고 · 오류 줄에 그대로 넣어(최대 약 17MiB, 줄바꿈 포함) run/console.log 를 위조하거나 키울 수 있었다 (보안 점검 4차 F11)
const LOG_ARG_MAX = 2000;
for (const k of ["log", "warn", "error"]) {
  const out = console[k].bind(console);
  console[k] = (...args) => out(...args.map((a) => (typeof a === "string" ? a.replace(/[\x00-\x1f\x7f]/g, " ").slice(0, LOG_ARG_MAX) : a)));
}

const PORT = Number(process.env.WIKI_COLLAB_PORT ?? 8310);
const API = `http://127.0.0.1:${process.env.WIKI_API_PORT ?? 8300}`;
// 키 폴더 (backend/app/config.py 가 정한 곳 — 기동 스크립트가 넘긴다)
const KEY_DIR = process.env.WIKI_KEY_DIR;
if (!KEY_DIR) {
  console.error("WIKI_KEY_DIR 가 없다 — scripts/board-ctl.sh 로 띄운다");
  process.exit(1);
}

let secret = null;
function collabSecret() {
  // FastAPI 가 같은 때 기동하며 만들므로 처음 쓸 때 읽는다
  if (secret === null) {
    const read = readFileSync(join(KEY_DIR, "collab.key"), "utf8").trim();
    // 비어 있거나 짧으면 쓰지 않는다 — 빈 값끼리는 '같다' 가 되어 /kick · /reset 이 비밀값 없이 열린다
    if (read.length < 32) throw new Error("collab.key 가 비어 있거나 너무 짧다");
    secret = read;
  }
  return secret;
}

// ---- 내부 요청 서명 (HMAC-SHA384, CNSA 2.0) — 짝: backend/app/collab_sig.py. 형식을 함께 바꾼다 ----
// collab.key 원문을 보내지 않고 요청마다 서명만 보낸다. 127.0.0.1 포트는 같은 PC 의 다른 계정이 먼저 잡을 수 있어, 원문을 보내면
// 한 번 받아 간 키로 내부 API 를 계속 부를 수 있었다 (보안 점검 4차 F3 · F4, 5차 F4 · F14). 모든 OS 에서 같다.
//   머리글 x-collab-sig: v2.<유닉스 초>.<1회용 값 32자 hex>.<HMAC hex>
//   서명할 글: <방법>\n<경로?질의>\n<초>\n<1회용 값>\n<본문 SHA-384 hex>
const SIG_SKEW_S = 60; //          서명 시각과 받은 시각의 차이 상한 (초)
const SIG_RE = /^v2\.(\d{1,12})\.([0-9a-f]{32})\.([0-9a-f]{96})$/;
const seenNonces = new Map(); //   1회용 값 → 지울 시각(ms). 넣은 순서 = 지울 시각 순서
const sigBase = (method, path, ts, nonce, body) =>
  `${method.toUpperCase()}\n${path}\n${ts}\n${nonce}\n${createHash("sha384").update(body ?? "").digest("hex")}`;
function sign(method, path, body) {
  const ts = Math.floor(Date.now() / 1000);
  const nonce = randomBytes(16).toString("hex");
  return `v2.${ts}.${nonce}.${createHmac("sha384", collabSecret()).update(sigBase(method, path, ts, nonce, body)).digest("hex")}`;
}
function verifySig(header, method, path, body) {
  const m = SIG_RE.exec(typeof header === "string" ? header : "");
  if (!m) return false;
  const now = Date.now();
  if (Math.abs(now / 1000 - Number(m[1])) > SIG_SKEW_S) return false;
  let key;
  try {
    key = collabSecret();
  } catch {
    return false;
  }
  const want = createHmac("sha384", key).update(sigBase(method, path, Number(m[1]), m[2], body)).digest();
  if (!timingSafeEqual(want, Buffer.from(m[3], "hex"))) return false;
  for (const [n, exp] of seenNonces) {
    if (exp > now) break;
    seenNonces.delete(n);
  }
  if (seenNonces.has(m[2])) return false;
  seenNonces.set(m[2], now + 2 * SIG_SKEW_S * 1000);
  return true;
}

async function api(method, path, body) {
  const payload = body === undefined ? undefined : JSON.stringify(body);
  const res = await fetch(API + path, {
    method,
    headers: { "content-type": "application/json", "x-collab-sig": sign(method, path, payload ?? "") },
    body: payload,
  });
  const data = await res.json().catch(() => ({}));
  return { status: res.status, data };
}

// Hocuspocus 메시지 앞머리: 문서 이름(lib0 varString = varUint 길이 + UTF-8) 다음에 종류(varUint)
// lib0 0.2.120 decoding.readVarUint 와 같은 규칙으로 읽는다 — 바이트 수에 상한이 없고(0x80 을 겹쳐 붙인 긴 꼴도 받는다)
// MAX_SAFE_INTEGER 를 넘으면 실패. 예전에는 8바이트까지만 읽어, 긴 꼴로 쓴 종류 번호를 Hocuspocus 는 접속자 표시(1)로
// 읽는데 이 서버는 '모름' 으로 읽어 크기 상한을 건너뛰었다 (보안 점검 3차 F2 재점검). 못 읽으면 -1 — 받지 않는다
function readVarUint(buf, pos) {
  let n = 0, mult = 1;
  while (pos < buf.length) {
    const b = buf[pos++];
    n += (b & 0x7f) * mult;
    if (b < 0x80) return [n, pos];
    if (n > Number.MAX_SAFE_INTEGER) return [-1, pos];
    mult *= 128;
  }
  return [-1, pos];
}
function messageType(buf) {
  const [len, p] = readVarUint(buf, 0);
  if (len < 0 || p + len > buf.length) return -1;
  return readVarUint(buf, p + len)[0];
}

const header = (h, name) => (typeof h?.get === "function" ? h.get(name) : h?.[name]) ?? null;
// 문서 이름은 page-<페이지 id> 한 가지 꼴만 받는다 — 앞에 0 을 붙인 page-01 · page-001 을 받으면 같은 페이지가 이름마다
// 따로 메모리에 열려, 이름으로 하는 끊기(잠금 · 초기화)를 피하고 메모리를 여러 배로 쓰게 할 수 있었다 (보안 점검 3차 F3)
const DOC_RE = /^page-([1-9]\d{0,14})$/;
const pageId = (doc) => {
  const m = typeof doc === "string" && doc.length <= 32 ? DOC_RE.exec(doc) : null;
  // 받은 이름을 오류 글에 넣지 않는다 — 로그인 전에도 오는 값이라 줄바꿈으로 로그를 위조하거나 수 MB 씩 로그를 키울 수 있었다 (3차 F8)
  if (!m) throw new Error("알 수 없는 문서 이름");
  return Number(m[1]);
};

const epochs = new Map(); //       문서 → 불러올 때의 epoch (저장할 때 함께 보낸다)
const contributors = new Map(); // 문서 → 마지막 저장 뒤 고친 사용자 id
const saving = new Map(); // 문서 → 지금 저장 중인 사람 {userId, name} (저장 알림, FR-21-6)
// 참여자 색 — 사용자 번호로 정한다. 화면 사본: frontend/src/app/(wiki)/pages/[id]/edit/page.tsx COLORS (자기 커서 색, 같은 순서)
const PEER_COLORS = ["#2563eb", "#db2777", "#16a34a", "#ea580c", "#7c3aed", "#0891b2", "#ca8a04", "#dc2626"];
const peerColor = (id) => PEER_COLORS[(Number(id) || 0) % PEER_COLORS.length];
// awareness clientId → 처음 보낸 사용자 id — 남의 참여자 상태를 고치지 못하게 (F13). 연결이 끊겨도 문서가 메모리에서 내려갈
// 때까지 둔다 — 예전에는 socketId 로 두고 끊길 때 풀어, 다른 편집자가 그 id 를 가져가 남의 표시를 숨길 수 있었다 (보안 점검 5차 F16)
const awarenessOwners = new Map();
const docClientIds = new Map(); //  문서 → 그 문서에서 주인을 정한 clientId 들 (문서를 내릴 때 주인 표를 지운다)
// WebSocket → 그 소켓이 지금까지 처음 받아 간 clientId 수 — 지워도 줄지 않는다 (3차 F2 재점검).
// socketId 로 세지 않는다: 소켓 하나에 문서 연결 여럿이 실리고, 그중 하나가 닫힐 때마다 onDisconnect 가 불려 socketId 로 센
// 값을 지우면 상한이 처음으로 돌아갔다 (4차 F5). 소켓 객체를 열쇠로 둔 WeakMap 이라 소켓이 사라지면 함께 사라진다
const claimedIds = new WeakMap();
// 화면 하나(탭 하나)는 clientId 를 하나 쓴다. 새로 고침 · 다시 연결을 감안해 넉넉히 둔다. 넘는 id 는 받지 않는다 —
// 메시지 하나에 수백만 개를 넣어 서버 메모리를 다 쓰게 할 수 있었다 (3차 F2).
// 상한은 연결이 '지금 가진' 수가 아니라 '지금까지 받아 간' 수로 센다. 지금 가진 수로 세면 id 를 지울 때마다 자리가 비어,
// 만들고 지우기를 되풀이해 상한 없이 새 id 를 넣을 수 있었다 (재점검에서 확인)
const AWARENESS_IDS_PER_SOCKET = 8;
// y-protocols 1.0.7 Awareness 는 지운 clientId 의 기록(meta: clock · 받은 시각)을 문서가 메모리에 있는 동안 지우지 않는다.
// 연결을 새로 맺으며 id 를 바꾸면 위 상한을 거쳐도 기록이 쌓이므로, 문서 하나가 가진 기록이 이만큼이면 새 id 를 받지 않는다.
// 기록을 지워서 줄이지 않는다 — Hocuspocus 가 뒤에 보낼 알림이 그 기록을 읽어, 지우면 서버가 죽었다 (4차 F2).
// 문서를 메모리에서 내리면 기록도 함께 사라지고 다시 받는다. 넘으면 그 뒤에 들어온 사람의 커서만 보이지 않고 편집은 된다
const AWARENESS_META_MAX = 1024;
// 소켓(WebSocket) 하나에 실을 수 있는 문서 연결 수. 화면은 편집 페이지마다 소켓을 하나 열어 문서 하나만 싣는다.
// 상한이 없으면 한 소켓에 연결을 여럿 실어, 변경 하나를 연결 수만큼 복사해 보내게 할 수 있었다 (보안 점검 4차 F10)
const CONNECTIONS_PER_SOCKET = 4;
// 소켓의 요청 객체 → { n: 지금 잡은 연결 수 }. WeakMap 이라 소켓이 사라지면 함께 사라진다 — socketId 로 센 Map 은
// 로그인 확인 중에 소켓을 닫으면 onDisconnect 가 불리지 않아 끝까지 남았다 (보안 점검 5차 F2)
const socketSlots = new WeakMap();
// 메시지 종류별 크기 상한 (3차 F2 · F11). 동기화(Sync) 메시지만 초안 전체가 오므로 WS_MAX_PAYLOAD 까지 받는다.
// 접속자 표시(awareness)는 커서 위치 · 이름 정도라 수백 바이트, 상태 없는 알림(stateless)은 "seed?" · "flush" 같은 짧은 글자다
const AWARENESS_MSG_MAX = 64 * 1024;
const STATELESS_MSG_MAX = 1024;
const MSG_AWARENESS = 1; //        Hocuspocus MessageType (4.8.0 dist: Awareness = 1, Stateless = 5)
const MSG_STATELESS = 5;
const MSG_SYNC = 0;
const MSG_SYNC_REPLY = 4; //  SyncReply — Hocuspocus 가 Sync 와 똑같이 문서에 반영한다. 상한 계산에서 빠지면 상한을 피해 갔다 (6차 F2)
// 사용자 한 명이 동시에 열 수 있는 문서 연결 수 · 이 서버가 메모리에 둘 수 있는 문서 수. 문서마다 · 소켓마다의 상한만 있으면
// 한 사람이 큰 문서를 수십 개 열어 서버 메모리를 다 쓰게 할 수 있었다 (6차 F13). 화면은 편집 탭마다 연결 하나를 쓴다
const CONNECTIONS_PER_USER = 6;
const DOCUMENTS_MAX = 300;
// 사용자 id → 로그인 확인을 마쳤지만 아직 연결되지 않은 수. 연결된 수는 열린 연결을 세어 얻는다 — 따로 센 값은 연결 준비가
// 실패해 onDisconnect 가 불리지 않으면 줄지 않아 그 사람을 계속 막는다. 이 값도 같은 까닭으로 10초 뒤에는 저절로 푼다
const pendingConns = new Map();
function userConnections(uid) {
  let n = pendingConns.get(uid) ?? 0;
  server.hocuspocus.documents.forEach((d) => d.getConnections().forEach((c) => { if (c.context?.user?.id === uid) n += 1; }));
  return n;
}
function holdPending(uid) {
  pendingConns.set(uid, (pendingConns.get(uid) ?? 0) + 1);
  let done = false;
  const free = () => {
    if (done) return;
    done = true;
    const n = (pendingConns.get(uid) ?? 1) - 1;
    if (n > 0) pendingConns.set(uid, n); else pendingConns.delete(uid);
  };
  setTimeout(free, 10_000).unref();
  return free;
}
const discard = new Set(); //      버려진 초안 — 메모리에서 내릴 때 저장하지 않는다
// 문서 → 마지막으로 맡긴 뒤 받은 동기화 바이트 합. 맡기기(최대 10초 간격) 전에 큰 변경을 몰아 보내 메모리를 다 쓰게 할 수
// 있었다 (보안 점검 5차 F7). 넘으면 그 문서를 버리고 연결을 끊는다 — 초안 상한(16MiB)의 두 배는 정상 편집으로 닿지 않는다
const sinceStore = new Map();
const SINCE_STORE_MAX = 34 * 1024 * 1024; // 아래 WS_MAX_PAYLOAD(17MiB) 의 두 배
const needsSeed = new Set(); //    저장된 초안이 없어 첫 화면이 마지막 저장 버전으로 채워야 하는 문서
const seeder = new Map(); //       문서 → { connection, userId, at } 채우는 중인 화면 (한 명만 채운다 — 둘이 채우면 내용이 겹친다)
const SEED_TIMEOUT_MS = 5000; //   채우던 화면이 그 사이 끊겼으면 다른 화면에게 넘긴다
// 채우기로 보아 '고친 사람' 에서 빼는 변경 수 — 본문 채우기 · 제목 넣기에 몇 개면 된다. 그 뒤의 변경은 고친 것으로 센다 (보안 점검 F25)
const SEED_UPDATES_MAX = 4;
// ---- 채우기 대조 (보안 점검 F25 남은 한계) ----
// 채운 화면이 마지막 저장본이 아닌 내용을 넣으면 '고친 사람' 으로 센다. 저장본에 남는 것을 모두 비교한다 — 글자 · 구조 ·
// 노드 속성 · 서식(mark)과 그 속성. 예전에는 서식 · 정렬 · 표 칸 · 이미지 크기를 보지 않아, 그것만 바꾼 편집이 기록에 남지 않았다 (4차 F12).
// 비교할 속성 = 저장할 때 남기는 속성. 사본: backend/app/content.py NODES · MARKS (화면만 쓰는 rel · class 등은 저장되지 않아 뺀다)
// 값이 없음 · null · 빈 글자 · 편집기 기본값(아래 SEED_DEFAULTS)은 같게 본다 — 기본값이 한쪽에만 적혀 정상 채우기를 잘못 세지 않게
const SEED_ATTRS = {
  paragraph: ["textAlign"], heading: ["level", "textAlign"], orderedList: ["start"], codeBlock: ["language"],
  table: ["borderless"], tableHeader: ["colspan", "rowspan", "colwidth"], tableCell: ["colspan", "rowspan", "colwidth"],
  image: ["src", "alt", "title", "width", "caption", "borderColor", "borderWidth", "imageAlign"],
  linkCard: ["href"], linkInline: ["href"], googleMap: ["q", "zoom", "image", "address"], callout: ["kind"],
  fileAttachment: ["src", "name", "size"],
  // 서식(mark)
  link: ["href", "target"], textStyle: ["color", "fontSize"], highlight: ["color"],
};
const SEED_DEFAULTS = { colspan: 1, rowspan: 1, start: 1 }; // @tiptap 3.34 표 칸 · 번호 목록의 기본값
const attrPart = (type, get) => (SEED_ATTRS[type] ?? []).map((k) => {
  const v = get(k);
  return `${k}=${v === undefined || v === null || v === "" || SEED_DEFAULTS[k] === v ? "" : JSON.stringify(v)}`;
}).join(",");
// 서식 목록 → 비교용 글자 (이름순). marks: [{ type, attrs }]
const marksPart = (marks) => marks.map((m) => `${m.type}{${attrPart(m.type, (k) => m.attrs?.[k])}}`).sort().join("");

// 자식 목록 → 비교용 글자. 서식이 같은 이웃 글자 조각은 하나로 합친다 — 같은 글이 저장본과 초안에서 다르게 나뉘어도 같게
function joinKids(items) {
  const out = [];
  let run = null;
  for (const it of items) {
    if (typeof it === "string") {
      if (run) out.push(`${run.t}[${run.m}]`), (run = null);
      out.push(it);
    } else if (run && run.m === it.m) run.t += it.t;
    else {
      if (run) out.push(`${run.t}[${run.m}]`);
      run = { ...it };
    }
  }
  if (run) out.push(`${run.t}[${run.m}]`);
  return out.join("");
}

/** 저장본(ProseMirror JSON) → 비교용 글자. 글자 노드는 { t, m } 로 돌려 부모가 합친다 */
function canonJson(n) {
  if (!n || typeof n !== "object") return "";
  if (n.type === "text") return { t: String(n.text ?? ""), m: marksPart((n.marks ?? []).filter((m) => m?.type)) };
  const kids = joinKids((n.content ?? []).map(canonJson));
  return n.type === "doc" ? kids : `<${n.type}{${attrPart(n.type, (k) => n.attrs?.[k])}}${kids}>`;
}

/** 공동 초안(Yjs XmlFragment) → 비교용 글자. canonJson 과 같은 모양 (y-prosemirror 는 서식을 이름 → 속성 객체로 둔다) */
function canonY(x) {
  if (x instanceof Y.XmlText) {
    return joinKids(x.toDelta().filter((op) => typeof op.insert === "string")
      .map((op) => ({ t: op.insert, m: marksPart(Object.entries(op.attributes ?? {}).map(([type, attrs]) => ({ type, attrs }))) })));
  }
  const kids = joinKids(x.toArray().map(canonY));
  if (x instanceof Y.XmlFragment && !(x instanceof Y.XmlElement)) return kids;
  return `<${x.nodeName}{${attrPart(x.nodeName, (k) => x.getAttribute(k))}}${kids}>`;
}

// 문서 끝의 빈 문단은 비교에서 뺀다 — 편집기(@tiptap TrailingNode)가 표 · 코드 블록 등으로 끝나는 문서 끝에 빈 문단을 붙여,
// 열기만 해도 저장본과 달라 '고친 사람' 으로 남았다 (2026-12-15 브라우저 실측)
// 정규식을 쓰지 않는다 — /(…)+$/ 는 빈 문단이 수십만 개면 되짚기가 폭발해 서버가 몇 시간 멈췄다 (보안 점검 5차 F1)
const EMPTY_PARA = "<paragraph{textAlign=}>";
const trimTail = (c) => {
  let end = c.length;
  while (end >= EMPTY_PARA.length && c.startsWith(EMPTY_PARA, end - EMPTY_PARA.length)) end -= EMPTY_PARA.length;
  return c.slice(0, end);
};

const seedChecked = new Set(); //   이번 채우기를 이미 대조한 문서

/** 채운 내용이 저장본과 다르면 채운 사람을 '고친 사람' 에 넣는다. 저장본을 못 받으면 넣는다 (기록이 빠지는 쪽보다 낫다) */
async function verifySeed(documentName, document, userId) {
  if (seedChecked.has(documentName) || userId === undefined) return;
  seedChecked.add(documentName);
  let same = false;
  try {
    const r = await api("GET", `/internal/collab/${pageId(documentName)}/saved`);
    if (r.status === 200) {
      const body = trimTail(canonJson(r.data.body)) === trimTail(canonY(document.getXmlFragment("default")));
      const t = document.getText("title").toString();
      same = body && (t === "" || t === r.data.title); // 새 페이지의 임시 제목은 화면이 비워 둔다
    }
  } catch {
    same = false;
  }
  if (!same) {
    contributors.get(documentName)?.add(userId);
    // 그 뒤 변경이 없으면 맡길 일이 없어 기록이 FastAPI 에 가지 않는다 — 바로 맡긴다
    await store(documentName, document).catch(() => {});
  }
}

const seededUsers = new Map(); //  문서 → 이번에 불러온 뒤 채우기 예외를 이미 받은 사용자 id — 새 연결로 예외를 다시 받지 못하게 (F25)
const RECHECK_MS = 30_000; //      열린 연결을 FastAPI 에 다시 확인받는 주기
const RECHECK_BATCH = 2000; //     한 번에 묻는 연결 수 (backend/app/policy.py COLLAB_RECHECK_MAX)
// WebSocket 메시지 하나의 상한. 가장 큰 정상 메시지는 초안 전체를 한 번에 보내는 동기화 메시지로,
// 초안 상한(backend/app/policy.py COLLAB_STATE_MAX_BYTES = 16MiB) + 문서 이름 · 종류 · 길이 머리(수십 바이트)다.
// 1MiB 여유를 둔다. 넘으면 ws 가 메시지를 다 받기 전에 1009(Message Too Big)로 끊는다 — 로그인 확인 전에도 걸린다.
// 지정하지 않으면 ws 기본값 100MiB 가 로그인 확인 전 연결에도 걸려, 인증 없이 연결마다 100MiB 씩 메모리를 붙잡을 수 있었다.
// 정책값(COLLAB_STATE_MAX_BYTES)을 바꾸면 이 값도 함께 본다
const WS_MAX_PAYLOAD = 17 * 1024 * 1024;
// 로그인 확인 전에 쌓아 두는 메시지 총량 (Hocuspocus 기본 5MiB). 확인 전에 화면이 보내는 것은
// 동기화 시작(상태 벡터) · 접속자 표시 · 확인 중에 친 글자 정도라 수 KB 다. 넘으면 Hocuspocus 가 연결을 끊는다
const PREAUTH_QUEUE_MAX = 1024 * 1024;

// 로그에 남길 오류 요약 — 줄바꿈을 그대로 찍지 않게 JSON 문자열로 감싸고 길이를 자른다 (요청 값이 섞일 수 있어 로그 줄 위조 방지).
// 비밀값(collab.key · 쿠키)은 오류 객체에 넣지 않으므로 여기로 오지 않는다
const brief = (e) => JSON.stringify(String(e?.stack ?? e)).slice(0, 2000);

// 처리되지 않은 Promise 거절 — Node 15+ 기본값은 프로세스 종료다. Hocuspocus 는 HTTP · 업그레이드 리스너(async)에서
// 훅 오류를 다시 던지는데 그 Promise 를 아무도 기다리지 않는다. 요청 하나의 오류로 이 서버가 내려가면 board-ctl.sh 가
// nginx · Next.js · FastAPI 까지 모두 내린다 (보안 점검 F1). 이런 거절은 요청 하나에 묶인 비동기 오류라 다른 연결 ·
// 문서 상태를 반쯤 바꾼 채 남기지 않으므로, 기록만 하고 계속 돈다.
process.on("unhandledRejection", (reason) => {
  console.error(`[collab] 처리되지 않은 비동기 오류 (서버는 계속 실행) ${brief(reason)}`);
});
// 잡히지 않은 동기 예외는 어느 코드가 어디서 멈췄는지 알 수 없다 — 문서 · 연결 상태가 반쯤 바뀐 채일 수 있어
// 계속 돌리면 초안을 잘못 저장할 수 있다. 기록한 뒤 종료한다 (Node 기본 동작과 같은 종료코드 1).
process.on("uncaughtException", (e) => {
  console.error(`[collab] 잡히지 않은 예외 — 종료한다 ${brief(e)}`);
  process.exit(1);
});

// 화면이 보낸 커서 위치(Yjs 상대 위치)를 정해진 꼴로 다시 만든다. 다른 꼴(빈 객체 · anchor 없음 등)을 그대로 넘기면
// 다른 편집자 화면의 y-tiptap 이 위치를 읽다 예외를 내고 남의 수정을 화면에 반영하지 못했다 (보안 점검 3차 F10)
const relId = (v) => (v && typeof v === "object" && Number.isSafeInteger(v.client) && v.client >= 0
  && Number.isSafeInteger(v.clock) && v.clock >= 0 ? { client: v.client, clock: v.clock } : null);
function relPos(p) {
  if (!p || typeof p !== "object") return null;
  const type = relId(p.type), item = relId(p.item);
  const tname = typeof p.tname === "string" && p.tname.length <= 64 ? p.tname : null;
  if (!type && !item && !tname) return null;
  return { type, tname, item, assoc: Number.isInteger(p.assoc) && p.assoc < 0 ? -1 : 0 };
}
function cleanCursor(c) {
  if (!c || typeof c !== "object") return null;
  const anchor = relPos(c.anchor), head = relPos(c.head);
  return anchor && head ? { anchor, head } : null;
}

// 저장 직전 맡기기(flush) — 문서마다 한 번에 하나만, 앞의 것과 FLUSH_GAP_MS 이상 띄워 돌린다. 겹쳐 온 요청은 진행 중인 결과를
// 같이 받는다. 예전에는 20바이트짜리 요청마다 초안 전체(최대 16MiB)를 인코딩해 FastAPI 에 보내, 몰아 보내면 메모리가 바닥나고
// DB 쓰기가 밀렸다 (보안 점검 3차 F11)
const FLUSH_GAP_MS = 1000;
const SAVED_GAP_MS = 1000;
const savedAt = new WeakMap(); //   연결 → { at: 마지막으로 확인한 시각, pending: 기다리는 알림, timer }
const flushes = new Map(); //       문서 → { running: Promise | null, at: 마지막으로 시작한 시각 }
function flushDocument(documentName, document) {
  const f = flushes.get(documentName) ?? { running: null, at: 0 };
  flushes.set(documentName, f);
  if (f.running) return f.running;
  const wait = Math.max(0, f.at + FLUSH_GAP_MS - Date.now());
  f.running = new Promise((r) => setTimeout(r, wait))
    .then(() => {
      f.at = Date.now();
      return store(documentName, document);
    })
    .finally(() => {
      f.running = null;
    });
  return f.running;
}

// 누군가 새 버전을 저장했다 — 함께 편집 중인 화면들이 저장 기준 버전을 맞추고, 누가 몇 번으로 저장했는지 알린다.
// 번호는 보낸 화면이 정한 값이라 FastAPI 의 마지막 버전과 만든 사람으로 확인한다. 다르면 버린다
// (지어낸 번호로 다른 편집자의 저장 기준 버전을 바꾸거나 거짓 '저장됨' 을 띄우지 못하게, 2026-12-07 보안 점검 L12)
async function announceSaved(payload, documentName, document, user, others) {
  const latest = await api("GET", `/internal/collab/${pageId(documentName)}/latest`);
  if (latest.status !== 200 || latest.data.version !== Number(payload.slice(6)) || latest.data.by !== user?.id) return;
  saving.delete(documentName);
  document.broadcastStateless(payload);
  document.broadcastStateless(
    "save-done:" + JSON.stringify({ name: user?.name ?? "", version: Number(payload.slice(6)) }), others);
}

async function store(documentName, document) {
  if (discard.has(documentName) || !epochs.has(documentName)) return "skipped";
  // 보낼 만큼을 먼저 비운다 — 응답을 기다리는 사이 들어온 수정은 다음에 맡길 몫이다 (응답 뒤에 지우면 그 사람 · 그 바이트가 빠졌다)
  const who = [...(contributors.get(documentName) ?? [])];
  const bytes = sinceStore.get(documentName) ?? 0;
  contributors.get(documentName)?.clear();
  sinceStore.delete(documentName);
  const putBack = () => { // 맡기지 못했다 — 다음에 다시 보낸다
    if (!epochs.has(documentName)) return; // 그 사이 메모리에서 내려갔다
    who.forEach((id) => contributors.get(documentName)?.add(id));
    sinceStore.set(documentName, (sinceStore.get(documentName) ?? 0) + bytes);
  };
  const state = Buffer.from(Y.encodeStateAsUpdate(document)).toString("base64");
  const r = await api("PUT", `/internal/collab/${pageId(documentName)}/state`, {
    epoch: epochs.get(documentName),
    state,
    contributors: who,
  }).catch((e) => {
    putBack();
    throw e;
  });
  if (r.status === 200) return "stored";
  if (r.status === 409 || r.status === 404 || r.status === 413) {
    // 초안이 버려졌거나(되돌리기 포함) 페이지가 휴지통에 갔다 — 옛 내용을 버리고 화면들을 다시 연결시킨다
    // 413: 초안이 상한을 넘었다 (정상 편집으로는 닿지 않는 크기) — 마지막으로 맡긴 초안으로 돌아간다
    console.log(`[collab] ${documentName} ${r.status} ${r.data.code ?? ""} → 연결을 끊고 내린다`);
    discard.add(documentName);
    server.hocuspocus.closeConnections(documentName);
    return "reset";
  }
  putBack();
  throw new Error(`초안 저장 실패 ${documentName}: ${r.status}`); // 던지면 Hocuspocus 가 메모리에 두고 다시 시도한다
}

const server = new Server({
  name: "wiki-collab",
  address: "127.0.0.1",
  port: PORT,
  quiet: true,
  debounce: 2000,
  maxDebounce: 10000,
  // 이름은 @hocuspocus/server 4.8.0 기준: websocketOptions 는 crossws 를 거쳐 ws WebSocketServer 옵션으로 간다
  websocketOptions: { maxPayload: WS_MAX_PAYLOAD },
  maxUnauthenticatedQueueSize: PREAUTH_QUEUE_MAX,

  async onAuthenticate({ requestHeaders, documentName, request }) {
    // 동기화를 시작하기 전에 거른다 — 연결된 뒤 닫으면 이미 동기화가 끝나 있었다. 로그인 확인(await) 전에 자리를 잡아,
    // 여러 연결의 확인이 동시에 진행돼도 상한을 넘지 않게 한다. 실패하면 되돌리고, 연결이 닫히면 onDisconnect 가 되돌린다 (4차 F10)
    // 연결 준비가 실패해 onDisconnect 가 불리지 않으면 그 소켓의 자리 하나가 남지만, 소켓이 닫히면 WeakMap 에서 함께 사라진다
    if (!request) throw new Error("연결 정보가 없다");
    const slot = socketSlots.get(request) ?? { n: 0 };
    socketSlots.set(request, slot);
    if (slot.n >= CONNECTIONS_PER_SOCKET) throw new Error("연결이 너무 많다");
    slot.n += 1;
    const release = () => { slot.n -= 1; };
    // ip: nginx 가 넣은 접속 주소 — FastAPI 가 접속 차단(FR-165)을 이 값으로 본다 (이 서버가 부르는 요청은 127.0.0.1 로 보인다)
    const ip = header(requestHeaders, "x-forwarded-for");
    let r;
    try {
      r = await api("POST", "/internal/collab/auth", {
        page_id: pageId(documentName),
        cookie: header(requestHeaders, "cookie") ?? "",
        origin: header(requestHeaders, "origin"),
        host: header(requestHeaders, "x-forwarded-host") ?? header(requestHeaders, "host"),
        client_ip: ip,
        proxy: header(requestHeaders, "x-wiki-proxy"), // nginx 가 붙인 표 — 맞을 때만 FastAPI 가 ip 를 믿는다 (보안 점검 F38)
      });
      if (r.status !== 200) throw new Error(r.data.message ?? "연결할 수 없습니다.");
      // 버리는 중인 초안이 아직 메모리에 있으면 받지 않는다 — 지금 붙으면 옛 epoch 의 문서에 남아 그 뒤 초안 저장 ·
      // '고친 사람' 기록이 멈췄다. 화면은 다시 붙고, 내려간 뒤에는 새로 불러온다 (보안 점검 5차 F11)
      if (discard.has(documentName) && server.hocuspocus.documents.has(documentName)) throw new Error("초안을 다시 불러오는 중입니다.");
    } catch (e) {
      release();
      throw e;
    }
    // session: 이 연결의 로그인 세션 — 다른 기기 로그인에 밀리면 API 가 /kick 으로 이 값을 보내 그 연결만 끊는다 (FR-158)
    // session · ip 는 열린 연결을 주기적으로 다시 확인받는 데도 쓴다 (recheck)
    const uid = r.data.user_id;
    const loaded = server.hocuspocus.documents;
    if (userConnections(uid) >= CONNECTIONS_PER_USER || (!loaded.has(documentName) && loaded.size >= DOCUMENTS_MAX)) {
      release();
      throw new Error("연결이 너무 많다");
    }
    return { user: { id: uid, name: r.data.display_name }, session: r.data.session, ip, slot, freePending: holdPending(uid) };
  },

  async connected({ context }) {
    context?.freePending?.(); // 이제 열린 연결로 센다
  },

  // WebSocket 으로 바꾸기 전에 로그인 · 출처 · 접속 차단을 확인한다. 확인 전 연결도 메시지 하나(최대 17MiB)를 다 받을 때까지
  // 메모리에 두어, 로그인 없이 연결을 많이 열어 메모리를 붙잡을 수 있었다 (6차 F8). 페이지 권한은 문서를 열 때 onAuthenticate 가 본다
  async onUpgrade({ request, socket }) {
    const h = request.headers;
    let ok = false;
    try {
      const r = await api("POST", "/internal/collab/auth", {
        page_id: null,
        cookie: header(h, "cookie") ?? "",
        origin: header(h, "origin"),
        host: header(h, "x-forwarded-host") ?? header(h, "host"),
        client_ip: header(h, "x-forwarded-for"),
        proxy: header(h, "x-wiki-proxy"),
      });
      ok = r.status === 200;
    } catch {
      ok = false;
    }
    if (ok) return;
    socket.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
    throw null; // Hocuspocus 가 WebSocket 으로 바꾸지 않게 여기서 끝낸다
  },

  async onLoadDocument({ documentName }) {
    discard.delete(documentName);
    const r = await api("GET", `/internal/collab/${pageId(documentName)}/state`);
    if (r.status !== 200) throw new Error(`초안을 불러오지 못했다 ${documentName}: ${r.status}`);
    epochs.set(documentName, r.data.epoch);
    contributors.set(documentName, new Set());
    if (r.data.state) return new Uint8Array(Buffer.from(r.data.state, "base64"));
    needsSeed.add(documentName);
    seedChecked.delete(documentName);
    return undefined;
  },

  async onChange({ context, documentName, socketId, document }) {
    // 첫 화면이 마지막 저장 버전을 채우는 것은 고친 것이 아니다 — 고친 사람으로 넣으면 열기만 해도 초안이 생긴다
    // 채우라고 한 연결의, SEED_TIMEOUT_MS 안의, 처음 SEED_UPDATES_MAX 개 변경만 채우기로 본다 (보안 점검 F25) —
    // 예전에는 같은 사용자의 모든 변경을 시간 안이면 뺐고, 새 연결로 채우기를 다시 받아 계속 고쳐도 기록에 남지 않았다
    const s = seeder.get(documentName);
    // 대조(verifySeed)가 한 번 돌았으면 예외를 끝낸다 — 대조가 통과한 뒤 남은 시간에 고친 것이 기록에 빠졌다 (보안 점검 3차 F9)
    if (needsSeed.has(documentName) && !seedChecked.has(documentName) && s?.exempt && s.socketId === socketId
        && Date.now() - s.at < SEED_TIMEOUT_MS && ++s.updates <= SEED_UPDATES_MAX) {
      // 채우기를 끝냈다고 알리지 않아도(seed:done) 시간이 지나면 대조한다 — 알리지 않고 다른 내용을 넣는 것을 잡는다 (F25)
      if (s.updates === 1) {
        const doc = document;
        setTimeout(() => verifySeed(documentName, doc, s.userId).catch(() => {}), SEED_TIMEOUT_MS);
      }
      return;
    }
    if (context?.user?.id) contributors.get(documentName)?.add(context.user.id);
  },

  async onStoreDocument({ documentName, document }) {
    // 채우기 예외를 쓴 화면이 대조(verifySeed, 시간 뒤 · seed:done) 전에 끊으면 여기서 바로 맡겨지고 문서가 내려가
    // 대조가 할 일이 없어졌다 — 기록 없이 고칠 수 있었다. 맡기기 전에 먼저 대조한다 (보안 점검 2차 F21)
    const s = seeder.get(documentName);
    if (s?.exempt && s.updates > 0 && !seedChecked.has(documentName)) await verifySeed(documentName, document, s.userId);
    await store(documentName, document);
  },

  async onStateless({ payload, documentName, document, connection }) {
    if (payload === "seed?") {
      // 저장된 초안이 없으면 처음 물은 한 화면에게만 마지막 저장 버전으로 채우게 한다
      if (!needsSeed.has(documentName)) return connection.sendStateless("seed:no");
      const s = seeder.get(documentName);
      if (s && s.connection !== connection && Date.now() - s.at < SEED_TIMEOUT_MS) return connection.sendStateless("seed:wait");
      if (s && s.connection === connection) return connection.sendStateless("seed:go"); // 다시 물어도 시간을 늘려 주지 않는다
      const uid = connection.context?.user?.id;
      const used = seededUsers.get(documentName) ?? new Set();
      seededUsers.set(documentName, used);
      // 같은 사용자가 두 번째로 채우면 채우기는 하되 '고친 사람' 예외는 주지 않는다 (F25)
      seeder.set(documentName, { connection, socketId: connection.socketId, userId: uid, at: Date.now(), updates: 0, exempt: !used.has(uid) });
      used.add(uid);
      return connection.sendStateless("seed:go");
    }
    if (payload === "seed:done" && seeder.get(documentName)?.connection === connection) {
      const s = seeder.get(documentName);
      seeder.delete(documentName);
      needsSeed.delete(documentName);
      if (s.exempt && s.updates > 0) await verifySeed(documentName, document, s.userId); // 채우기 예외를 쓴 경우만 (F25)
      return;
    }
    // 저장 알림 (FR-21-6) — 누가 저장하는지 다른 화면에 알린다. 이름은 화면이 보낸 값이 아니라 로그인 확인 결과(context)
    const user = connection.context?.user;
    const others = (c) => c !== connection;
    if (payload === "saving") {
      saving.set(documentName, { userId: user?.id, name: user?.name ?? "" });
      return document.broadcastStateless("saving:" + JSON.stringify({ name: user?.name ?? "" }), others);
    }
    if (payload === "save-failed") {
      saving.delete(documentName);
      return document.broadcastStateless("save-failed:" + JSON.stringify({ name: user?.name ?? "", reason: "failed" }), others);
    }
    if (/^saved:\d+$/.test(payload)) {
      // 저장 한 번에 알림 하나다. 연결마다 SAVED_GAP_MS 에 한 번만 FastAPI 에 확인한다 — 연타하면 조회가 그만큼 늘었다 (3차 후속).
      // 그 사이에 온 알림은 버리지 않고 마지막 것 하나를 간격이 지난 뒤 처리한다 (빠르게 두 번 저장해도 마지막 번호는 전한다)
      const st = savedAt.get(connection) ?? { at: 0, pending: null, timer: null };
      savedAt.set(connection, st);
      const run = (p) => {
        st.at = Date.now();
        return announceSaved(p, documentName, document, user, others).catch(() => {});
      };
      if (st.timer) {
        st.pending = payload;
        return;
      }
      const wait = st.at + SAVED_GAP_MS - Date.now();
      if (wait <= 0) return run(payload);
      st.pending = payload;
      st.timer = setTimeout(() => {
        st.timer = null;
        const p = st.pending;
        st.pending = null;
        if (p) run(p);
      }, wait);
      return;
    }
    if (payload === "flush") {
      // '저장' 직전: 지금까지 고친 사람을 FastAPI 에 넘겨 둔다 (버전 감사 로그의 참여자 목록)
      try {
        const r = await flushDocument(documentName, document);
        // 버린 초안이라 맡기지 않았으면(skipped) 화면이 그 위에 저장하지 않게 reset 으로 알린다 (5차 F11)
        connection.sendStateless(r === "reset" || (r === "skipped" && discard.has(documentName)) ? "flush:reset" : "flush:ok");
      } catch {
        connection.sendStateless("flush:fail");
      }
    }
  },

  async beforeHandleMessage({ update, documentName }) {
    // 종류별 크기 상한을 넘는 메시지는 연결을 끊는다 (예외를 던지면 Hocuspocus 가 그 연결만 닫는다) — 3차 F2 · F11
    const type = messageType(update);
    // 종류를 읽지 못한 메시지는 상한을 따질 수 없으니 받지 않는다 (3차 F2 재점검 — 못 읽으면 상한을 건너뛰었다)
    if (type < 0) throw new Error("메시지 종류를 읽지 못했다");
    if (type === MSG_AWARENESS && update.length > AWARENESS_MSG_MAX) throw new Error("접속자 표시 메시지가 너무 크다");
    if (type === MSG_STATELESS && update.length > STATELESS_MSG_MAX) throw new Error("알림 메시지가 너무 크다");
    if (type === MSG_SYNC || type === MSG_SYNC_REPLY) {
      const n = (sinceStore.get(documentName) ?? 0) + update.length;
      sinceStore.set(documentName, n);
      if (n > SINCE_STORE_MAX) {
        discard.add(documentName);
        server.hocuspocus.closeConnections(documentName);
        throw new Error("맡기지 않은 변경이 너무 크다");
      }
    }
  },

  async beforeHandleAwareness({ context, states, removedClients, socketId, document, connection }) {
    // 참여자 이름 · 커서 이름은 화면이 정해 보내는 값(awareness)이라 다른 사람 이름으로 바꿔 보낼 수 있었다 (보안 점검 F13).
    // 보낸 연결의 로그인 확인 결과(context.user)로 이름을 덮어쓴다. 처음 보낸 연결의 것이 아닌 clientId 는 고치거나 지우지 못한다
    if (!context?.user) return; // 서버 내부 쓰기
    const mine = awarenessOwners;
    const me = context.user.id;
    const ids = docClientIds.get(document?.name) ?? new Set();
    if (document?.name) docClientIds.set(document.name, ids);
    const sock = connection?.webSocket;
    if (!sock) { // 소켓을 모르면 상한을 셀 수 없다 — 받지 않는다 (Hocuspocus 4.8.0 은 연결에서 온 메시지에 늘 connection 을 준다)
      states.clear();
      removedClients.clear();
      return;
    }
    let claimed = claimedIds.get(sock) ?? 0;
    const meta = document?.awareness?.meta;
    for (const [clientId, st] of states) {
      const owner = mine.get(clientId);
      if (owner !== undefined && owner !== me) {
        states.delete(clientId); // 남의 clientId 로 보낸 상태
        continue;
      }
      if (owner === undefined && claimed >= AWARENESS_IDS_PER_SOCKET) {
        states.delete(clientId); // 이 연결이 받아 갈 수 있는 id 수를 넘었다 (3차 F2)
        continue;
      }
      if (owner === undefined && meta && !meta.has(clientId) && meta.size >= AWARENESS_META_MAX) {
        states.delete(clientId); // 이 문서가 가질 수 있는 기록 수를 넘었다 (4차 F2)
        continue;
      }
      // 상태는 객체만 받는다. 글자 · 숫자 · 배열은 아래 거르기를 지나 그대로 퍼졌고, Hocuspocus 는 상태를 { ...값 } 으로 펼쳐
      // 글자 하나마다 속성을 만든다 — 64K 글자 상태 몇 개로 커서 이동마다 수십만 개를 만들게 할 수 있었다 (4차 F6)
      if (!st || typeof st !== "object" || Array.isArray(st)) {
        states.delete(clientId);
        continue;
      }
      if (owner === undefined) claimed += 1;
      mine.set(clientId, me);
      ids.add(clientId);
      // 화면이 정할 수 있는 것은 커서 위치(cursor)뿐이다. 이름 · 색은 로그인 확인 결과로 서버가 정하고, 그 밖의 칸은 버린다
      // (보안 점검 F13 남은 한계 — 예전에는 이름만 덮어써서 색 등 다른 칸은 화면이 보낸 값 그대로 나갔다)
      for (const k of Object.keys(st)) if (k !== "user" && k !== "cursor") delete st[k];
      if (st.user !== undefined) st.user = { name: context.user.name, color: peerColor(context.user.id) };
      if (st.cursor !== undefined) st.cursor = cleanCursor(st.cursor); // 3차 F10
    }
    claimedIds.set(sock, claimed);
    for (const clientId of [...removedClients]) {
      if (mine.get(clientId) !== me) removedClients.delete(clientId); // 주인은 남겨 둔다 — 같은 사람만 다시 쓴다
    }
  },

  async onDisconnect({ documentName, context, document, socketId }) {
    if (context?.slot && !context.slotFreed) {
      context.slotFreed = true;
      context.slot.n -= 1;
    }
    // 저장하던 사람의 연결이 끊겼다 — 기다리는 화면들에 알린다 (저장이 됐는지는 버전 이력으로 확인)
    const s = saving.get(documentName);
    if (s && context?.user?.id === s.userId) {
      saving.delete(documentName);
      document?.broadcastStateless("save-failed:" + JSON.stringify({ name: s.name, reason: "disconnected" }));
    }
  },

  async afterUnloadDocument({ documentName }) {
    saving.delete(documentName);
    epochs.delete(documentName);
    contributors.delete(documentName);
    needsSeed.delete(documentName);
    seeder.delete(documentName);
    seededUsers.delete(documentName);
    seedChecked.delete(documentName);
    flushes.delete(documentName);
    sinceStore.delete(documentName);
    docClientIds.get(documentName)?.forEach((id) => awarenessOwners.delete(id));
    docClientIds.delete(documentName);
  },

  async onRequest({ request, response }) {
    // 요청 줄의 주소가 깨졌으면(예: "//collab:x" 는 포트가 x 인 주소로 읽혀 new URL 이 던진다) 400 으로 끝낸다.
    // 던지게 두면 Hocuspocus 가 다시 던지고 아무도 받지 않아 프로세스가 내려갔다 (보안 점검 F1)
    let url;
    try {
      url = new URL(request.url ?? "/", "http://127.0.0.1");
    } catch {
      response.writeHead(400, { "content-type": "text/plain" });
      response.end("bad request");
      throw null;
    }
    try {
      return await route(request, response, url);
    } catch (e) {
      if (e === null) throw null; // 정상 종료 신호 (아래 route 가 응답을 끝냈다)
      console.error(`[collab] 요청 처리 오류 ${brief(e)}`);
      if (!response.headersSent) response.writeHead(500);
      response.end();
      throw null;
    }
  },
});

// HTTP 요청 처리 — onRequest 가 주소를 확인한 뒤 부른다. 응답을 끝냈으면 null 을 던져 Hocuspocus 의 다음 처리로 넘기지 않는다
async function route(request, response, url) {
  if (url.pathname === "/healthz") {
    // API 서버가 상태를 물을 때 (로그인 화면 서버 상태, FR-133). 127.0.0.1 에서만 듣는다
    response.writeHead(200, { "content-type": "application/json" });
    response.end('{"ok":true}');
    throw null;
  }
  if (url.pathname === "/kick") {
    // docs: 프로젝트를 내보내거나 가져오는 동안 잠갔다 — 그 페이지 연결을 끊는다. 초안은 버리지 않고 맡긴다 (FR-127)
    // sessions: 다른 기기 로그인에 밀려 끊긴 세션 — 그 세션의 연결만 끊는다. 새로 로그인한 기기의 연결은 그대로 (FR-158)
    let docs = [];
    let sessions = [];
    const chunks = [];
    let size = 0;
    if (request.method === "POST") {
      for await (const chunk of request) {
        size += chunk.length;
        if (size > 4_000_000) break;
        chunks.push(chunk);
      }
    }
    const rawBuf = Buffer.concat(chunks);
    const ok = request.method === "POST" && size <= 4_000_000
      && verifySig(request.headers["x-collab-sig"], "POST", url.pathname + url.search, rawBuf);
    if (ok) {
      const raw = rawBuf.toString("utf8");
      try {
        const body = JSON.parse(raw);
        docs = (body.docs ?? []).filter((d) => typeof d === "string" && DOC_RE.test(d));
        sessions = (body.sessions ?? []).filter((x) => typeof x === "string" && /^[0-9a-f]{64}$/.test(x));
      } catch {
        docs = [];
        sessions = [];
      }
      for (const d of docs) server.hocuspocus.closeConnections(d);
      if (sessions.length) {
        const gone = new Set(sessions);
        server.hocuspocus.documents.forEach((document) => {
          document.getConnections().forEach((connection) => {
            if (gone.has(connection.context?.session)) connection.close();
          });
        });
      }
    }
    response.writeHead(ok ? 200 : 403, { "content-type": "application/json" });
    response.end(ok ? JSON.stringify({ ok: true, docs: docs.length, sessions: sessions.length }) : "");
    throw null;
  }
  if (url.pathname !== "/reset") return;
  const ok = request.method === "POST" && verifySig(request.headers["x-collab-sig"], "POST", url.pathname + url.search, "");
  const doc = url.searchParams.get("doc") ?? "";
  if (ok && DOC_RE.test(doc)) {
    discard.add(doc);
    server.hocuspocus.closeConnections(doc);
    response.writeHead(200, { "content-type": "application/json" });
    response.end('{"ok":true}');
  } else {
    response.writeHead(403);
    response.end();
  }
  throw null; // 이 요청은 여기서 끝낸다 (Hocuspocus 의 다음 처리로 넘기지 않음)
}

// 열린 연결 다시 확인 — 연결할 때 한 번만 확인하면, 그 뒤 로그아웃 · 세션 만료 · 계정 잠금/삭제 · 편집 권한 회수 ·
// 개인 스페이스로 옮김 · 접속 차단이 열린 연결에 닿지 않는다 (계속 읽고 초안에 쓸 수 있다). 판정은 FastAPI 가 한다.
// FastAPI 에 닿지 않으면 이번 회차는 건너뛴다 (재시작 중에 편집 화면을 모두 끊지 않게) — 저장 · 보기는 API 가 따로 막는다.
let rechecking = false;
async function recheck() {
  if (rechecking) return;
  rechecking = true;
  try {
    const open = [];
    server.hocuspocus.documents.forEach((document, name) => {
      const m = DOC_RE.exec(document.name ?? name ?? "");
      if (!m) return;
      document.getConnections().forEach((connection) => {
        const session = connection.context?.session;
        if (typeof session !== "string") return connection.close(); // 확인할 수 없는 연결은 두지 않는다
        open.push({ connection, item: { page_id: Number(m[1]), session, client_ip: connection.context?.ip ?? null } });
      });
    });
    for (let i = 0; i < open.length; i += RECHECK_BATCH) {
      const part = open.slice(i, i + RECHECK_BATCH);
      const r = await api("POST", "/internal/collab/recheck", { items: part.map((x) => x.item) });
      if (r.status !== 200 || !Array.isArray(r.data.close)) continue;
      for (const n of r.data.close) part[n]?.connection.close();
    }
  } catch (e) {
    console.log(`[collab] 연결 다시 확인 실패: ${e?.message ?? e}`);
  } finally {
    rechecking = false;
  }
}
setInterval(recheck, RECHECK_MS).unref();

await server.listen();
console.log(`[collab] 127.0.0.1:${PORT} · api ${API}`);
