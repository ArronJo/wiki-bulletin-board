-- 001: 사용자 · 세션 · 최초 등록 토큰 · 감사 로그 (docs/design/04. 데이터 모델.md §3-1 · 3-2 · 3-7 · 3-8)

CREATE TABLE users (
  id                   INTEGER PRIMARY KEY,
  login_id             TEXT    NOT NULL UNIQUE,
  display_name         TEXT    NOT NULL,
  role                 TEXT    NOT NULL CHECK (role IN ('primary-owner', 'owner', 'member')),
  password_hash        TEXT    NOT NULL,
  must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
  failed_login_count   INTEGER NOT NULL DEFAULT 0,
  locked_at            TEXT,
  created_at           TEXT    NOT NULL,
  created_by           INTEGER REFERENCES users(id),
  deleted_at           TEXT,
  deleted_by           INTEGER REFERENCES users(id)
);
-- primary-owner 는 1명
CREATE UNIQUE INDEX users_one_primary_owner ON users(role) WHERE role = 'primary-owner';

CREATE TABLE sessions (
  id_hash      TEXT    PRIMARY KEY,
  user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at   TEXT    NOT NULL,
  last_seen_at TEXT    NOT NULL
);
CREATE INDEX sessions_user ON sessions(user_id);

CREATE TABLE setup_tokens (
  id           INTEGER PRIMARY KEY,
  token_hash   TEXT    NOT NULL,
  issued_at    TEXT    NOT NULL,
  expires_at   TEXT    NOT NULL,
  failed_count INTEGER NOT NULL DEFAULT 0,
  used_at      TEXT,
  revoked_at   TEXT
);

CREATE TABLE audit_logs (
  id             INTEGER PRIMARY KEY,
  at             TEXT    NOT NULL,
  actor_user_id  INTEGER,
  actor_login_id TEXT,
  action         TEXT    NOT NULL,
  target_type    TEXT,
  target_id      TEXT,
  detail_json    TEXT,
  client_ip      TEXT,
  prev_hash      TEXT    NOT NULL,
  hash           TEXT    NOT NULL
);

-- 감사 로그는 추가만 (docs/design/03. 아키텍처.md §7-2)
CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
