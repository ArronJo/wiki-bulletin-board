// 소개 영상 녹화 시나리오 — Playwright(MCP browser_run_code) 로 시험용 빈 위키(배포본)를 조작하며 녹화한다. 설명: docs/manual/00. 목차.md §4
// 비밀번호 자리는 시험 위키에서 정한 값으로 바꿔 쓴다 (운영 위키 계정을 쓰지 않는다)
async (page) => {
  const browser = page.context().browser();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, recordVideo: { dir: '.playwright-mcp/video', size: { width: 1280, height: 720 } } });
  await ctx.addInitScript(() => {
    const put = () => {
      if (document.getElementById('__cap')) return;
      const st = document.createElement('style');
      st.textContent = `#__cap{position:fixed;left:50%;top:62px;pointer-events:none;transform:translateX(-50%);z-index:2147483647;max-width:1100px;
        background:rgba(11,35,64,.92);color:#fff;font:600 19px/1.45 'Pretendard Variable',Pretendard,'Apple SD Gothic Neo',sans-serif;
        padding:12px 26px;border-radius:14px;box-shadow:0 8px 24px rgba(0,0,0,.25);text-align:center;transition:opacity .3s;letter-spacing:-.01em}
        #__cap b{color:#FF9900;margin-right:10px}#__cap:empty{opacity:0}
        #__cur{position:fixed;z-index:2147483646;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:rgba(255,153,0,.35);
        border:2px solid #FF9900;pointer-events:none;transition:left .5s ease,top .5s ease,transform .15s;left:-50px;top:-50px}
        #__cur.down{transform:scale(.7);background:rgba(255,153,0,.7)}`;
      document.documentElement.appendChild(st);
      const c = document.createElement('div'); c.id = '__cap'; document.documentElement.appendChild(c);
      const u = document.createElement('div'); u.id = '__cur'; document.documentElement.appendChild(u);
      let s = null, pos = null;
      try { s = sessionStorage.getItem('__capText'); pos = sessionStorage.getItem('__curPos'); } catch {}
      if (s) c.innerHTML = s;
      if (pos) { const [x, y] = pos.split(','); u.style.left = x + 'px'; u.style.top = y + 'px'; }
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', put); else put();
  });
  const p = await ctx.newPage();
  const W = (ms) => p.waitForTimeout(ms);
  const cap = async (html) => { await p.evaluate((h) => { try { sessionStorage.setItem('__capText', h); } catch {} const c = document.getElementById('__cap'); if (c) c.innerHTML = h; }, html).catch(() => {}); };
  const click = async (loc) => {
    await loc.waitFor({ state: 'visible', timeout: 10000 });
    const b = await loc.boundingBox();
    const x = Math.round(b.x + b.width / 2), y = Math.round(b.y + b.height / 2);
    await p.evaluate(([x, y]) => { try { sessionStorage.setItem('__curPos', x + ',' + y); } catch {} const u = document.getElementById('__cur'); if (u) { u.style.left = x + 'px'; u.style.top = y + 'px'; } }, [x, y]);
    await W(650);
    await p.evaluate(() => document.getElementById('__cur')?.classList.add('down'));
    await W(150);
    await p.evaluate(() => document.getElementById('__cur')?.classList.remove('down'));
    await loc.click();
  };
  const log = [];
  const card = (inner) => `<html><head><meta charset="utf-8"></head><body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:linear-gradient(140deg,#08192B,#0B2340 46%,#123054);font-family:'Apple SD Gothic Neo',sans-serif;color:#fff"><div style="text-align:center">${inner}</div></body></html>`;
  try {
    await p.setContent(card(`<div style="color:#FF9900;letter-spacing:.25em;font-weight:700;font-size:18px">WIKI</div><div style="font-size:54px;font-weight:800;margin-top:14px">사내 지식을 한 곳에</div><div style="font-size:24px;color:#A9BED6;margin-top:16px">위키 소개 — 1분 둘러보기</div>`));
    await W(3500);
    log.push('login');
    await p.goto('http://localhost:3300/login'); await W(800);
    await cap('<b>로그인</b>관리자에게 받은 아이디와 비밀번호로 로그인합니다');
    await click(p.getByLabel('아이디', { exact: true }));
    await p.getByLabel('아이디', { exact: true }).pressSequentially('hong', { delay: 110 });
    await click(p.getByLabel('비밀번호', { exact: true }));
    await p.getByLabel('비밀번호', { exact: true }).pressSequentially('<시험 위키 관리자 비밀번호>', { delay: 70 });
    await W(500);
    await click(p.getByRole('button', { name: '로그인' }));
    await p.waitForURL('http://localhost:3300/', { timeout: 15000 }); await W(800);
    log.push('home');
    await cap('<b>첫 화면</b>최근 작업 · 즐겨찾기 · 스페이스를 왼쪽 메뉴에서 고릅니다'); await W(4000);
    log.push('space');
    await cap('<b>스페이스</b>페이지는 스페이스 안에서 트리로 정리됩니다');
    await p.goto('http://localhost:3300/projects/1'); await W(2500);
    await click(p.getByRole('link', { name: '1. 로그인과 비밀번호' }).first()); await W(3000);
    log.push('new');
    await cap('<b>새 페이지</b>콘텐츠 옆 + → 새 페이지 — 바로 편집 화면이 열립니다');
    await click(p.getByRole('button', { name: '콘텐츠 만들기' })); await W(1300);
    await click(p.getByRole('menuitem').filter({ hasText: '빈 페이지를 만듭니다' }));
    await p.waitForURL(/\/pages\/\d+\/edit/, { timeout: 15000 }); await W(1800);
    log.push('edit');
    const title = p.getByLabel('제목', { exact: true });
    await click(title); await title.fill('');
    await title.pressSequentially('팀 회의록 2026-11', { delay: 90 });
    await cap('<b>편집</b>제목 · 목록 · 표 · 이미지 · 메모 블록을 넣고, 여러 사람이 함께 고칩니다');
    const body = p.getByLabel('본문', { exact: true });
    await click(body);
    await p.keyboard.type('## 이번 주 결정 사항', { delay: 55 }); await p.keyboard.press('Enter');
    await p.keyboard.type('- 사용자 매뉴얼 배포', { delay: 55 }); await p.keyboard.press('Enter');
    await p.keyboard.type('소개 영상 공유', { delay: 55 }); await p.keyboard.press('Enter'); await p.keyboard.press('Enter');
    await p.keyboard.type('다음 회의는 금요일 10시입니다.', { delay: 45 }); await W(900);
    log.push('save');
    await cap('<b>저장</b>저장할 때마다 버전이 쌓이고, 언제든 이전 버전으로 되돌릴 수 있습니다');
    await click(p.getByRole('button', { name: '저장', exact: true }));
    await p.waitForURL(/\/pages\/\d+$/, { timeout: 15000 }); await W(3200);
    log.push('search');
    await cap('<b>검색</b>띄어쓰기 · 문장부호를 무시하고 제목 · 본문 · 이미지 설명을 찾습니다');
    const sb = p.getByPlaceholder('검색', { exact: true }).first();
    await click(sb); await sb.pressSequentially('비밀번호규칙', { delay: 110 }); await W(400);
    await p.keyboard.press('Enter');
    await p.waitForURL(/\/search/, { timeout: 15000 }); await W(2800);
    log.push('find');
    await cap('<b>찾은 곳</b>결과를 누르면 그 낱말이 칠해지고, 아래 막대로 이전 · 다음 곳을 오갑니다');
    await click(p.locator('main a[href*="/pages/"]').first());
    await W(2600);
    await click(p.getByRole('button', { name: '다음 찾은 곳' })).catch(() => {}); await W(2600);
    log.push('admin');
    await cap('<b>관리자</b>장기 미사용 · 잠긴 계정을 색과 배지로 구분하고, 90일 미사용은 자동으로 잠급니다');
    await p.goto('http://localhost:3300/admin/users'); await W(5900);
    log.push('end');
    await p.setContent(card(`<div style="font-size:44px;font-weight:800">자세한 사용법은 사용자 매뉴얼에서</div><div style="font-size:22px;color:#A9BED6;margin-top:18px">위키 맨 위 <b style="color:#FF9900">도움말 → 사용법</b> · 배포본의 <b style="color:#FF9900">매뉴얼/위키 사용자 매뉴얼.html</b></div>`));
    await W(4000);
  } catch (e) { log.push('ERR ' + e.message.split('\n')[0] + ' @ ' + p.url()); }
  const v = p.video();
  await ctx.close();
  return { log, video: v ? await v.path() : null };
}
