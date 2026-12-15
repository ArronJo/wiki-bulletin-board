-- primary-owner 는 잠그지 않고 다음 로그인 시도까지 기다리게 한다 (docs/design/01 FR-68-2)
ALTER TABLE users ADD COLUMN login_retry_after TEXT;
