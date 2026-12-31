/* Quant Desk front-end (vanilla JS) */
const D = {};               // loaded data
const UI = {su: 'KOSPI', ss: 'trend', mk: 'ALL', sig: 'ALL', sort: 'sig', q: '', min: 0, guru: 'buffett', cap: 'ALL', fside: 'BUY', fper: '5', fonly: false, frun: 'both', lp: '1.0', lpk: 'ALL', lpg: '비금융', ig: 'guru', pg: 'graham', iq: '', iv: 'cons', ifund: ''};
// 시가총액 구간: 미국 초대형 ≥2,000억$ · 대형 ≥100억$ · 중형 ≥20억$ · 소형 <20억$ / 국내 대형 ≥10조 · 중형 ≥1조 · 소형 <1조
function capBucket(r) {
  const m = r.mcap; if (!m || !isFinite(m)) return '미확인';
  if (r.market === 'US') return m >= 2e11 ? '초대형' : m >= 1e10 ? '대형' : m >= 2e9 ? '중형' : '소형';
  return m >= 1e13 ? '대형' : m >= 1e12 ? '중형' : '소형';
}
function capTxt(r) { const m = r.mcap; if (!m || !isFinite(m)) return ''; return r.market === 'US' ? `$${m >= 1e12 ? (m / 1e12).toFixed(2) + 'T' : (m / 1e9).toFixed(0) + 'B'}` : `${m >= 1e12 ? (m / 1e12).toFixed(1) + '조' : (m / 1e8).toFixed(0) + '억'}`; }
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const isNum = x => typeof x === 'number' && isFinite(x);
const cls = x => !isNum(x) ? 'flat' : x > 0 ? 'up' : x < 0 ? 'down' : 'flat';
const pct = (x, d = 1) => isNum(x) ? (x > 0 ? '+' : '') + (x * 100).toFixed(d) + '%' : '-';
const sgn = (x, d = 2) => isNum(x) ? (x > 0 ? '+' : '') + x.toFixed(d) : '-';
const f2 = (x, d = 2) => isNum(x) ? x.toLocaleString('ko-KR', {maximumFractionDigits: d, minimumFractionDigits: d}) : '-';
const price = (x, mk) => !isNum(x) ? '-' : mk === 'US' ? '$' + f2(x, 2) : Math.round(x).toLocaleString('ko-KR');
const big = (x, mk) => {
  if (!isNum(x)) return '-';
  if (mk === 'US') return x >= 1e12 ? '$' + (x / 1e12).toFixed(2) + 'T' : x >= 1e9 ? '$' + (x / 1e9).toFixed(1) + 'B' : '$' + (x / 1e6).toFixed(0) + 'M';
  return x >= 1e12 ? (x / 1e12).toFixed(1) + '조' : (x / 1e8).toFixed(0) + '억';
};
const sigColor = s => s >= 0.5 ? 'var(--good)' : s > 0 ? '#7bd88f' : s === 0 ? 'var(--sub)' : s > -0.5 ? '#f59e0b' : 'var(--bad)';
try { const sv = JSON.parse(localStorage.qdScreen || '{}'); if (sv.su) UI.su = sv.su; if (sv.ss) UI.ss = sv.ss; } catch (e) {}
/* 섹션 접기(상태 기억) · 목차 · 더 보기 */
let CLOSED = {}; try { CLOSED = JSON.parse(localStorage.qdClosed || '{}'); } catch (e) {}
function sec(id, title, sub, body, open = true) {
  const op = CLOSED[id] === undefined ? open : !CLOSED[id];
  return `<details class="sec" id="s-${id}" ${op ? 'open' : ''} ontoggle="secT('${id}',this.open)"><summary><h2>${title}</h2>${sub ? `<span class="small muted">${sub}</span>` : ''}</summary>${body}</details>`;
}
// 예전 블록(<div class="section"><h2>제목</h2>부제</div>본문)을 접을 수 있는 섹션으로
function secFrom(id, html, open = true) {
  const m = html.match(/^\s*<div class="section"[^>]*><h2>([\s\S]*?)<\/h2>([\s\S]*?)<\/div>/);
  return m ? sec(id, m[1], m[2].replace(/^\s*<span class="small muted">([\s\S]*)<\/span>\s*$/, '$1'), html.slice(m[0].length), open) : html;
}
// 섹션 안의 작은 접기 (처음 상태는 open 값, 이후 사용자가 바꾼 상태 기억)
function sub(id, title, body, open = false) {
  const op = CLOSED[id] === undefined ? open : !CLOSED[id];
  return `<details class="subsec" id="s-${id}" ${op ? 'open' : ''} ontoggle="secT('${id}',this.open)"><summary>${title}</summary>${body}</details>`;
}
function secT(id, o) { CLOSED[id] = !o; try { localStorage.qdClosed = JSON.stringify(CLOSED); } catch (e) {} }
function toc(items) { return `<div class="toc">${items.filter(Boolean).map(([id, t]) => `<a href="javascript:void(0)" onclick="jump('${id}')">${t}</a>`).join('')}</div>`; }
function jump(id) { const el = document.getElementById('s-' + id); if (!el) return; el.open = true; window.scrollTo({top: el.getBoundingClientRect().top + window.scrollY - 60, behavior: 'smooth'}); }
// 표는 100개씩 페이지로 (LIM[key] = 현재 페이지 번호, 0부터)
const LIM = {}, PG = 100;
const lim = (key, rows) => { const n = Math.max(0, Math.min(LIM[key] || 0, Math.ceil(rows.length / PG) - 1)); LIM[key] = n; return rows.slice(n * PG, n * PG + PG); };
const moreBtn = (key, total, re) => {
  const pages = Math.ceil(total / PG), n = LIM[key] || 0; if (pages <= 1) return '';
  const go = i => `onclick="LIM['${key}']=${i};${re};document.getElementById('tbl')?.scrollIntoView({block:'start'})"`;
  const btn = i => `<button ${go(i)} class="${i === n ? 'on' : ''}">${i * PG + 1}–${Math.min(total, i * PG + PG)}</button>`;
  return `<div class="pager"><button ${n > 0 ? go(n - 1) : 'disabled'}>◀ 이전</button><div class="seg">${Array.from({length: pages}, (_, i) => btn(i)).join('')}</div><button ${n < pages - 1 ? go(n + 1) : 'disabled'}>다음 ▶</button><span class="small muted">총 ${total}종목</span></div>`;
};

async function load() {
  const get = n => fetch(`data/${n}.json?t=${Date.now()}`).then(r => r.ok ? r.json() : null).catch(() => null);
  [D.meta, D.macro, D.strat, D.gurus, D.track, D.com, D.paper, D.comPrev, D.bt, D.alerts, D.sg, D.lpt, D.i13, D.sum, D.daily] = await Promise.all(['meta', 'macro', 'strategies', 'gurus', 'tracker', 'committee', 'paper', 'committee_prev', 'backtest', 'alerts', 'sigtest', 'lowpbr_track', 'inst13f', 'summary', 'daily'].map(get));
  if (!D.meta) { $('#app').innerHTML = '<div class="empty">data/ 폴더가 없습니다. 먼저 scripts/build.py 를 실행하세요.</div>'; return; }
  $('#mode').hidden = D.meta.mode === 'LIVE'; $('#mode').textContent = D.meta.mode === 'LIVE' ? '' : D.meta.mode === 'ERROR' ? '빌드 오류' : 'DEMO 데이터';
  $('#mode').className = 'badge ' + (D.meta.mode === 'LIVE' ? 'live' : 'demo');
  $('#updated').textContent = `${D.meta.updated_at.slice(5).replace('-', '/')} 업데이트`;
  if (D.meta.degraded?.length) $('#updated').insertAdjacentHTML('afterend', ` <span class="pill keep" style="color:var(--bad)">⚠ ${D.meta.degraded.join('·')} 데이터 수집 부족 — 이번 회차 신호 기록·모의매매 생략</span>`);
  const na = D.alerts?.new || 0;
  const iu = D.sum?.flows?.ici?.upload;
  if (iu?.stale) $('#updated').insertAdjacentHTML('afterend', ` <a href="#macro" class="pill" style="text-decoration:none;color:var(--bad)" title="집 PC 업로더(매일 10:00)나 금요일 Claude 예약 작업을 확인하세요">⚠ ICI 업로드 멈춤${iu.last ? ' · 마지막 ' + iu.last.slice(5).replace('-', '/') : ''}</a>`);
  if (na) $('#updated').insertAdjacentHTML('afterend', ` <a href="#paper" class="pill" style="text-decoration:none;color:var(--warn)">🔔 새 알림 ${na}</a>`);
  await applyUsQuotes();
  route();
}
/* 미국 시세 30분 갱신분(quotes 브랜치) → 미국 종목 가격·등락만 덮어씀. 전략 점수·진입가는 정기 실행 기준 그대로 */
async function applyUsQuotes() {
  const own = location.hostname.endsWith('.github.io') ? location.hostname.split('.')[0] : 'PBHyun';
  const repo = location.hostname.endsWith('.github.io') ? (location.pathname.split('/')[1] || 'quant-desk') : 'quant-desk';
  const Q = await fetch(`https://raw.githubusercontent.com/${own}/${repo}/quotes/quotes_us.json?t=${Math.floor(Date.now() / 60000)}`)
    .then(r => r.ok ? r.json() : null).catch(() => null);
  if (!Q?.q || !(Q.updated > (D.meta.updated_at || ''))) return;
  const upd = r => { const x = r && r.market === 'US' && Q.q[r.code]; if (x && x[2] >= (r.asof || '')) { r.price = x[0]; if (isNum(x[1])) r.chg1d = x[1]; r.live = Q.updated; } };
  for (const k of ['trend', 'value']) ((D.strat || {})[k] || []).forEach(upd);
  (D.com?.rows || []).forEach(upd);
  for (const f of (D.paper?.funds || []).filter(f => f.market === 'US' && f.positions?.length)) {   // 미국 모의매매 장중 평가
    let diff = 0, n = 0;
    for (const p of f.positions) { const x = Q.q[p.code]; if (x) { diff += p.shares * (x[0] - p.price); p.price_live = x[0]; n++; } }
    if (n) { const base = f.nav / (1 + (f.ret || 0)); f.nav_live = f.nav + diff; f.ret_live = f.nav_live / base - 1; f.live = Q.updated; }
  }
  D.usq = Q;
  $('#updated').insertAdjacentHTML('afterend', ` <span class="pill" title="미국 종목 가격·등락만 30분마다 갱신 (전략 점수·진입가는 정기 실행 기준)"><span class="mk us">US</span> 시세 ${Q.updated.slice(11)} ${esc(Q.session || '')}</span>`);
}
window.addEventListener('hashchange', route);
$('#themeBtn').onclick = () => { document.body.classList.toggle('light'); try { localStorage.qdTheme = document.body.classList.contains('light') ? 'light' : 'dark'; } catch (e) {} };
try { if (localStorage.qdTheme === 'light') document.body.classList.add('light'); } catch (e) {}

// 예전 주소 → 새 탭 (즐겨찾기 유지)
const ALIAS = {trend: ['screen', 'trend'], value: ['screen', 'value'], flow: ['screen', 'flow'], lowpbr: ['screen', 'lowpbr'], summary: ['macro', 'flows'], flows: ['macro', 'flows'], cal: ['macro', 'cal'], econ: ['macro', 'ind'], tracker: ['paper'], gurus: ['inst13']};
// 메뉴 4개(홈·시장·종목·연구실)와 그 안의 작은 탭. 주소는 화면마다 그대로 → 즐겨찾기·뒤로 가기 유지
const NAV = {brief: [], macro: [['macro', '시황'], ['sector', '섹터'], ['daily', '브리프 전체']], screen: [['screen', '스크리너'], ['inst13', '13F 거장·기관']],
  paper: [['paper', '모의매매'], ['review', '매매 복기'], ['committee', 'AI 위원회'], ['verify', '검증'], ['method', '방법론']]};
function route() {
  let v = (location.hash || '#brief').slice(1), jumpTo = null;
  if (ALIAS[v]) {
    const [to, x] = ALIAS[v];
    if (to === 'screen') { UI.ss = x; if (['flow', 'lowpbr'].includes(x) && !['KOSPI', 'KOSDAQ'].includes(UI.su)) UI.su = 'KOSPI'; } else if (to === 'macro') UI.mt = x; else jumpTo = x;
    history.replaceState(null, '', '#' + to); v = to;
  }
  const top = Object.keys(NAV).find(k => k === v || NAV[k].some(t => t[0] === v)) || 'brief';
  document.body.dataset.v = v;
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('on', a.getAttribute('href') === '#' + top));
  $('#subnav').innerHTML = NAV[top].length ? `<div class="hubtabs" role="tablist">${NAV[top].map(([h, n]) => `<a role="tab" href="#${h}" aria-selected="${h === v}" class="${h === v ? 'on' : ''}">${n}</a>`).join('')}</div>` : '';
  const views = {brief: viewHome, daily: viewBrief, macro: viewMacro, sector: viewSector, screen: viewScreen, committee: viewCommittee, inst13: viewInst13, paper: viewPaper, review: viewReview, verify: viewVerify, method: viewMethod};
  (views[v] || viewHome)();
  window.scrollTo(0, 0);
  if (jumpTo) setTimeout(() => jump(jumpTo), 200);
}
/* ---------------- 공통 위젯 ---------------- */
function spark(series, n = 120) {
  if (!series || series.length < 2) return '';
  const s = series.slice(-n).map(p => p[1]);
  const mn = Math.min(...s), mx = Math.max(...s), r = mx - mn || 1;
  const pts = s.map((v, i) => `${(i / (s.length - 1) * 100).toFixed(2)},${(32 - (v - mn) / r * 30).toFixed(2)}`).join(' ');
  const col = s[s.length - 1] >= s[0] ? 'var(--up)' : 'var(--down)';
  return `<svg viewBox="0 0 100 34" preserveAspectRatio="none"><polyline fill="none" stroke="${col}" stroke-width="1.4" vector-effect="non-scaling-stroke" points="${pts}"/></svg>`;
}
function gauge(score, fg = false) { return `<div class="gauge ${fg ? 'fg' : ''}"><i style="left:${Math.max(0, Math.min(100, score || 0))}%"></i></div>`; }
function bar(v, color) { return `<span class="bar"><i style="width:${Math.max(0, Math.min(100, v))}%;background:${color}"></i></span>`; }
function chgFmt(card, x) {
  if (!isNum(x)) return '<span class="flat">-</span>';
  return card.mode === 'diff' ? `<span class="${cls(x)}">${(x > 0 ? '+' : '') + (['%', '%p'].includes(card.unit) ? (x * 100).toFixed(0) + 'bp' : x.toFixed(2))}</span>`
    : `<span class="${cls(x)}">${pct(x)}</span>`;
}
function valFmt(c) {
  const v = c.last;
  if (['%', '%p'].includes(c.unit)) return v.toFixed(2) + '%';
  if (c.unit === '$tn') return '$' + v.toFixed(2) + 'T';
  if (v >= 10000) return Math.round(v).toLocaleString('ko-KR');
  if (v >= 100) return f2(v, 2);
  return f2(v, v < 10 ? 3 : 2);
}
function openModal(html, after) { $('#mbody').innerHTML = html; $('#modal').classList.add('on'); document.body.style.overflow = 'hidden'; if (after) setTimeout(after, 30); }
function closeModal() { $('#modal').classList.remove('on'); document.body.style.overflow = ''; $('#mbody').innerHTML = ''; if (SG.first) SG.first = SG.k = null; }
$('#modal').addEventListener('click', e => { if (e.target.id === 'modal') closeModal(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });
function chartTheme() {
  const cs = getComputedStyle(document.body);
  return {layout: {background: {color: cs.getPropertyValue('--panel').trim()}, textColor: cs.getPropertyValue('--sub').trim(), fontSize: 12},
    grid: {vertLines: {color: cs.getPropertyValue('--line').trim()}, horzLines: {color: cs.getPropertyValue('--line').trim()}},
    rightPriceScale: {borderColor: cs.getPropertyValue('--line').trim()}, timeScale: {borderColor: cs.getPropertyValue('--line').trim()},
    crosshair: {mode: 0}, autoSize: true};
}

/* ---------------- 홈: 한 화면에 결론 하나 ---------------- */
const HN = {KR: '한국', US: '미국', JP: '일본'};
const hw = v => !isNum(v) ? '-' : (v > 0 ? '+' : v < 0 ? '−' : '') + (Math.abs(v) >= 1e12 ? (Math.abs(v) / 1e12).toFixed(2) + '조' : Math.round(Math.abs(v) / 1e8).toLocaleString('ko-KR') + '억');
const hrow = (l, v, c, on) => `<div class="hr" ${on ? `role="button" tabindex="0" onclick="${on}" onkeydown="if(event.key==='Enter')this.click()"` : ''}><span>${l}</span><b class="num ${c || ''}">${v}${on ? ' <i class="chv">›</i>' : ''}</b></div>`;
/* 국면 카드: 규칙으로 만든 세 줄 브리핑 + 작은 지수 차트 */
const hd = d => d.slice(2).replaceAll('-', '.');
const HIX = {KR: 'KOSPI', US: 'SPX', JP: 'N225'}, HP = [[21, '1개월'], [63, '3개월'], [250, '1년']];
function homeBrief(mk, m, main, inv) {
  const o = [], c = m.contrib || {}, i0 = main[0], sg = v => `<span class="${cls(v)}">${pct(v)}</span>`, nm = a => a.map(x => esc(x.name)).join('·');
  if (main.length) {
    const w = !isNum(c.up) || !isNum(i0?.r1) ? '' : c.down > c.up * 1.2 ? (i0.r1 > 0 ? '지수 상승에도 하락 종목 우세' : '하락 종목 우세') : c.up > c.down * 1.2 ? (i0.r1 < 0 ? '지수 하락에도 상승 종목 우세' : '상승 종목 우세') : '상승·하락 종목 수 비슷';
    o.push(['지수', main.map(x => `${esc(x.name)} ${isNum(x.r1) ? sg(x.r1) : '-'}`).join(', ') + (w ? ` · ${w}` : '')]);
  }
  if (c.n) {
    const u = (c.sec_up || []).filter(x => x.c > 0).slice(0, 2), d = (c.sec_down || []).filter(x => x.c < 0).slice(0, 2);
    if (u.length || d.length) o.push(['기여 업종', [u.length ? `<span class="up">상승</span> ${nm(u)}` : '', d.length ? `<span class="down">하락</span> ${nm(d)}` : ''].filter(Boolean).join(' / ')]);
  } else if (mk === 'JP' && m.top?.length) {
    const t = m.top.filter(x => isNum(x.r1)).sort((a, b) => b.r1 - a.r1), a = t[0], b = t[t.length - 1];
    if (t.length > 1) o.push(['대형주', `${esc(a.name)} ${sg(a.r1)}, ${esc(b.name)} ${sg(b.r1)}`]);
  }
  if (inv.length) { const b = inv.filter(x => x[1] > 0), d = inv.filter(x => x[1] < 0).reverse(); o.push(['수급', [b.length ? b.map(x => `${x[0]} ${hw(x[1])}`).join(', ') + ' 순매수' : '', d.length ? d.map(x => x[0]).join('·') + ' 순매도' : ''].filter(Boolean).join(' / ')]); }
  const rd = X_read(mk); if (rd) o.push(['해석', `${esc(rd)} <small class="aiT">AI</small>`]);
  return o.length ? `<dl class="hb">${o.map(([k, t]) => `<div><dt>${k}</dt><dd>${t}</dd></div>`).join('')}</dl>` : '';
}
const X_read = mk => D.daily?.home?.markets?.[mk]?.read;
function homeChart(mk) {
  const c = D.macro?.cards?.[HIX[mk]], all = (c?.series || []).filter(p => isNum(p[1])); if (all.length < 22) return '';
  const n = UI.hp || 63, v = all.map(p => p[1]), k = Math.max(0, all.length - n - 1), pts = all.slice(k), last = v[v.length - 1], chg = last / pts[0][1] - 1;
  let sum = 0; const ma = v.map((x, i) => { sum += x - (i >= 200 ? v[i - 200] : 0); return i >= 199 ? sum / 200 : null; }).slice(k);
  const ys = [...pts.map(p => p[1]), ...ma.filter(isNum)], mn = Math.min(...ys), mx = Math.max(...ys), W = 320, H = 120;
  const X = i => (i / (pts.length - 1) * W).toFixed(1), Y = y => (6 + (mx - y) / (mx - mn || 1) * (H - 12)).toFixed(1);
  const ln = pts.map((p, i) => `${X(i)},${Y(p[1])}`).join(' '), ml = ma.map((y, i) => isNum(y) ? `${X(i)},${Y(y)}` : '').filter(Boolean).join(' '), col = `var(--${chg >= 0 ? 'up' : 'down'})`;
  return `<div class="hch"><div class="hct"><span>${esc(c.name)} <b class="num ${cls(chg)}">${pct(chg)}</b></span><span>${HP.map(([d, t]) => `<button class="${d === n ? 'on' : ''}" aria-pressed="${d === n}" onclick="UI.hp=${d};viewHome()">${t}</button>`).join('')}</span></div>
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(c.name)} ${pts[0][0]}부터 ${pct(chg)}" onclick="macroChart('${HIX[mk]}')"><polygon points="0,${H} ${ln} ${W},${H}" fill="${col}" opacity=".12"/>${ml ? `<polyline points="${ml}" fill="none" stroke="var(--sub)" stroke-width="1.3" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>` : ''}<polyline points="${ln}" fill="none" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <div class="hcx"><span>${hd(pts[0][0])}</span><span>점선: 200일 이동평균</span><span>${hd(pts[pts.length - 1][0])}</span></div></div>`;
}
/* 투자자별 순매수: 코스피·코스닥 나눠서 */
function homeInv(nv) {
  const K = nv.mk?.KOSPI, Q = nv.mk?.KOSDAQ, cols = K && Q ? [['코스피', K], ['코스닥', Q], ['합계', nv]] : [['코스피+코스닥', nv]];
  const go = (n, k) => k === 'p' || n.includes('+') ? '' : ` role="button" tabindex="0" class="num go" onclick="flowOpen('${k}','${n === '코스피' ? 'KOSPI' : n === '코스닥' ? 'KOSDAQ' : 'ALL'}')" onkeydown="if(event.key==='Enter')this.click()"`;
  const cell = (o, k, n) => `<td${go(n, k) || ' class="num"'}><b class="${cls(o[k + '1'])}">${hw(o[k + '1'])}</b>${isNum(o[k + '5']) ? `<small class="${cls(o[k + '5'])}">${hw(o[k + '5'])}</small>` : ''}</td>`;
  const has5 = cols.some(([, o]) => isNum(o.f5));
  return `<section class="hc"><h3>투자자별 순매수 <small>${bday(nv.day)}</small></h3><table class="hinv"><thead><tr><th></th>${cols.map(([n]) => `<th>${n}</th>`).join('')}</tr></thead><tbody>${[['i', '기관'], ['f', '외국인'], ['p', '개인']].map(([k, n]) => `<tr><th>${n}</th>${cols.map(([n, o]) => cell(o, k, n)).join('')}</tr>`).join('')}</tbody></table><p class="hs">${has5 ? '작은 숫자는 5거래일 누적 · ' : ''}기관·외국인 금액을 누르면 많이 산 종목 표시</p><a class="hm2" href="#sector" onclick="SC.mk='KR';SC.tab='flow'">섹터 수급 현황 보기</a></section>`;
}
/* 수급 현황: 주체 × 시장 × 기간별 순매수·순매도 상위 업종과 종목 (홈 팝업과 섹터 탭이 같은 화면을 씀) */
const FV = {who: 'f', ix: 'ALL', n: 1, dir: 1, sec: null, all: false, pop: false}, FW = [['f', '외국인'], ['i', '기관'], ['pen', '연기금'], ['tru', '투신'], ['pe_', '사모']];
async function flowOpen(who, ix) {
  Object.assign(FV, {who, ix, n: 1, dir: 1, sec: null, all: false, pop: true});
  openModal('<div class="empty">수급 자료 불러오는 중…</div>'); await ensureSect(); if ($('#modal').classList.contains('on')) flowDraw();
}
function flowSet(o) { Object.assign(FV, {all: false}, 'sec' in o || 'all' in o ? {} : {sec: null}, o); flowDraw(); }
function flowDraw() { if (FV.pop) openModal(flowHtml()); else renderSector(); }
function flowHtml() {
  const all = Object.values(D.sect?.stocks || {}).filter(s => s.mk === 'KR' && (FV.ix === 'ALL' || String(s.ex).startsWith(FV.ix)));
  const has = FW.filter(([k]) => all.some(s => isNum(s[k + '1']))); if (!has.length) return '<div class="empty">종목별 수급 자료가 없습니다.</div>';
  if (!has.some(([k]) => k === FV.who)) FV.who = has[0][0];
  const cnt = {}; all.forEach(s => { if (s.fday) cnt[s.fday] = (cnt[s.fday] || 0) + 1; });
  const day = Object.keys(cnt).sort((a, b) => cnt[b] - cnt[a])[0], key = FV.who + FV.n, wn = FW.find(x => x[0] === FV.who)[1], dn = FV.dir > 0 ? '순매수' : '순매도';
  const xs = all.filter(s => s.fday === day && isNum(s[key])), est = xs.filter(s => s.fsrc !== 'krx').length > xs.length / 2;
  const G = {}; xs.forEach(s => { const g = s.ind || s.big || '미분류'; G[g] = (G[g] || 0) + s[key]; });
  const gs = Object.entries(G).filter(x => x[1] * FV.dir > 0).sort((a, b) => (b[1] - a[1]) * FV.dir).slice(0, 8); if (FV.sec && !gs.some(x => x[0] === FV.sec)) gs.push([FV.sec, G[FV.sec] || 0]);
  const rs = xs.filter(s => s[key] * FV.dir > 0 && (!FV.sec || (s.ind || s.big || '미분류') === FV.sec)).sort((a, b) => (b[key] - a[key]) * FV.dir), show = rs.slice(0, FV.all ? 100 : 20);
  const seg = (k, opts) => `<div class="seg">${opts.map(([v, n]) => `<button class="${FV[k] === v ? 'on' : ''}" aria-pressed="${FV[k] === v}" onclick="flowSet({${k}:${typeof v === 'string' ? `'${v}'` : v}})">${n}</button>`).join('')}</div>`;
  const J = x => esc(JSON.stringify(x));
  return `<div class="fv"><h3 style="font-size:18px">${{ALL: '코스피+코스닥', KOSPI: '코스피', KOSDAQ: '코스닥'}[FV.ix]} ${wn} ${dn} 상위 <span class="small muted">${bday(day)}${FV.n > 1 ? ` 기준 ${FV.n}거래일` : ' 하루'}</span></h3>
    <div class="controls">${seg('who', has)}${seg('ix', [['ALL', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}${seg('n', [[1, '1일'], [5, '5일'], [20, '20일']])}${seg('dir', [[1, '순매수'], [-1, '순매도']])}</div>
    <div class="small muted">업종별 ${dn} (누르면 그 업종 종목만)</div>
    <div class="kwrow">${gs.map(([g, v]) => `<button class="kwchip ${FV.sec === g ? 'on' : ''}" aria-pressed="${FV.sec === g}" onclick="flowSet({sec:${FV.sec === g ? 'null' : J(g)}})">${esc(g)} <b class="${cls(v)}">${hw(v)}</b></button>`).join('')}</div>
    ${FV.sec ? `<div style="margin:8px 0"><button class="icon-btn" onclick="homeSec('KR',${J(FV.sec)})">${esc(FV.sec)} 업종 상세 ›</button></div>` : ''}
    <div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th>${wn} ${dn}</th><th>시총 대비</th></tr></thead><tbody>${show.map((s, i) => `<tr onclick="${FV.pop ? 'SV.flow=true;' : ''}stockView('KR','${s.code}')"><td class="l name"><b>${i + 1}. ${esc(s.name)}</b><small>${esc(s.ind || s.big || '-')}</small></td><td class="num">${price(s.price, 'KR')}<br><span class="small">${pc1(s.chg1d)}</span></td><td class="num"><b class="${cls(s[key])}">${hw(s[key])}</b></td><td class="num">${isNum(s.mcap) && s.mcap > 0 ? (Math.abs(s[key]) / s.mcap * 100).toFixed(2) + '%' : '-'}</td></tr>`).join('') || '<tr><td colspan="4" class="muted">해당 종목 없음</td></tr>'}</tbody></table></div>
    ${rs.length > 20 ? `<button class="more" onclick="flowSet({all:${!FV.all}})">${FV.all ? '상위 20종목만 보기' : `상위 ${Math.min(100, rs.length)}종목 보기`}</button>` : ''}
    <div class="small dim">${est ? '네이버 자료: 순매수량 × 종가 추정' : 'KRX 종목별 순매수대금'} · ${xs.length.toLocaleString()}종목. ETF 등을 뺀 종목 합이라 홈의 시장 전체 금액과 다를 수 있습니다. 개인은 종목별 자료를 모으지 않습니다. 매매 신호가 아닌 관찰용입니다.</div></div>`;
}
/* 업종 상대강도에서 누르면 섹터 탭의 업종 창을 종목 표부터 보여줌 */
async function homeSec(mk, name) {
  openModal('<div class="empty">종목 불러오는 중…</div>'); await ensureSect();
  if (!$('#modal').classList.contains('on')) return;
  if (!D.sect?.markets?.[mk]?.levels.find(l => l.key === 'ind')?.groups.some(g => g.name === name)) return openModal(`<h3>${esc(name)}</h3><div class="empty">종목 자료를 불러오지 못했습니다.</div>`);
  SG.first = true; SG.k = 'r5'; secGroup(mk, 'ind', name);
}
function viewHome() {
  const X = D.daily; if (!X?.markets) return $('#app').innerHTML = '<div class="empty">다음 정기 실행부터 만들어집니다.</div>';
  const mk = UI.hm || 'KR', H = X.home?.markets?.[mk] || {}, m = (mk === 'JP' ? X.jp : X.markets[mk]) || {}, ix = m.index || [], v = H.v || {};
  const main = ix.filter(x => x.unit !== '%' && x.unit !== '원' && x.key !== 'VIX').slice(0, 2), rest = [...ix.filter(x => !main.includes(x)), ...(mk === 'JP' ? X.jp?.fx || [] : [])];
  const cv = x => x.unit === '%' ? x.last.toFixed(2) + '%' : f2(x.last, x.last >= 1000 && x.unit !== '원' ? 0 : 2);
  const cg = x => !isNum(x.r1) ? '-' : x.mode === 'diff' ? (x.r1 > 0 ? '+' : '') + Math.round(x.r1 * 100) + 'bp' : pct(x.r1);
  const lead = mk === 'JP' ? (m.sectors || []).filter(s => s.ex5 > 0) : m.lead || [], weak = mk === 'JP' ? (m.sectors || []).filter(s => s.ex5 < 0).slice().reverse() : m.weak || [];
  const nv = H.inv, ex = x => `지수 대비 ${x > 0 ? '+' : '−'}${Math.abs(x * 100).toFixed(1)}%p`;
  const inv = nv ? [['p', '개인'], ['f', '외국인'], ['i', '기관']].map(([k, n]) => [n, nv[k + '1'], nv[k + '5']]).sort((a, b) => b[1] - a[1]) : [];
  const c = m.contrib || {}, go = g => mk === 'JP' ? '' : `homeSec('${mk}',${esc(JSON.stringify(g.name))})`;
  $('#app').innerHTML = `<div class="home">
    <div class="hmk" role="tablist">${Object.entries(HN).map(([k, n]) => `<button role="tab" aria-selected="${k === mk}" class="${k === mk ? 'on' : ''}" onclick="UI.hm='${k}';viewHome()">${n}</button>`).join('')}<span>${bday(m.day)} ${m.live ? '장중' : '종가'}</span></div>
    ${v.title ? `<section class="hc hv"><div><small>${HN[mk]} 증시 국면</small><h2>${esc(v.title)}</h2><p>${esc(v.text)}</p>${homeBrief(mk, m, main, inv)}</div>${homeChart(mk)}</section>` : ''}
    <section class="hc"><div class="hix">${main.map(x => `<div><small>${esc(x.name)}</small><b class="num">${cv(x)}</b><span class="num ${cls(x.r1)}">${cg(x)}</span></div>`).join('') || '<div class="dim">지수 자료 없음</div>'}</div>
      ${isNum(c.up) ? `<p class="hs">${mk === 'US' ? 'S&P 500 구성종목 ' : ''}상승 ${c.up.toLocaleString()} · 하락 ${c.down.toLocaleString()}종목</p>` : ''}
      ${rest.map(x => hrow(esc(x.name), `${cv(x)} <small class="${/^[+-]?0(\.0+)?(bp|%)$/.test(cg(x)) ? '' : cls(x.r1)}">${cg(x)}</small>`)).join('')}</section>
    <section class="hc"><h3>등락 배경</h3>${(H.why || []).length ? H.why.map(w => `<div class="hw"><p>${esc(w.t)}</p><div>${w.src.slice(0, 2).map(a => `<a href="${esc(a.link || '#')}" target="_blank" rel="noopener" title="${esc(a.title)}">${esc((a.source || '기사').replace(/^(https?:\/\/)?(www\.)?/, '').replace(/\/$/, ''))}</a>`).join('')}</div></div>`).join('') + `<p class="hs">AI가 기사 제목 기준으로 요약, 원문 확인 필요${H.why_at ? ` · ${esc(H.why_at.slice(5, 16).replace('-', '/'))}` : ''}</p>`
      : '<p class="hs">등락 배경이 확인되는 기사 없음</p>'}</section>
    ${(H.chg || []).length ? `<section class="hc"><h3>전 거래일 대비 변화</h3><ul>${H.chg.map(t => `<li>${esc(t)}</li>`).join('')}</ul></section>` : ''}
    ${inv.length ? homeInv(nv) : ''}
    ${lead.length || weak.length ? `<section class="hc"><h3>업종 상대강도 <small>최근 5거래일</small></h3>
      ${lead.slice(0, 2).map(g => hrow(`강세 · ${esc(g.name)}`, ex(g.ex5), 'up', go(g))).join('')}${weak.slice(0, 2).map(g => hrow(`약세 · ${esc(g.name)}`, ex(g.ex5), 'down', go(g))).join('')}
      ${mk === 'JP' ? '<p class="hs">도쿄 상장 업종 ETF 기준, 구성 종목 자료 없음</p>' : '<a class="hm2" href="#sector">업종·테마 더 보기</a>'}</section>` : ''}
    <section class="hc" id="hcal"><h3>주요 일정</h3><p class="hs">불러오는 중…</p></section>
    ${X.fails?.length ? `<details class="hf"><summary>자료 상태 ${X.fails.length}건</summary>${X.fails.map(esc).join('<br>')}</details>` : ''}
    <a class="hm2" href="#daily">브리프 전체 보기 · PDF 저장</a></div>`;
  homeCal();
}
const calKo = t => String(t || '').replace(/\bBOJ Gov Ueda Speaks\b/, '일본은행 우에다 총재 연설').replace(/\b(?:FOMC|Fed) (?:Member|Chair) (\w+) Speaks\b/, '연준 $1 연설').replace(/\bECB President Lagarde Speaks\b/, '유럽중앙은행 라가르드 총재 연설').replace(/ Speaks$/, ' 연설');
/* 대형주 실적 발표일 (state 로 만든 home.earn). Macro Insight 일정에 같은 회사가 이미 있으면 그쪽을 씀 */
function earnEv(M) {
  const has = e => (M?.calendar?.events || []).some(x => (x.symbol || x.code) === e.code && Math.abs(Date.parse(x.date) - Date.parse(e.date)) <= 5 * 864e5);
  return (D.daily?.home?.earn || []).filter(e => !has(e)).map(e => ({date: e.date, time: e.time, country: '', title: `${e.name} 실적${e.est ? ' (예상일)' : ''}`, kind: e.mk === 'US' ? 'earn_us' : 'earn_kr', [e.mk === 'US' ? 'symbol' : 'code']: e.code, imp: e.imp, i: -1, sv: [e.mk, e.code]}));
}
function calNext(M) {
  const now = new Date(Date.now() + 9 * 3600e3).toISOString(), today = now.slice(0, 10), hm = now.slice(11, 16);
  const all = (M?.calendar?.events || []).map((e, i) => ({...e, i})).concat(earnEv(M)).filter(e => !e.dup).filter(e => e.date > today || (e.date === today && (!e.time || e.time >= hm))).filter(e => (e.imp || 2) >= 2).sort((a, b) => (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')));
  // wk: 같은 지표가 5일 안에 또 나오면 휴일로 당겨진 발표의 중복으로 보고 뺌
  const same = (x, e) => x.title === e.title && x.country === e.country, wk = [];
  for (const e of all) if (!wk.some(x => same(x, e) && Date.parse(e.date) - Date.parse(x.date) < 5 * 864e5)) wk.push(e);
  return {today, wk, ev: all.filter((e, i, A) => A.findIndex(x => same(x, e)) === i)};
}
/* 시황 요약 맨 아래: 앞으로 7일 안의 주요 일정 3개 (중요도 순으로 고른 뒤 날짜순) */
async function weekCal() {
  const M = await mmLoad(), box = $('#wkcal'); if (!box) return;
  const {today, wk: ev} = calNext(M), end = new Date(Date.parse(today) + 6 * 864e5).toISOString().slice(0, 10), key = e => e.date + (e.time || '99');
  const top = ev.filter(e => e.date <= end).sort((a, b) => (b.imp || 2) - (a.imp || 2) || key(a).localeCompare(key(b))).slice(0, 3);
  const n7 = top.length; if (n7 < 3) top.push(...ev.filter(e => e.date > end).slice(0, 3 - n7));      // 한산한 주는 그다음 일정으로 채움
  top.sort((a, b) => key(a).localeCompare(key(b)));
  box.innerHTML = `<div class="small muted">${fd(today)}~${fd(end)} · 한국시간${top.length > n7 ? ` · 7일 안 ${n7}건, 이후 일정 포함` : ''}</div>${top.map((e, n) => hrow(`<b class="wkn">${n + 1}</b>${e.country ? esc(e.country) + ' ' : ''}${esc(calKo(e.title))}`, `${e.date === today ? '오늘' : `${fd(e.date)}(${'일월화수목금토'[new Date(e.date + 'T00:00:00Z').getUTCDay()]})`} ${esc(e.time || '')}`, '', e.sv ? `stockView('${e.sv[0]}','${e.sv[1]}')` : `mmEvent(${e.i})`)).join('') || `<p class="hs">${M ? '예정된 주요 일정 없음' : '일정 자료 수집 실패'}</p>`}<a class="hm2" href="javascript:void(0)" onclick="UI.mt='cal';mtApply();scrollTo(0,0)">일정 전체 보기</a>`;
}
async function homeCal() {
  const M = await mmLoad(), box = $('#hcal'); if (!box) return;
  const {today, ev: all} = calNext(M), ev = all.slice(0, 3);
  box.innerHTML = `<h3>주요 일정</h3>${ev.map(e => hrow(`${e.country ? esc(e.country) + ' ' : ''}${esc(calKo(e.title))}`, `${e.date === today ? '오늘' : fd(e.date)} ${esc(e.time || '')}`)).join('') || `<p class="hs">${M ? '예정된 주요 일정 없음' : '일정 자료 수집 실패'}</p>`}<a class="hm2" href="#cal">일정 전체 보기</a>`;
}
/* 전체 종목 검색 (한국 전 종목 + 미국 유니버스) */
function searchBox() {
  openModal('<h3>종목 검색</h3><input id="sq" placeholder="종목명·코드·티커" autocomplete="off" style="width:100%;font-size:17px;padding:11px 12px"><div id="sr" class="small muted" style="margin-top:10px">불러오는 중…</div>', async () => {
    const q = $('#sq'); q?.focus(); await ensureSect(); if (!$('#sq')) return;
    const all = Object.values(D.sect?.stocks || {}), show = () => {
      const t = $('#sq').value.trim().toLowerCase().replace(/\s/g, ''); if (!$('#sr')) return;
      if (!t) return $('#sr').innerHTML = all.length ? `${all.length.toLocaleString()}종목에서 찾습니다.` : '종목 자료를 불러오지 못했습니다.';
      const rk = s => { const n = (s.name || '').toLowerCase().replace(/\s/g, ''), c = String(s.code).toLowerCase(), e = (s.name_en || '').toLowerCase(); return n === t || c === t ? 0 : n.startsWith(t) || c.startsWith(t) ? 1 : n.includes(t) || e.includes(t) ? 2 : 9; };
      const hit = all.map(s => [rk(s), s]).filter(x => x[0] < 9).sort((a, b) => a[0] - b[0] || (b[1].mcap || 0) * (b[1].mk === 'US' ? 1300 : 1) - (a[1].mcap || 0) * (a[1].mk === 'US' ? 1300 : 1)).slice(0, 20);
      $('#sr').innerHTML = hit.map(([, s]) => `<div class="hr" role="button" tabindex="0" onclick="stockView('${s.mk}','${s.code}')" onkeydown="if(event.key==='Enter')this.click()"><span>${esc(s.name)} <small>${esc(s.code)} · ${s.mk === 'US' ? '미국' : '한국'}</small></span><b class="num">${price(s.price, s.mk)} <small class="${cls(s.chg1d)}">${pct(s.chg1d)}</small></b></div>`).join('') || '찾는 종목이 없습니다.';
    };
    $('#sq').oninput = show; show();
  });
}

/* ---------------- 오늘의 브리프 전체 (시장 메뉴 안) ---------------- */
const mkT = {KR: '<span class="mk kr">KR</span>한국', US: '<span class="mk us">US</span>미국', JP: '<span class="mk jp">JP</span>일본'};
const b1 = v => isNum(v) ? `<span class="${cls(v)}">${pct(v)}</span>` : '-';
const bpp = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}%p</span>` : '-';
const bex = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(1)}%p</span>` : '-';
const beok = v => !isNum(v) ? '-' : `<span class="${cls(v)}">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v) >= 1e12 ? (Math.abs(v) / 1e12).toFixed(2) + '조' : Math.round(Math.abs(v) / 1e8).toLocaleString('ko-KR') + '억'}</span>`;
const bday = d => d ? d.slice(5).replace('-', '/') : '-';
const bstk = (mk, s) => mk === 'JP' ? `<b>${esc(s.name)}</b>` : `<a class="bs" href="javascript:void(0)" onclick="stockView('${mk}','${s.code}')">${esc(s.name)}</a>`;
function briefIndex(xs) {
  return `<div class="bidx">${xs.map(x => `<div><small>${esc(x.name)}${x.day ? ` · ${bday(x.day)}` : ''}</small><b class="num">${x.unit === '%' ? x.last.toFixed(2) + '%' : f2(x.last, x.last >= 1000 && x.unit !== '원' ? 0 : 2)}</b>
    <span class="num ${cls(x.r1)}">${!isNum(x.r1) ? '-' : x.mode === 'diff' ? (x.r1 > 0 ? '+' : '') + Math.round(x.r1 * 100) + 'bp' : pct(x.r1)}</span></div>`).join('')}</div>`;
}
const briefLead = (a, w, mk) => `<div class="blw"><div><h4 class="up">주도 업종</h4>${a.length ? a.map(g => `<div class="brow"><span>${esc(g.name)}${g.label && mk ? ' ' + lblTag(g.label) : ''}</span><b class="num">${bex(g.ex5)}</b></div>`).join('') : '<div class="small dim">자료 없음</div>'}</div>
  <div><h4 class="down">약세 업종</h4>${w.length ? w.map(g => `<div class="brow"><span>${esc(g.name)}</span><b class="num">${bex(g.ex5)}</b></div>`).join('') : '<div class="small dim">자료 없음</div>'}</div></div>`;
function briefTop(mk) {
  const m = D.daily.markets[mk]; if (!m) return '';
  const g = m.regime || {};
  return `<div class="card"><h3>${mkT[mk]} <span class="small muted">${bday(m.day)} ${m.live ? '장중' : '종가'}</span></h3>
    <div class="bhead"><span class="kpi ${g.cls || ''}">${isNum(g.score) ? g.score.toFixed(0) : '-'}</span><div><b class="${g.cls || ''}">${esc((g.label || '-').replace(/ \(.*/, ''))}</b><div class="small muted">시장 점수 · 권장 주식 비중 ${g.exposure ?? '-'}% · 50일선 위 종목 ${isNum(m.breadth) ? m.breadth.toFixed(0) + '%' : '-'}</div></div></div>
    ${briefIndex(m.index)}${briefLead(m.lead, m.weak, mk)}<div class="small dim">업종 = 최근 5거래일, 시장 대비 초과수익</div></div>`;
}
function briefJP() {
  const J = D.daily.jp;
  if (!J?.top) return `<div class="card"><h3>${mkT.JP}</h3><div class="empty">이번 실행에서 일본 자료를 받지 못했습니다.</div></div>`;
  const s = J.sectors || [], up = s.filter(x => x.ex5 > 0).slice(0, 3), dn = s.filter(x => x.ex5 < 0).slice(-3).reverse();
  return `<div class="card"><h3>${mkT.JP} <span class="small muted">${bday(J.day)} ${J.live ? '장중' : '종가'} · ${esc(J.src)}</span></h3>
    <div class="blw b1m"><div>${briefIndex([...J.index, ...(J.fx || [])])}${briefLead(up, dn)}
      <div class="small dim">업종 = 도쿄 상장 TOPIX-17 업종 ETF, 최근 5거래일 TOPIX 대비${J.stale ? ` · 최근 체결이 없는 ${J.stale}개 업종 제외` : ''}</div></div>
    <div><h4>시가총액 상위 10종목</h4><table class="bt jpt"><thead><tr><th class="l">종목</th><th>종가(엔)</th><th>하루</th><th>5일</th><th>시총</th></tr></thead><tbody>
      ${J.top.map((x, i) => `<tr><td class="l">${i + 1}. ${bstk('JP', x)}</td><td class="num">${f2(x.last, 0)}</td><td class="num">${b1(x.r1)}</td><td class="num">${b1(x.r5)}</td><td class="num">${(x.mcap / 1e12).toFixed(1)}조엔</td></tr>`).join('') || '<tr><td colspan="5">시가총액 자료 없음</td></tr>'}</tbody></table></div></div></div>`;
}
function briefFlow() {
  const F = D.daily.markets.KR?.flow; if (!F?.n) return '';
  const src = F.krx >= F.n * 0.8 ? 'KRX 확정 금액' : F.krx ? `KRX ${F.krx}종목 + 네이버 추정` : '네이버 · 순매수량 × 종가 추정';
  const ls = (xs, f) => xs.map(x => `<div class="brow"><span>${f(x)}</span><b class="num">${beok(x.s)}</b></div>`).join('') || '<div class="small dim">없음</div>';
  return `<div class="card"><h3>${mkT.KR} 외국인·기관 수급 <span class="small muted">${bday(F.day)} 기준 · ${src}</span></h3>
    <div class="bidx"><div><small>외국인 하루</small><b class="num">${beok(F.f1)}</b></div><div><small>기관 하루</small><b class="num">${beok(F.i1)}</b></div><div><small>외국인 5일</small><b class="num">${beok(F.f5)}</b></div><div><small>기관 5일</small><b class="num">${beok(F.i5)}</b></div></div>
    <div class="blw b4p"><div><h4 class="up">순매수 업종 (5일)</h4>${ls(F.sec_in, x => esc(x.name))}</div><div><h4 class="down">순매도 업종 (5일)</h4>${ls(F.sec_out, x => esc(x.name))}</div>
    <div><h4 class="up">순매수 종목 (5일)</h4>${ls(F.stk_in, x => bstk('KR', x))}</div><div><h4 class="down">순매도 종목 (5일)</h4>${ls(F.stk_out, x => bstk('KR', x))}</div></div>
    <div class="small dim">외국인+기관 합계 · 수급 수집 ${F.n.toLocaleString()}/${F.total.toLocaleString()}종목, 그중 ${bday(F.day)} 자료 ${F.n_day.toLocaleString()}종목</div></div>`;
}
function briefContrib(mk) {
  const c = D.daily.markets[mk]?.contrib; if (!c?.n) return '';
  const mx = Math.max(...[...c.sec_up, ...c.sec_down].map(s => Math.abs(s.c)), 0.001);
  const br = s => `<div class="bcb"><span>${esc(s.name)}</span><i><u style="width:${(Math.abs(s.c) / mx * 100).toFixed(0)}%;background:var(--${s.c >= 0 ? 'up' : 'down'})"></u></i><b class="num">${bpp(s.c)}</b></div>`;
  const st = x => `<div class="brow"><span>${bstk(mk, x)} <small class="num">${b1(x.r1)}</small></span><b class="num">${bpp(x.c)}</b></div>`;
  return `<div class="card"><h3>${mkT[mk]} 시장을 움직인 곳 <span class="small muted">하루 ${bpp(c.total)} · 상승 ${c.up.toLocaleString()} · 하락 ${c.down.toLocaleString()}</span></h3>
    ${[...c.sec_up, ...[...c.sec_down].reverse()].map(br).join('')}
    <div class="blw" style="margin-top:8px"><div><h4 class="up">끌어올린 종목</h4>${c.top.map(st).join('') || '<div class="small dim">없음</div>'}</div><div><h4 class="down">끌어내린 종목</h4>${c.bottom.map(st).join('') || '<div class="small dim">없음</div>'}</div></div>
    <div class="small dim">${mk === 'KR' ? '코스피+코스닥 전 종목' : 'S&P500 종목'} 시총가중 추정이라 실제 지수 등락과 조금 다를 수 있음</div></div>`;
}
function briefQuad(mk) {
  const q = D.daily.markets[mk]?.quad; if (!q?.turn) return '';
  const box = (k, t, d, c) => `<div class="bq ${c}"><h4>${t} <small>${q[k].n}종목</small></h4><div class="small muted">${d}</div>${q[k].rows.length ? '<div class="bqr bqh"><span></span><small>5일</small><small>20일</small></div>' : ''}${q[k].rows.map(x => `<div class="bqr"><span>${bstk(mk, x)}</span><b class="num">${b1(x.r5)}</b><b class="num sub2">${b1(x.r20)}</b></div>`).join('') || '<div class="small dim">없음</div>'}</div>`;
  return `<div class="card"><h3>${mkT[mk]} 종목 4분면 <span class="small muted">시총 상위 ${mk === 'KR' ? 100 : 150}</span></h3><div class="bqs">
    ${box('turn', '바닥에서 좋아짐', '한 달은 시장보다 약하고, 이번 주는 강함', 'q1')}${box('strong', '계속 강함', '한 달·이번 주 모두 시장보다 강함', 'q2')}${box('weak', '계속 약함', '한 달·이번 주 모두 시장보다 약함', 'q3')}${box('rest', '쉬어 감', '한 달은 시장보다 강하고, 이번 주는 약함', 'q4')}</div>
    <div class="small dim">강세·약세는 시장 대비 (시장 5일 ${pct(q.b5)}, 20일 ${pct(q.b20)})</div></div>`;
}
function briefAgree(mk) {
  const a = D.daily.markets[mk]?.agree; if (!a) return '';
  const ic = v => v === 1 ? '<b class="vg" title="좋음">✓</b>' : v === -1 ? '<b class="vb" title="나쁨">✕</b>' : v === 0 ? '<span class="dim" title="중립">·</span>' : '<span class="dim" title="자료 없음">–</span>';
  const tb = (rs, t, n) => `<div><h4>${t} <small class="muted">${n}종목</small></h4>${rs.length ? `<table class="bt"><thead><tr><th class="l">종목</th>${a.cols.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rs.map(r => `<tr><td class="l">${bstk(mk, r)}</td>${r.v.map(v => `<td>${ic(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '<div class="small dim">해당 종목 없음</div>'}</div>`;
  return `<div class="card"><h3>${mkT[mk]} 여러 기능이 함께 보는 종목</h3><div class="blw b1m agr">${tb(a.good, '함께 좋게', a.n_good)}${tb(a.bad, '함께 나쁘게', a.n_bad)}</div>
    <div class="small dim">✓ 좋음 · ✕ 나쁨 · · 중립 · – 자료 없음. 좋게 = 3개 이상 좋음·나쁨 0개, 나쁘게 = 2개 이상 나쁨·좋음 0개. 관찰 목록이며 매매 신호가 아님</div></div>`;
}
function briefThemes(mk) {
  const t = D.daily.markets[mk]?.themes || []; if (!t.length) return '';
  return `<div class="card"><h3>${mkT[mk]} 테마 전광판 <span class="small muted">5일 수익률 순 · 상위와 하위</span></h3><table class="bt thm"><thead><tr><th class="l">테마</th><th>하루</th><th>5일</th><th>20일</th></tr></thead><tbody>
    ${t.map(g => `<tr><td class="l">${esc(g.name)} ${lblTag(g.label)}</td>${[[g.r1, 5], [g.r5, 12], [g.r20, 30]].map(([v, m]) => `<td class="num" style="${heatBg(isNum(v) ? v * 100 : null, m)}">${pct(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function briefRising() {
  const R = D.daily.rising; if (!R?.themes?.length) return '';
  return `<div class="card"><h3>${mkT.KR} 새로 뜬 테마 <span class="small muted">${bday(R.day)} 급등 종목에서 출발</span></h3>${R.themes.map(t => `<div class="brs"><b>${esc(t.name)}</b> ${t.new ? '<span class="tag">신규</span>' : ''} <span class="small muted">${esc(t.type || '')}</span><div>${esc(t.reason || '')}</div>
    <div class="small">${t.stocks.map(s => `${bstk('KR', s)} ${b1(s.chg)}`).join(' · ')}${t.n > t.stocks.length ? ` 외 ${t.n - t.stocks.length}종목` : ''}</div></div>`).join('')}</div>`;
}
function briefHeadline() {
  const X = D.daily, o = [];
  for (const [mk, nm] of [['KR', '한국'], ['US', '미국']]) {
    const m = X.markets[mk]; if (!m) continue;
    const ix = m.index[0];
    o.push(`<b>${nm}</b> ${ix ? `${esc(ix.name)} ${b1(ix.r1)}, ` : ''}5일 주도 ${m.lead.slice(0, 2).map(g => esc(g.name)).join('·') || '-'} / 약세 ${m.weak.slice(0, 2).map(g => esc(g.name)).join('·') || '-'}${mk === 'KR' && m.flow?.sec_in?.length ? `, 외국인·기관이 5일간 가장 많이 산 업종 ${esc(m.flow.sec_in[0].name)}${m.flow.sec_in[0].top ? `(${esc(m.flow.sec_in[0].top)} 등)` : ''}` : ''}`);
  }
  const J = X.jp;
  if (J?.sectors?.length) o.push(`<b>일본</b> ${esc(J.index[0]?.name || '')} ${b1(J.index[0]?.r1)}, 5일 주도 ${J.sectors.slice(0, 2).map(g => esc(g.name)).join('·')} / 약세 ${J.sectors.slice(-2).reverse().map(g => esc(g.name)).join('·')}`);
  return `<div class="card bhl">${o.map(x => `<div>${x}</div>`).join('')}</div>`;
}
function briefBody(prt) {     // prt: 인쇄본은 '새로 뜬 테마'를 1쪽으로 올려 두 장에 맞춤
  const X = D.daily, two = (a, b) => a || b ? `<div class="grid g2 bg">${a}${b}</div>` : '',
    duo = (a, b) => a || b ? `<div class="grid g2 bg duo"><div class="dkr">${a}</div><div class="dus">${b}</div></div>` : '';
  return `${briefHeadline()}
    ${two(briefTop('KR'), briefTop('US'))}
    <div class="bg">${briefFlow()}</div>${prt ? `<div class="bg">${briefRising()}</div>` : ''}
    ${prt ? '' : `<div class="bsw"><span class="small muted">종목·업종 자세히</span><div class="seg"><button class="on" onclick="briefMk('KR',this)">${mkT.KR}</button><button onclick="briefMk('US',this)">${mkT.US}</button></div></div>`}
    ${duo(briefContrib('KR'), briefContrib('US'))}
    ${duo(briefQuad('KR'), briefQuad('US'))}
    ${duo(briefAgree('KR'), briefAgree('US'))}
    ${duo(briefThemes('KR'), briefThemes('US'))}
    ${prt ? '' : `<div class="bg">${briefRising()}</div>`}
    <div class="bg">${briefJP()}</div>
    ${X.fails?.length ? `<div class="note small bfail"><b>이번 실행에서 빠지거나 대체된 자료</b><br>${X.fails.map(esc).join('<br>')}</div>` : ''}`;
}
// 좁은 화면(폰·폴드)에서는 아래쪽 칸을 한 나라씩 보여줌
function briefMk(mk, el) {
  document.querySelector('.brief').classList.toggle('us', mk === 'US');
  el.parentNode.querySelectorAll('button').forEach(b => b.classList.toggle('on', b === el));
}
function viewBrief() {
  if (!D.daily?.markets) return $('#app').innerHTML = '<h2>오늘의 브리프</h2><div class="empty">다음 정기 실행부터 만들어집니다.</div>';
  $('#app').innerHTML = `<div class="brief"><div class="section" style="margin-top:4px"><h2>오늘의 브리프</h2><span class="small muted">${esc(D.daily.asof)} 작성</span><span class="spacer"></span><button class="icon-btn" onclick="printBrief()">PDF로 저장</button></div>${briefBody()}</div>`;
}
/* A4 세로 인쇄용: 새 창에 밝은 화면으로 다시 그린 뒤 인쇄 창을 띄움 (휴대폰은 인쇄 → PDF로 저장) */
async function printBrief() {
  const w = window.open('', '_blank');
  if (!w) return alert('팝업이 차단되었습니다. 이 사이트의 팝업을 허용해 주세요.');
  const css = await fetch('assets/style.css').then(r => r.ok ? r.text() : '').catch(() => '');
  w.document.open();
  w.document.write(`<!doctype html><html lang="ko" style="background:#fff"><head><meta charset="utf-8"><title>오늘의 브리프 ${esc(D.daily.asof.slice(0, 10))}</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css"><style>${css}</style></head>
    <body class="light bprint"><button class="no-print" onclick="print()">PDF로 저장 / 인쇄</button>
    <div class="brief"><div class="bph"><h1>오늘의 브리프</h1><span>${esc(D.daily.asof)} 작성 · Quant Desk</span></div>${briefBody(true).replace(/<a class="bs"[^>]*>([\s\S]*?)<\/a>/g, '<b>$1</b>')}</div></body></html>`);
  w.document.close();
  w.onload = () => setTimeout(() => w.print(), 400);
}

/* ---------------- 매크로 ---------------- */
function regimeCard(title, r) {
  if (!r) return '';
  return `<div class="card"><h3>${title}</h3>
    <div style="display:flex;align-items:baseline;gap:10px"><div class="kpi ${r.cls}">${r.score.toFixed(0)}</div><b class="${r.cls}">${esc(r.label.replace(/ \(.*/, ''))}</b></div>
    ${gauge(r.score)}<div class="small muted">권장 주식 비중 <b class="num">${r.exposure}%</b> · 0 방어 ↔ 100 공격</div>
    <div style="margin-top:8px">${r.components.map(c => `<div class="comp"><span>${esc(c.name)}</span>
      <span class="sig num" style="color:${sigColor(c.signal)}">${c.signal == null ? '-' : sgn(c.signal, 1)}</span><span class="muted">${esc(c.note)}</span></div>`).join('')}</div></div>`;
}
function fgRow(name, o) {
  if (!o || o.score == null) return '';
  return `<div style="margin:8px 0"><div style="display:flex;justify-content:space-between"><span>${name}</span><b class="num">${(+o.score).toFixed(0)} <span class="small muted">${esc(o.rating)}</span></b></div>${gauge(o.score, true)}</div>`;
}
function viewMacro() {
  const m = D.macro; if (!m) return $('#app').innerHTML = '<div class="empty">매크로 데이터 없음</div>';
  const cards = m.cards, p = m.pendulum || {}, lq = m.liquidity, dq = m.dalio;
  const quads = [['골디락스', '성장↑ 물가↓'], ['리플레이션', '성장↑ 물가↑'], ['디플레이션/침체', '성장↓ 물가↓'], ['스태그플레이션', '성장↓ 물가↑']];
  const notable = Object.values(cards).filter(c => c.notable);
  const groups = ['지수', '금리', '환율', '원자재', '신용·유동성', '변동성·심리', '경제지표'];
  const regime = `<div class="grid g2">${regimeCard('<span class="mk kr">KR</span>한국 시장 점수', m.regime?.KR)}${regimeCard('<span class="mk us">US</span>미국 시장 점수', m.regime?.US)}</div>
    ${sub('aux', '보조 지표 3개 <span class="dim small">시장 심리·유동성·경제 계절</span>', `<div class="small muted" style="margin:0 0 10px">보는 기간과 기준이 달라 위 점수와 방향이 다를 수 있습니다. 판단은 위 점수를 기준으로 하고, 여기는 참고로만 보세요.</div><div class="grid g3">
    <div class="card"><h3>시장 진자 <span class="small muted">하워드 막스 · 공포 ↔ 탐욕</span></h3>
      <div style="display:flex;align-items:baseline;gap:10px"><div class="kpi">${p.score != null ? p.score.toFixed(0) : '-'}</div><b>${esc(p.rating)}</b></div>
      ${gauge(p.score, true)}<div class="note" style="margin:8px 0">${esc(p.stance)}</div>
      <div class="small muted">시장폭(50일선 위): KR ${isNum(m.breadth?.KR) ? m.breadth.KR.toFixed(0) : '-'}% · US ${isNum(m.breadth?.US) ? m.breadth.US.toFixed(0) : '-'}% · 공포·탐욕 지수별 추이는 아래 '시장 심리'</div></div>
    <div class="card"><h3>유동성 <span class="small muted">드러켄밀러</span></h3><div style="display:flex;align-items:baseline;gap:10px"><div class="kpi">${lq ? lq.score.toFixed(0) : '-'}</div><b>${lq ? lq.label : ''}</b></div>${lq ? gauge(lq.score) : ''}
      ${lq ? lq.components.map(c => `<div class="comp"><span>${esc(c.name)}</span><span class="sig num" style="color:${sigColor(c.signal)}">${c.signal == null ? '-' : sgn(c.signal, 1)}</span><span class="muted">${esc(c.note)}</span></div>`).join('') : ''}</div>
    <div class="card"><h3>경제 4계절 <span class="small muted">레이 달리오</span></h3><div>현재: <b style="color:var(--accent2)">${dq ? dq.quadrant : '-'}</b> <span class="muted small">${dq ? dq.desc : ''}</span></div>
      <div class="quad">${quads.map(([q, d]) => `<div class="${dq && dq.quadrant === q ? 'on' : ''}"><b>${q}</b><br>${d}</div>`).join('')}</div>
      <div class="small muted" style="margin-top:8px">유리 자산: ${dq ? dq.favored.join(' · ') : '-'}</div>
      <div class="small dim" style="margin-top:4px">성장 <b>${dq ? sgn(dq.growth) : '-'}</b>: ${dq ? dq.growth_parts.map(x => `<span style="color:${x.sign > 0.05 ? 'var(--up)' : x.sign < -0.05 ? 'var(--down)' : 'inherit'}">${x.name} ${x.value}</span>`).join(', ') : ''}<br>물가 <b>${dq ? sgn(dq.inflation) : '-'}</b>: ${dq ? dq.inflation_parts.map(x => `<span style="color:${x.sign > 0.05 ? 'var(--up)' : x.sign < -0.05 ? 'var(--down)' : 'inherit'}">${x.name} ${x.value}</span>`).join(', ') : ''}
      ${dq?.borderline ? '<br><b style="color:var(--warn)">경계 구간</b> — 한 축이 0 근처라 계절이 쉽게 바뀔 수 있음' : ''}</div></div></div>`, false)}`;
  let mk = '';
  for (const g of groups) {
    const cs = Object.values(cards).filter(c => c.group === g);
    if (!cs.length) continue;
    // 경제지표·변동성은 아래 Macro Insight 섹션(해석·다음 발표 포함)과 겹치므로, 그쪽을 불러오면 숨김
    mk += `<div class="${['경제지표', '변동성·심리'].includes(g) ? 'mmdup' : ''}">${sub('mk-' + groups.indexOf(g), `${g} <span class="dim small">${cs.length}개</span>`, `<div class="grid gcards" style="margin-top:8px">${cs.map(mcard).join('')}</div>`, false)}</div>`;
  }
  const F = flowsHtml();
  $('#app').innerHTML = `<h2>시황</h2>
    <div class="subtabs mt" role="tablist">${MT.map(([k, n]) => `<button role="tab" data-k="${k}" onclick="UI.mt='${k}';mtApply()">${n}</button>`).join('')}</div>
    ${sec('regime', '시장 점수', '0 방어 ↔ 100 공격', regime)}
    ${sec('flows', '자금 흐름', '돈이 어디서 빠져 어디로 갔나', F.h)}
    ${notable.length ? sec('notable', '눈에 띄는 변동', '하루 변동폭이 최근 1년 상위 5%', `<div class="grid gcards">${notable.map(mcard).join('')}</div>`) : ''}
    ${sec('mkt', '시장 지표', '지수·금리·환율·원자재·신용 · 카드를 누르면 차트', mk)}
    <div id="mmwrap"><div class="empty">경제지표·일정 불러오는 중…</div></div>
    ${sec('week', '주간 일정', '주요 일정 3개', '<div class="card" id="wkcal"><div class="small muted">불러오는 중…</div></div>')}`;
  F.after();
  mtApply();
  renderMM();
  weekCal();
}
const MT = [['sum', '요약', ['regime', 'notable', 'week']], ['flows', '자금 흐름', ['flows']], ['ind', '지표·심리', ['mkt', 'econ', 'sent']], ['cal', '일정', ['cal']]];
function mtApply() {
  if (!$('.mt')) return;
  const cur = MT.find(t => t[0] === UI.mt) || MT[0];
  document.querySelectorAll('.mt button').forEach(b => { const on = b.dataset.k === cur[0]; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
  for (const [, , ids] of MT) for (const id of ids) { const el = document.getElementById('s-' + id); if (el) { el.style.display = cur[2].includes(id) ? '' : 'none'; if (cur[2].includes(id) && cur[2].length === 1) el.open = true; } }
  const w = $('#mmwrap>.empty,#mmwrap>.note'); if (w) w.style.display = ['ind', 'cal'].includes(cur[0]) ? '' : 'none';
}
function mcard(c) {
  return `<div class="card click mcard ${c.notable ? 'notable' : ''}" onclick="macroChart('${c.key}')">
    <div class="t"><span>${esc(c.name)}</span><span class="dim">${c.date}</span></div>
    <div class="v">${valFmt(c)}</div>
    <div class="chg"><span>1D ${chgFmt(c, c.chg1d)}</span><span>1M ${chgFmt(c, c.chg1m)}</span><span>YTD ${chgFmt(c, c.ytd)}</span><span>1Y ${chgFmt(c, c.chg1y)}</span></div>
    ${spark(c.series)}</div>`;
}
function macroChart(key) {
  const c = D.macro.cards[key];
  openModal(`<h3>${esc(c.name)} <span class="muted small">${c.source} · ${c.date}</span></h3>
    <div class="plan"><div><small>최신</small><b>${valFmt(c)}</b></div><div><small>1주</small><b>${chgFmt(c, c.chg1w)}</b></div>
    <div><small>1개월</small><b>${chgFmt(c, c.chg1m)}</b></div><div><small>3개월</small><b>${chgFmt(c, c.chg3m)}</b></div>
    <div><small>연초 대비</small><b>${chgFmt(c, c.ytd)}</b></div><div><small>1년</small><b>${chgFmt(c, c.chg1y)}</b></div></div>
    <div id="mc" class="chart sm"></div>`, () => {
    const ch = LightweightCharts.createChart($('#mc'), chartTheme());
    const s = ch.addAreaSeries({lineColor: '#7c9cff', topColor: 'rgba(124,156,255,.35)', bottomColor: 'rgba(124,156,255,0)', lineWidth: 2});
    s.setData(c.series.map(([t, v]) => ({time: t, value: v})));
    ch.timeScale().fitContent();
  });
}

/* ---------------- 전략 탭 ---------------- */
const STRAT = {
  trend: {title: '추세추종 · 이평선 정배열 진입', desc: '5>10>20>60>120일선 정배열이 막 완성됐거나(진입 D+N) 임박한 종목. 10일선 근처면 현재가, 멀면 10일선 눌림 대기. 손절 = 20일선−0.5ATR 또는 10일 저점. 청산(12/21 변경) = 고정 목표 없이 종가 20일선 이탈 시 30% 매도, 50일선 이탈 시 나머지 전량 매도 · 표의 목표가는 참고용(52주 고점 또는 2.5R).',
    ind: r => `정배열 <b>${r.aligned_pairs}/4</b>${r.aligned_days ? ` <span class="dim">D+${r.aligned_days}</span>` : ''}<br>20일 이격 <span class="${cls(r.gap20)}">${pct(r.gap20)}</span> · RSI <b>${isNum(r.rsi) ? r.rsi.toFixed(0) : '-'}</b>`,
    head: '추세 지표'},
  value: {title: '가치투자 · 저평가 + 질 + 기술적 확인', desc: '업종 대비 저PER·저PBR + 고ROE 백분위와 적정가(정당 PBR = ROE ÷ 자기자본비용 × BPS) 대비 상승여력. 120일선 하락추세는 가치함정 감점. 목표 = 적정가(최대 +60%).',
    ind: r => `PER <b>${f2(r.per, 1)}</b> ${relx(r.per_rel)} · PBR <b>${f2(r.pbr, 2)}</b> ${relx(r.pbr_rel)}<br>ROE <b>${f2(r.roe, 1)}%</b> · 적정가 ${price(r.fair, r.market)} <span class="${cls(r.upside)}">${pct(r.upside, 0)}</span>`,
    head: '가치 지표 <span class="dim small">(업종 대비 배수)</span>'},
};
// 업종 중앙값 대비 배수 (0.7배 미만 초록 = 싸다, 1.3배 초과 빨강 = 비싸다)
const relx = rel => isNum(rel) ? `<span class="small" style="color:${rel < 0.7 ? 'var(--good)' : rel > 1.3 ? 'var(--bad)' : 'var(--sub)'}">(${rel.toFixed(1)}배)</span>` : '';
// 값 + 업종 중앙값 대비 배수 (0.7배 미만 초록, 1.3배 초과 빨강)
function relv(v, sec, rel, d) {
  if (!isNum(v)) return '-';
  const c = isNum(rel) ? (rel < 0.7 ? 'var(--good)' : rel > 1.3 ? 'var(--bad)' : 'var(--sub)') : 'var(--sub)';
  return `${f2(v, d)}<br><span class="small" style="color:${c}">${isNum(sec) ? f2(sec, d) : '-'}${isNum(rel) ? ' · ' + rel.toFixed(1) + '배' : ''}</span>`;
}
/* ---------------- 종목 스크리너: 시장(코스피200·코스닥150 / 나스닥100·S&P500·그 외) × 전략 ---------------- */
const UNIV = {
  KOSPI: ['KR', '코스피200', r => r.market === 'KR' && r.exchange === 'KOSPI'],
  KOSDAQ: ['KR', '코스닥150', r => r.market === 'KR' && r.exchange === 'KOSDAQ'],
  NDX: ['US', '나스닥100', r => r.market === 'US' && (r.ndx === true || r.exchange === 'NDX')],
  SPX: ['US', 'S&P500', r => r.market === 'US' && r.exchange === 'S&P500'],
  USX: ['US', '그 외 대형주', r => r.market === 'US' && !(r.ndx === true || r.exchange === 'NDX' || r.exchange === 'S&P500')]};
const SNAME = {trend: '추세추종', value: '가치투자', lowpbr: '정책 저PBR', flow: '수급현황'};
const inU = r => (UNIV[UI.su] || UNIV.KOSPI)[2](r);
function viewScreen() {
  if (!UNIV[UI.su]) UI.su = 'KOSPI';
  const mk = UNIV[UI.su][0];
  if (mk === 'US' && ['lowpbr', 'flow'].includes(UI.ss)) UI.ss = 'trend';
  if (!SNAME[UI.ss]) UI.ss = 'trend';
  try { localStorage.qdScreen = JSON.stringify({su: UI.su, ss: UI.ss}); } catch (e) {}
  const ub = k => `<button data-v="${k}" class="${UI.su === k ? 'on' : ''}">${UNIV[k][1]}</button>`;
  const ndxNote = UI.su === 'NDX' && !((D.strat || {}).trend || []).some(r => r.ndx === true) ? '<div class="small muted" style="margin-bottom:6px">나스닥100 중 S&P500에도 있는 종목은 다음 정기 실행부터 이 목록에 함께 나옵니다.</div>' : '';
  $('#app').innerHTML = `<h2>종목 스크리너</h2>
    <div class="mkt"><div class="grp"><span><span class="mk kr">KR</span>국내</span><div class="seg" id="su1">${ub('KOSPI')}${ub('KOSDAQ')}</div></div>
      <div class="grp"><span><span class="mk us">US</span>미국</span><div class="seg" id="su2">${ub('NDX')}${ub('SPX')}${ub('USX')}</div></div></div>
    <div class="seg strat-seg wrap2" id="ss" style="margin-bottom:12px">${Object.entries(SNAME).map(([k, t]) => { const kro = ['lowpbr', 'flow'].includes(k);
      return `<button data-v="${k}" class="${UI.ss === k ? 'on' : ''}" ${kro && mk === 'US' ? 'disabled title="국내 전용"' : ''}>${t}${kro ? ' <span class="small" style="opacity:.75">국내</span>' : ''}</button>`; }).join('')}</div>
    ${ndxNote}<div id="sbody"></div>`;
  const pick = (key) => e => { const v = e.target.closest('button')?.dataset.v; if (v && !e.target.closest('button').disabled) { UI[key] = v; UI.q = ''; viewScreen(); } };
  $('#su1').onclick = pick('su'); $('#su2').onclick = pick('su'); $('#ss').onclick = pick('ss');
  ({trend: () => viewStrat('trend'), value: () => viewStrat('value'), lowpbr: viewLowPbr, flow: viewFlow})[UI.ss]();
}
function viewStrat(k) {
  if (!$('#sbody')) return viewScreen();
  const S = STRAT[k], mk = UNIV[UI.su][0], rows0 = ((D.strat || {})[k] || []).filter(inU);
  const c = D.strat?.cuts?.[`${k}_${mk}`];
  const cutTxt = k === 'trend' ? `<span class="cut">매수 기준 <b class="num">${c ?? 70}점</b>${c ? ' (검증 적용)' : ' (기본)'}</span>` : '';
  const caps = mk === 'US' ? ['ALL', '초대형', '대형', '중형', '소형'] : ['ALL', '대형', '중형', '소형'];
  if (!caps.includes(UI.cap)) UI.cap = 'ALL';
  $('#sbody').innerHTML = `<details class="small muted" style="margin-bottom:10px"><summary style="cursor:pointer"><b style="color:var(--text)">${S.title}</b> — 규칙 보기 ${cutTxt}</summary>
      <div style="margin-top:6px">${S.desc}${k === 'value' ? ' <b>PER·PBR 순위는 업종 중앙값 대비 배수로 매깁니다</b> (국내: KRX 전 종목 업종 분류, 미국: 분석 종목 중 같은 업종).' : ''} 필터: 20일 평균 거래대금 국내 30억·미국 $20M 미만은 매수 제외, 실적 발표 5일 전부터 매수→관심.</div></details>
    <div class="controls">
      <div class="seg" id="sg">${['ALL', '매수', '관심', '매도'].map(x => `<button data-v="${x}" class="${UI.sig === x ? 'on' : ''}">${x === 'ALL' ? '모든 신호' : x}</button>`).join('')}</div>
      <select id="srt"><option value="sig">신호순 (매수→관심)</option><option value="buy">매수점수순</option><option value="sell">매도점수순</option><option value="rr">손익비순</option><option value="rs">상대강도순</option><option value="chg1d">등락률순</option></select>
      <div class="seg" id="cap">${caps.map(x => `<button data-v="${x}" class="${UI.cap === x ? 'on' : ''}" title="${x === '초대형' ? '2,000억$ 이상' : x === '대형' ? (mk === 'US' ? '100억$ 이상' : '10조 이상') : x === '중형' ? (mk === 'US' ? '20억$ 이상' : '1조 이상') : x === '소형' ? (mk === 'US' ? '20억$ 미만' : '1조 미만') : ''}">${x === 'ALL' ? '전체 시총' : x}</button>`).join('')}</div>
      <input id="q" placeholder="종목명/코드 검색" value="${esc(UI.q)}" style="width:150px">
      <label class="small muted">최소 매수점수 <input id="min" type="number" min="0" max="100" step="5" value="${UI.min}" style="width:64px"></label>
    </div><div id="tbl"></div>`;
  $('#srt').value = UI.sort;
  const re = () => { LIM.strat = 0; renderTable(k, rows0); };
  $('#sg').onclick = e => { if (e.target.dataset.v) { UI.sig = e.target.dataset.v; viewStrat(k); } };
  $('#cap').onclick = e => { if (e.target.dataset.v) { UI.cap = e.target.dataset.v; viewStrat(k); } };
  $('#srt').onchange = e => { UI.sort = e.target.value; re(); };
  $('#q').oninput = e => { UI.q = e.target.value; re(); };
  $('#min').oninput = e => { UI.min = +e.target.value || 0; re(); };
  re();
}
/* ---------------- 정책 저PBR (국내) ---------------- */
const LP_W = {비금융: '저평가 20 (PBR 깊이 10 + 업종 내 PBR 순위 10) · <b>순현금·유휴자산 20</b> ((순현금 + 투자부동산·관계기업·투자증권 장부가 × 70%) ÷ 시총, 50%↑ 만점) · <b>실적 25</b> (ROE 10 + 매출성장 5 + 영업이익률 5 + FCF 5) · <b>자사주 20</b> (15%↑ 만점) · 주주환원 10 (배당수익률 + 밸류업 고배당 명단 + 배당 증가) · 정책 명단 5 (거래소 저PBR 공표 3 + 밸류업 우수 2)',
  금융: '저평가 25 (PBR 깊이 15 + 업종 내 10) · <b>ROE 25</b> (12%↑ 만점) · 자사주 15 · <b>주주환원 25</b> (배당수익률 15 + 배당성향 5 + 밸류업 고배당 명단 5) · 정책 명단 10 (거래소 저PBR 공표 5 + 밸류업 우수 5)'};
function viewLowPbr() {
  if (!$('#sbody')) return viewScreen();
  const all = ((D.strat || {}).lowpbr || []).filter(inU), G = UI.lpg || '비금융';
  const rows0 = all.filter(r => (r.group || '비금융') === G);
  const nPol = rows0.filter(r => r.has_policy).length, nCash = rows0.filter(r => r.has_cash).length;
  $('#sbody').innerHTML = `<details class="note small" style="margin-bottom:10px"><summary style="cursor:pointer"><b>왜 지금 저PBR인가 · 점수 기준</b> (펼치기)</summary>자기주식 소각 의무화(3차 상법, 2026.3 시행), 거래소 저PBR 기업 151곳 공표(11월), 대통령 직속 자본시장 대전환위원회(위원장 김용범, 11월 말 출범),
      2026 세제개편안의 자기주식 과세·최대주주 주식평가 개편 논의. 점수는 <b>'현금이 많고, 실제로 돈을 벌고, 자사주를 많이 가진 저PBR'</b>을 가장 높게 보도록 짰습니다.
      최대주주 지분·지주사 여부는 점수에 넣지 않고 참고로만 표시합니다(소액주주 권리 행사에 기대는 이벤트는 한국에서 드물다고 보고). <b>백테스트 전 가설 점수이며 매수 신호가 아닙니다.</b>
      <div style="margin-top:6px">${G} 점수(100) = ${LP_W[G]}.<br>PBR = 현재가 ÷ DART 주당순자산. 자사주·최대주주·배당·현금/차입금은 DART 공시(30일마다 갱신) — 현재 ${nPol}/${rows0.length}종목 수집${G === '비금융' ? `, 순현금 ${nCash}종목` : ''}. 명단은 거래소 밸류업 포털 파일(config 폴더).</div></details>
    <div class="seg" id="lpg" style="margin-bottom:8px">${['비금융', '금융'].map(g => `<button data-v="${g}" class="${G === g ? 'on' : ''}">${g} <span class="dim">${all.filter(r => (r.group || '비금융') === g).length}</span></button>`).join('')}</div>
    <div class="controls">
      <div class="seg" id="lp">${[['0.5', 'PBR 0.5 미만'], ['0.7', '0.7 미만'], ['1.0', '1.0 미만'], ['1.3', '전체']].map(([v, t]) => `<button data-v="${v}" class="${UI.lp === v ? 'on' : ''}">${t}</button>`).join('')}</div>
      <div class="seg wrap2" id="lpk">${[['ALL', '전체'], ['KRX', '거래소 저PBR 공표'], ['HDIV', '밸류업 고배당'], ...(G === '비금융' ? [['CASH', '순현금·유휴자산 30%↑'], ['GROW', '매출 성장']] : [['ROE', 'ROE 10%↑']]), ['TRE', '자사주 5%↑'], ['UP', '120일선 위']].map(([v, t]) => `<button data-v="${v}" class="${UI.lpk === v ? 'on' : ''}">${t}</button>`).join('')}</div>
      <div class="seg" id="cap">${['ALL', '대형', '중형', '소형'].map(x => `<button data-v="${x}" class="${UI.cap === x ? 'on' : ''}">${x === 'ALL' ? '전체 시총' : x}</button>`).join('')}</div>
      <input id="q" placeholder="종목명/코드 검색" value="${esc(UI.q)}" style="width:150px">
    </div><div id="tbl"></div>`;
  if (!['ALL', '대형', '중형', '소형'].includes(UI.cap)) UI.cap = 'ALL';
  for (const id of ['lp', 'lpk', 'cap', 'lpg']) $('#' + id).onclick = e => { const v = e.target.closest('button')?.dataset.v; if (v) { UI[id] = v; if (id === 'lpg') UI.lpk = 'ALL'; viewLowPbr(); } };
  $('#q').oninput = e => { UI.q = e.target.value; LIM.lp = 0; renderLowPbr(rows0, G); };
  LIM.lp = 0; window._lpRows = rows0; renderLowPbr(rows0, G);
}
function renderLowPbr(rows0, G) {
  const q = UI.q.trim().toLowerCase(), mx = +UI.lp;
  const kf = {ALL: () => true, KRX: r => r.krx_lowpbr, HDIV: r => r.valueup_hdiv, CASH: r => (r.nav_ratio || 0) >= 0.3, GROW: r => (r.rev_growth || 0) >= 0.1,
    ROE: r => (r.roe || 0) >= 10, TRE: r => (r.treasury_pct || 0) >= 5, UP: r => r.above120}[UI.lpk] || (() => true);
  let rows = rows0.filter(r => r.pbr < mx && kf(r) && (UI.cap === 'ALL' || capBucket(r) === UI.cap) && (!q || r.name.toLowerCase().includes(q) || r.code.includes(q)));
  const total = rows.length; rows = lim('lp', rows);
  if (!rows.length) return $('#tbl').innerHTML = '<div class="empty">조건에 맞는 종목이 없습니다.</div>';
  const pv = (v, d = 1) => isNum(v) ? v.toFixed(d) + '%' : '-', rp = (v, d = 0) => isNum(v) ? `<span class="${cls(v)}">${(v * 100).toFixed(d)}%</span>` : '-';
  const fin = G === '금융';
  const head = fin ? ['ROE', '자사주', '배당수익률', '배당성향'] : ['순현금/시총<br><span class="dim small">유휴자산 포함</span>', 'ROE', '매출성장', '영업이익률', '자사주', '배당수익률'];
  const cells = r => fin ? [`<span class="${cls(r.roe)}">${pv(r.roe)}</span>`, pv(r.treasury_pct), isNum(r.div_yield) ? (r.div_yield * 100).toFixed(1) + '%' : '-', pv(r.payout, 0)]
    : [`${rp(r.nc_ratio)}<br><span class="small">${isNum(r.nav_ratio) && r.nav_ratio !== r.nc_ratio ? rp(r.nav_ratio) : ''}</span>`, `<span class="${cls(r.roe)}">${pv(r.roe)}</span>`, rp(r.rev_growth), rp(r.op_margin), pv(r.treasury_pct), isNum(r.div_yield) ? (r.div_yield * 100).toFixed(1) + '%' : '-'];
  $('#tbl').innerHTML = `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th class="l">점수</th><th>PBR</th><th class="hm">업종 내</th>
    ${head.map((h, i) => `<th class="${i > 1 ? 'hm' : ''}">${h}</th>`).join('')}<th class="hm">최대주주<br><span class="dim small">참고</span></th><th class="l hm">포인트</th></tr></thead><tbody>
    ${rows.map(r => `<tr onclick="detail('value','KR','${r.code}', findRow('value','KR','${r.code}') || ${esc(JSON.stringify({name: r.name, sector: r.sector}))})">
      <td class="l name"><b>${esc(r.name)}</b><small>${r.code} · ${r.exchange || r.market}${r.sector ? ' · ' + esc(r.sector) : ''}${r.mcap ? ` · ${capBucket(r)} ${capTxt(r)}` : ''}</small></td>
      <td class="num">${price(r.price, 'KR')}<br><span class="small ${cls(r.chg1d)}">${pct(r.chg1d)}</span></td>
      <td class="l num" title="${esc(Object.entries(r.breakdown || {}).map(([k, v]) => k + ' ' + v).join(' · '))}">${bar(r.score, 'var(--accent)')}${r.score.toFixed(0)}<br><span class="dim small">${esc(Object.entries(r.breakdown || {}).filter(([, v]) => v).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([k, v]) => k + ' ' + v).join(' · '))}</span></td>
      <td class="num"><b>${f2(r.pbr, 2)}</b></td><td class="num hm">${isNum(r.sec_pbr_pct) ? '하위 ' + Math.max(1, r.sec_pbr_pct) + '%' : '-'}</td>
      ${cells(r).map((c, i) => `<td class="num ${i > 1 ? 'hm' : ''}">${c}</td>`).join('')}
      <td class="num hm dim">${pv(r.major_pct, 0)}</td>
      <td class="l hm">${(r.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join('')}${r.above120 === false ? '<span class="tag" style="color:var(--down)">120일선 아래</span>' : ''}</td></tr>`).join('')}</tbody></table></div>
    ${moreBtn('lp', total, `renderLowPbr(window._lpRows, '${G}')`)}
    <div class="small dim" style="margin-top:6px">점수 아래 작은 글씨는 점수가 가장 큰 두 항목 (마우스를 올리면 전체) · 업종 내 = 같은 업종에서 PBR이 낮은 순위</div>`;
}

/* ---------------- 수급현황 (국내) ---------------- */
const eok = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : ''}${Math.round(v / 1e8).toLocaleString('ko-KR')}억</span>` : '-';
const runTxt = v => !isNum(v) || v === 0 ? '<span class="dim">-</span>' : `<span class="${cls(v)}">${v > 0 ? '+' : '−'}${Math.abs(v)}일</span>`;
function flowSummary(r) {
  if (!isNum(r.int5)) return '<span class="muted">-</span>';
  return `<div class="small" style="line-height:1.9">
    <div>5일 순매수 강도 <b class="num ${cls(r.int5)}">${sgn(r.int5, 2)}</b> <span class="dim">(외인 ${sgn(r.f_int5, 2)} · 기관 ${sgn(r.i_int5, 2)}) — 5일 순매수대금이 하루 평균 거래대금의 몇 배인지</span></div>
    <div>20일 순매수 강도 <b class="num ${cls(r.int20)}">${sgn(r.int20, 2)}</b></div>
    <div>외국인 5일 ${eok(r.f_val5)} · 20일 ${eok(r.f_val20)}</div><div>기관 5일 ${eok(r.i_val5)} · 20일 ${eok(r.i_val20)}</div>
    ${isNum(r.p_val5) ? `<div class="dim">└ 연기금 ${eok(r.p_val5)} · 투신 ${eok(r.t_val5)} · 사모 ${eok(r.s_val5)} (5일) · 연기금 연속 ${runTxt(r.p_run)}</div>` : ''}
    <div>동반 연속 ${runTxt(r.both_run)} · 외인 연속 ${runTxt(r.f_run)} · 기관 연속 ${runTxt(r.i_run)} <span class="dim">(+ 순매수, − 순매도)</span></div>
    <div>외인보유율 ${isNum(r.fr) ? r.fr.toFixed(2) + '%' : '-'} <span class="${cls(r.fr_chg20)}">${isNum(r.fr_chg20) ? '(20일 ' + sgn(r.fr_chg20, 2) + '%p)' : ''}</span></div>
    <div class="dim">수급 기준일 ${esc(r.flow_asof || '-')} · 강도 순위 상위 ${Math.max(1, Math.round(100 - (r.buy || 0)))}%</div></div>`;
}
function viewFlow() {
  if (!$('#sbody')) return viewScreen();
  const rows0 = ((D.strat || {}).flow || []).filter(r => r.market === 'KR' && inU(r));
  const asof = rows0.map(r => r.flow_asof).filter(Boolean).sort().pop() || '-';
  if (!['ALL', '대형', '중형', '소형'].includes(UI.cap)) UI.cap = 'ALL';
  $('#sbody').innerHTML = `<details class="muted small" style="margin-bottom:10px"><summary style="cursor:pointer"><b style="color:var(--text)">수급현황 읽는 법</b> · 수급 기준일 ${esc(asof)}</summary><div style="margin-top:6px">외국인·기관의 순매수/순매도가 거래 규모에 비해 얼마나 강한지 보여줍니다.
    <b>강도</b> = 기간 순매수대금 ÷ 20일 평균 하루 거래대금 (예: +0.50 = 5일 동안 하루 거래대금의 절반만큼 순매수). 강도 상·하위 25종목 중 ±0.05 이상을 '관심'으로 표시합니다.
    매수·매도 신호가 아니라 관찰용입니다 — 순매도가 강해도 그 자체로 매도 근거로 쓰지 않고, 추세·가치 신호와 함께 보세요.</div></details>
    <div class="controls">
      <div class="seg wrap2" id="fside">${[['BUY', '순매수 강도 상위'], ['SELL', '순매도 강도 상위'], ['RUN', '연속 순매수일'], ['ALL', '전체 (강도 절댓값)']].map(([v, t]) => `<button data-v="${v}" class="${UI.fside === v ? 'on' : ''}">${t}</button>`).join('')}</div>
      ${UI.fside === 'RUN' ? `<div class="seg wrap2" id="frun">${[['both', '외인·기관 동반'], ['f', '외국인'], ['i', '기관'], ['p', '연기금']].map(([v, t]) => `<button data-v="${v}" class="${UI.frun === v ? 'on' : ''}">${t}</button>`).join('')}</div>` : ''}
      <div class="seg" id="fper">${[['5', '5일'], ['20', '20일']].map(([v, t]) => `<button data-v="${v}" class="${UI.fper === v ? 'on' : ''}">${t}</button>`).join('')}</div>
      <div class="seg" id="cap">${['ALL', '대형', '중형', '소형'].map(x => `<button data-v="${x}" class="${UI.cap === x ? 'on' : ''}" title="${x === '대형' ? '10조 이상' : x === '중형' ? '1조 이상' : x === '소형' ? '1조 미만' : ''}">${x === 'ALL' ? '전체 시총' : x}</button>`).join('')}</div>
      <label class="small"><input type="checkbox" id="fonly" ${UI.fonly ? 'checked' : ''}> 관심 종목만</label>
      <input id="q" placeholder="종목명/코드 검색" value="${esc(UI.q)}" style="width:150px">
    </div><div id="tbl"></div>`;
  window._flRows = rows0;
  const re = () => { LIM.fl = 0; renderFlow(rows0); };
  for (const id of ['fside', 'fper', 'cap', 'frun']) if ($('#' + id)) $('#' + id).onclick = e => { if (e.target.dataset.v) { UI[id] = e.target.dataset.v; viewFlow(); } };
  $('#fonly').onchange = e => { UI.fonly = e.target.checked; re(); };
  $('#q').oninput = e => { UI.q = e.target.value; re(); };
  re();
}
function renderFlow(rows0) {
  const q = UI.q.trim().toLowerCase(), P = UI.fper, ik = P === '5' ? 'int5' : 'int20', fk = P === '5' ? 'f_val5' : 'f_val20', nk = P === '5' ? 'i_val5' : 'i_val20';
  const want = UI.fside === 'BUY' ? '순매수 관심' : UI.fside === 'SELL' ? '순매도 관심' : null;
  const rk = {both: 'both_run', f: 'f_run', i: 'i_run', p: 'p_run'}[UI.frun] || 'both_run';
  let rows = rows0.filter(r => isNum(r[ik]) && (UI.cap === 'ALL' || capBucket(r) === UI.cap) && (!q || r.name.toLowerCase().includes(q) || r.code.includes(q))
    && (!UI.fonly || (want ? r.signal === want : r.signal !== '중립'))
    && (UI.fside !== 'BUY' || r[ik] > 0) && (UI.fside !== 'SELL' || r[ik] < 0) && (UI.fside !== 'RUN' || (r[rk] || 0) >= 2));
  rows.sort(UI.fside === 'BUY' ? (a, b) => b[ik] - a[ik] : UI.fside === 'SELL' ? (a, b) => a[ik] - b[ik]
    : UI.fside === 'RUN' ? (a, b) => (b[rk] - a[rk]) || (b[ik] - a[ik]) : (a, b) => Math.abs(b[ik]) - Math.abs(a[ik]));
  const total = rows.length; rows = lim('fl', rows);
  if (!rows.length) return $('#tbl').innerHTML = `<div class="empty">조건에 맞는 종목이 없습니다.${UI.fside === 'RUN' && UI.frun === 'p' ? ' (연기금은 KRX 기관 세부 수집 후 표시)' : ' (KRX 수급 수집 전이면 비어 있을 수 있습니다)'}</div>`;
  const pk = P === '5' ? '_val5' : '_val20', hasSub = rows.some(r => isNum(r['p' + pk]));
  const tagCls = s => s === '순매수 관심' ? 'up" style="color:var(--up);border-color:var(--up)' : s === '순매도 관심' ? 'down" style="color:var(--down);border-color:var(--down)' : 'dim';
  const runs = r => [['동반', r.both_run], ['외인', r.f_run], ['기관', r.i_run], ...(hasSub ? [['연기금', r.p_run]] : [])].map(([n, v]) => `${n} ${runTxt(v)}`).join(' · ');
  $('#tbl').innerHTML = `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th class="l hm">상태</th><th>${P}일 강도</th>
    <th class="l">순매수 ${P}일 <span class="dim small hm">외국인 / 기관</span></th>${hasSub ? `<th class="l hm">기관 세부 ${P}일</th>` : ''}<th class="l hm">연속 순매수일 <span class="dim small">(+매수 −매도)</span></th><th class="hm">외인보유율</th><th class="l hm">메모</th></tr></thead><tbody>
    ${rows.map(r => `<tr onclick="detail('flow','KR','${r.code}')">
      <td class="l name"><b>${esc(r.name)}</b><small>${r.code} · ${esc(r.sector || r.exchange)}${r.mcap ? ` · ${capBucket(r)} ${capTxt(r)}` : ''}</small></td>
      <td class="num">${price(r.price, 'KR')}<br><span class="small ${cls(r.chg1d)}">${pct(r.chg1d)}</span> <span class="small dim hm">5일 <span class="${cls(r.chg5)}">${pct(r.chg5)}</span></span></td>
      <td class="l hm"><span class="tag ${tagCls(r.signal)}">${esc(r.signal)}</span></td>
      <td class="num"><b class="${cls(r[ik])}">${sgn(r[ik], 2)}</b><br>${bar(Math.min(100, Math.abs(r[ik]) * 100), r[ik] >= 0 ? 'var(--up)' : 'var(--down)')}</td>
      <td class="l num" style="white-space:nowrap">외 ${eok(r[fk])}<br>기 ${eok(r[nk])}</td>
      ${hasSub ? `<td class="l num hm small" style="white-space:nowrap">연기금 ${eok(r['p' + pk])}<br>투신 ${eok(r['t' + pk])} · 사모 ${eok(r['s' + pk])}</td>` : ''}
      <td class="l hm small" style="white-space:nowrap">${runs(r)}</td>
      <td class="num hm">${isNum(r.fr) ? r.fr.toFixed(1) + '%' : '-'}<br><span class="small ${cls(r.fr_chg20)}">${isNum(r.fr_chg20) ? '20일 ' + sgn(r.fr_chg20, 2) + '%p' : ''}</span></td>
      <td class="l hm">${(r.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join('')}${r.earnings ? `<span class="tag">실적 ${esc(r.earnings.slice(5))}</span>` : ''}</td></tr>`).join('')}</tbody></table></div>
    ${moreBtn('fl', total, 'renderFlow(window._flRows)')}
    <div class="small dim" style="margin-top:6px">행을 누르면 차트와 최근 15일 수급</div>`;
}
const SIG_RANK = {매수: 0, 관심: 1, 중립: 2, 매도: 3};
function renderTable(k, rows0) {
  const S = STRAT[k], q = UI.q.trim().toLowerCase();
  let rows = rows0.filter(r => (UI.sig === 'ALL' || r.signal === UI.sig) && r.buy >= UI.min && (UI.cap === 'ALL' || capBucket(r) === UI.cap)
    && (!q || r.name.toLowerCase().includes(q) || r.code.toLowerCase().includes(q)));
  const key = UI.sort, nv = x => isNum(x) ? x : -1e9;
  rows.sort(key === 'sig' ? (a, b) => ((SIG_RANK[a.signal] ?? 2) - (SIG_RANK[b.signal] ?? 2)) || (b.buy - a.buy) : (a, b) => nv(b[key]) - nv(a[key]));
  const total = rows.length; rows = lim('strat', rows);
  if (!rows.length) return $('#tbl').innerHTML = '<div class="empty">조건에 맞는 종목이 없습니다.</div>';
  const rrc = r => r.rr >= 2 ? 'var(--good)' : r.rr >= 1.5 ? 'var(--warn)' : 'var(--sub)';
  $('#tbl').innerHTML = `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th class="l">점수 <span class="dim small">매수 / 매도</span></th><th class="l">신호</th>
    <th class="l hm">${S.head}</th><th class="l hm">매매 계획</th><th class="l hm">태그</th></tr></thead><tbody>
    ${rows.map(r => `<tr onclick="detail('${k}','${r.market}','${r.code}')">
      <td class="l name"><b>${esc(r.name)}</b><small>${r.code} · ${esc(r.sector || r.exchange || r.market)}${r.mcap ? ` · ${capBucket(r)} ${capTxt(r)}` : ''}</small></td>
      <td class="num">${price(r.price, r.market)}<br><span class="small ${cls(r.chg1d)}">${pct(r.chg1d)}</span></td>
      <td class="l num">${bar(r.buy, 'var(--up)')}<b>${r.buy.toFixed(0)}</b><br><span class="small dim">매도 ${r.sell.toFixed(0)}</span></td>
      <td class="l"><span class="tag s-${r.signal}">${r.signal}</span></td>
      <td class="ind hm">${S.ind(r)}</td>
      <td class="plan2 num hm">진입 <b>${price(r.entry, r.market)}</b> <span class="dim">${esc(r.entry_type || '')}</span><br>
        손절 <span class="down">${price(r.stop, r.market)} (${pct(-r.risk_pct)})</span><br>
        목표 <span class="up">${price(r.target, r.market)} (${pct(r.reward_pct)})</span> · <b style="color:${rrc(r)}">${f2(r.rr, 1)}R</b></td>
      <td class="l hm">${(r.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join('')}</td></tr>`).join('')}</tbody></table></div>
    ${moreBtn('strat', total, `renderTable('${k}', ((D.strat || {})['${k}'] || []).filter(inU))`)}
    <div class="small dim" style="margin-top:6px">R = 손익비(목표까지 이익 ÷ 손절까지 손실) · 행을 누르면 차트·점수 근거·포지션 계산<span class="om"> · 휴대폰에서는 지표·매매 계획·태그를 종목을 누르면 볼 수 있습니다</span></div>`;
}

/* ---------------- 종목 상세 ---------------- */
function findRow(k, mk, code) { return ((D.strat || {})[k] || []).find(r => r.market === mk && r.code === code); }
function brk(obj, color) {
  if (!obj) return '';
  const mx = Math.max(25, ...Object.values(obj).map(v => Math.abs(v)));
  return Object.entries(obj).map(([n, v]) => `<div class="brk"><span class="muted">${esc(n)}</span><span class="b"><i style="width:${Math.abs(v) / mx * 100}%;background:${v < 0 ? 'var(--bad)' : color}"></i></span><span class="num" style="text-align:right">${sgn(v, 0)}</span></div>`).join('');
}
async function detail(k, mk, code, planOverride) {
  const r = planOverride || findRow(k, mk, code) || {};
  const others = ['trend', 'value', 'flow'].map(s => [s, findRow(s, mk, code)]).filter(x => x[1]);
  const cap0 = mk === 'US' ? 100000 : 100000000;
  openModal(`<h3 style="font-size:18px">${esc(r.name || code)} <span class="muted small">${code} · ${mk}${r.sector ? ' · ' + esc(r.sector) : ''}</span> <button class="icon-btn" style="font-size:12px" onclick="printReport('${mk}','${code}')">🖨 PDF 리포트</button>${posInputs(mk)}</h3>
    <div class="small muted">${others.map(([s, o]) => s === 'flow' ? `<span class="tag">수급 ${esc(o.signal)} · 5일 강도 ${sgn(o.int5, 2)} · 외인 ${eok(o.f_val5)} · 기관 ${eok(o.i_val5)}</span>` : `<span class="tag">${{trend: '추세', value: '가치'}[s]} 매수 ${o.buy.toFixed(0)} / 매도 ${o.sell.toFixed(0)} <span class="s-${o.signal}" style="padding:0 4px;border-radius:4px">${o.signal}</span></span>`).join('')}</div>
    ${r.entry ? `<div class="plan"><div><small>진입가 · ${esc(r.entry_type)}</small><b>${price(r.entry, mk)}</b></div>
      <div><small>손절가</small><b class="down">${price(r.stop, mk)}</b> <span class="small dim">${pct(-r.risk_pct)}</span></div>
      <div><small>목표가</small><b class="up">${price(r.target, mk)}</b> <span class="small dim">${pct(r.reward_pct)}</span></div>
      <div><small>손익비</small><b>${f2(r.rr, 2)}</b></div><div><small>보유기간</small><b style="font-size:14px">${esc(r.horizon || '-')}</b></div></div>
      ${r.exit_rule ? `<div class="note small" style="margin:6px 0"><b>청산 규칙</b> ${esc(r.exit_rule)}</div>` : ''}` : ''}
    <div class="legend"><span><i style="background:#f5b021"></i>MA5</span><span><i style="background:#ff7ab6"></i>MA10</span><span><i style="background:#20d3c2"></i>MA20</span><span><i style="background:#7c9cff"></i>MA60</span><span><i style="background:#a78bfa"></i>MA120</span><span><i style="background:#8b94a7"></i>매물대(POC)</span></div>
    <div id="dc" class="chart"></div>
    <div class="grid g2" style="margin-top:12px">
      <div class="card"><h3>${k === 'flow' ? '수급 요약' : '점수 근거'}</h3>${k === 'flow' ? flowSummary(r) : r.buy_break ? `<div class="small muted">매수 ${r.buy?.toFixed(0)}</div>${brk(r.buy_break, 'var(--up)')}<div class="small muted" style="margin-top:8px">매도 ${r.sell?.toFixed(0)}</div>${brk(r.sell_break, 'var(--down)')}` : (r.checks ? r.checks.map(c => `<div class="${c.ok ? 'ok' : c.ok === false ? 'no' : 'dim'}">${c.ok ? '✓' : c.ok === false ? '✗' : '–'} ${esc(c.label)}</div>`).join('') : '<span class="muted">-</span>')}</div>
      <div class="card"><h3>포지션 계산 (고정 리스크)</h3>
        <div class="controls"><label class="small">투자원금 <input id="cap" type="number" value="${cap0}" style="width:140px"></label>
        <label class="small">1회 리스크 % <input id="rk" type="number" value="1" step="0.25" style="width:70px"></label></div>
        <div id="pos" class="small"></div><div id="flowtbl" style="margin-top:10px"></div></div></div>`, async () => {
    const calc = () => {
      const cap = +$('#cap').value, rk = +$('#rk').value / 100;
      if (!r.entry || !r.stop || r.entry <= r.stop) return $('#pos').innerHTML = '<span class="muted">진입/손절가가 없는 종목입니다.</span>';
      let qty = Math.floor(cap * rk / (r.entry - r.stop)); const amt = qty * r.entry, w = amt / cap;
      $('#pos').innerHTML = `수량 <b class="num">${qty.toLocaleString()}주</b> · 매수금액 <b class="num">${price(amt, mk)}</b> (원금의 ${(w * 100).toFixed(1)}%)<br>
        손절 시 손실 <b class="down num">${price(qty * (r.entry - r.stop), mk)}</b> · 목표 도달 시 수익 <b class="up num">${price(qty * (r.target - r.entry), mk)}</b>
        ${w > 0.25 ? '<div class="note">한 종목 비중이 25%를 넘습니다. 손절폭이 좁아서 생긴 결과이니 비중 상한을 따로 두세요.</div>' : ''}`;
    };
    $('#cap').oninput = calc; $('#rk').oninput = calc; calc();
    const j = await fetch(`data/charts/${mk}_${code}.json`).then(x => x.ok ? x.json() : null).catch(() => null);
    if (!j) return $('#dc').innerHTML = '<div class="empty">차트 데이터 없음</div>';
    stockChart($('#dc'), j, mk, r);
    if (j.flows) $('#flowtbl').innerHTML = `<h3>최근 수급 (주, 순매수량)</h3><div class="tablewrap" style="max-height:220px;overflow:auto"><table><thead><tr><th class="l">날짜</th><th>외국인</th><th>기관</th><th>외인보유율</th></tr></thead><tbody>
      ${j.flows.slice(-15).reverse().map(f => `<tr><td class="l">${f[0]}</td><td class="num ${cls(f[1])}">${isNum(f[1]) ? Math.round(f[1]).toLocaleString() : '-'}</td><td class="num ${cls(f[2])}">${isNum(f[2]) ? Math.round(f[2]).toLocaleString() : '-'}</td><td class="num">${isNum(f[3]) ? f[3].toFixed(2) + '%' : '-'}</td></tr>`).join('')}</tbody></table></div>`;
  });
}
/* 캔들 + 이평선 + 거래량 + (진입·손절·목표·POC) — 종목 상세·수급 업종 상세 공용 */
function stockChart(el, j, mk, r = {}) {
    const ch = LightweightCharts.createChart(el, {...chartTheme(), localization: {priceFormatter: v => mk === 'US' ? v.toFixed(2) : Math.round(v).toLocaleString('ko-KR')}});
    const up = getComputedStyle(document.body).getPropertyValue('--up').trim(), dn = getComputedStyle(document.body).getPropertyValue('--down').trim();
    const cs = ch.addCandlestickSeries({upColor: up, downColor: dn, borderUpColor: up, borderDownColor: dn, wickUpColor: up, wickDownColor: dn});
    const bars = j.bars.map(b => ({time: b[0], open: b[1], high: b[2], low: b[3], close: b[4]}));
    const show = bars.slice(-200);
    cs.setData(show);
    const closes = j.bars.map(b => b[4]);
    [[5, '#f5b021'], [10, '#ff7ab6'], [20, '#20d3c2'], [60, '#7c9cff'], [120, '#a78bfa']].forEach(([n, c]) => {
      const pts = [];
      for (let i = n - 1; i < closes.length; i++) { let s = 0; for (let k2 = i - n + 1; k2 <= i; k2++) s += closes[k2]; pts.push({time: j.bars[i][0], value: s / n}); }
      ch.addLineSeries({color: c, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false}).setData(pts.filter(p => p.time >= show[0].time));
    });
    const vs = ch.addHistogramSeries({priceFormat: {type: 'volume'}, priceScaleId: 'v', lastValueVisible: false, priceLineVisible: false});
    ch.priceScale('v').applyOptions({scaleMargins: {top: 0.82, bottom: 0}});
    vs.setData(j.bars.slice(-200).map(b => ({time: b[0], value: b[5], color: b[4] >= b[1] ? up + '66' : dn + '66'})));
    const L = LightweightCharts.LineStyle;
    if (r.entry) cs.createPriceLine({price: r.entry, color: '#f5b021', lineWidth: 1, lineStyle: L.Dashed, title: '진입'});
    if (r.stop) cs.createPriceLine({price: r.stop, color: dn, lineWidth: 1, lineStyle: L.Dashed, title: '손절'});
    if (r.target) cs.createPriceLine({price: r.target, color: up, lineWidth: 1, lineStyle: L.Dashed, title: '목표'});
    if (j.poc) cs.createPriceLine({price: j.poc, color: '#8b94a7', lineWidth: 1, lineStyle: L.Dotted, title: 'POC'});
    ch.timeScale().fitContent();
    return ch;
}

/* ---------------- 시황 > 외국인·기관 수급: 업종 → 종목별 순매수 금액 → 종목 상세 ---------------- */
const KS = {sec: '', sort: 's20'};
const eokN = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : ''}${Math.round(v / 1e8).toLocaleString('ko-KR')}</span>` : '<span class="dim">-</span>';
const KS_SORT = {s20: ['외+기 20일', x => x.f20 + x.i20], s5: ['외+기 5일', x => x.f5 + x.i5], f20: ['외국인 20일', x => x.f20], i20: ['기관 20일', x => x.i20], int20: ['강도', x => x.int20 ?? -9], mcap: ['시총', x => x.mcap || 0]};
function krSector(sec) {
  const KM = D.sum?.kr_market || {}, secs = KM.secs || [];
  if (sec !== undefined) KS.sec = sec;
  const b = secs.find(x => x.sector === KS.sec);
  const opts = `<select onchange="krSector(this.value)" style="font-size:14px"><option value="">전체 업종 (${secs.length})</option>${secs.map(x => `<option value="${esc(x.sector)}" ${x.sector === KS.sec ? 'selected' : ''}>${esc(x.sector)} · ${Math.round((x.f20 + x.i20) / 1e8).toLocaleString('ko-KR')}억</option>`).join('')}</select>`;
  if (!b) {   // 업종 목록
    openModal(`<h3 style="font-size:18px">업종별 외국인·기관 순매수 <span class="small muted">단위 억원 · 수급 탭 ${KM.n}종목 합산</span></h3>
      <div class="controls">${opts}</div>
      <div class="tablewrap"><table><thead><tr><th class="l">업종</th><th>외국인 5일</th><th>외국인 20일</th><th>기관 5일</th><th>기관 20일</th><th>합계 20일</th></tr></thead><tbody>
      ${secs.map(x => `<tr onclick="krSector(${esc(JSON.stringify(x.sector))})"><td class="l"><b>${esc(x.sector)}</b> <span class="dim small">${x.n}종목</span></td><td class="num">${eokN(x.f5)}</td><td class="num">${eokN(x.f20)}</td><td class="num">${eokN(x.i5)}</td><td class="num">${eokN(x.i20)}</td><td class="num"><b>${eokN(x.f20 + x.i20)}</b></td></tr>`).join('')}</tbody></table></div>
      <div class="small dim">행을 누르면 업종 안 종목별 금액.</div>`);
    return;
  }
  const [, key] = KS_SORT[KS.sort], rows = [...b.stocks].sort((x, y) => key(y) - key(x));
  const tot = b.f20 + b.i20, mx = Math.max(1, ...rows.map(x => Math.abs(x.f20 + x.i20)));
  openModal(`<h3 style="font-size:18px">${esc(b.sector)} <span class="small muted">${b.n}종목 · 시총 ${b.mcap ? (b.mcap / 1e12).toFixed(1) + '조' : '-'} · 단위 억원</span></h3>
    <div class="controls">${opts} <span class="small muted">정렬</span> ${Object.entries(KS_SORT).map(([k, [n]]) => `<button class="icon-btn" style="font-size:12px;${KS.sort === k ? 'border-color:var(--accent);color:var(--accent)' : ''}" onclick="KS.sort='${k}';krSector()">${n}</button>`).join(' ')}</div>
    <div class="plan"><div><small>외국인 5일 / 20일</small><b>${eokN(b.f5)}억</b><small>20일 ${eokN(b.f20)}억</small></div><div><small>기관 5일 / 20일</small><b>${eokN(b.i5)}억</b><small>20일 ${eokN(b.i20)}억</small></div>
      <div><small>외+기 20일 합계</small><b>${eokN(tot)}억</b></div></div>
    <div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th class="hm">PER · PBR</th><th>외국인<br><span class="dim small">20일 / 5일·당일</span></th><th>기관<br><span class="dim small">20일 / 5일·당일</span></th><th>외+기 20일</th><th class="hm">강도<br><span class="dim small">20일</span></th></tr></thead><tbody>
    ${rows.map(x => { const t = x.f20 + x.i20; return `<tr onclick="krStock('${x.code}')"><td class="l name"><b>${esc(x.name)}</b>${x.both >= 2 ? ` <span class="tag" style="color:var(--up);border-color:var(--up)">동반 ${x.both}일</span>` : ''}<small>${x.mcap ? capTxt({mcap: x.mcap, market: 'KR'}) + ' · ' : ''}${x.code}<span class="hm"> · ${esc(x.ex || '')}</span></small></td>
      <td class="num">${price(x.price, 'KR')}<br><span class="small ${cls(x.chg1d)}">${pct(x.chg1d)}</span></td>
      <td class="num hm">${f2(x.per, 1)}<br><span class="small">${f2(x.pbr, 2)}</span></td>
      <td class="num"><b>${eokN(x.f20)}</b><br><span class="small">${eokN(x.f5)} · ${eokN(x.f1)}</span></td><td class="num"><b>${eokN(x.i20)}</b><br><span class="small">${eokN(x.i5)} · ${eokN(x.i1)}</span></td>
      <td class="num" style="min-width:84px"><b>${eokN(t)}</b><br>${bar(Math.abs(t) / mx * 100, t >= 0 ? 'var(--up)' : 'var(--down)')}</td>
      <td class="num hm">${isNum(x.int20) ? (x.int20 * 100).toFixed(1) + '%' : '-'}</td></tr>`; }).join('')}</tbody></table></div>
    <div class="small dim">강도 = 외+기 20일 순매수금액 ÷ 20일 거래대금 · 동반 = 외국인·기관이 함께 순매수한 연속일 · 종목을 누르면 개요·차트·매출 추이·일별 수급.</div>`);
}
const krStock = code => stockView('KR', code);
/* 종목 상세 (국내·미국 공용): 시세·밸류·추이(5/10/20/60/120)·차트·DART 개요(국내)·매출 추이·동종업종 비교·일별 수급(국내) */
async function stockView(mk, code) {
  await ensureSect();
  const KM = D.sum?.kr_market || {}, fb = mk === 'KR' ? ((KM.secs || []).find(x => x.sector === KS.sec && x.stocks.some(s => s.code === code)) || (KM.secs || []).find(x => x.stocks.some(s => s.code === code))) : null;
  const fx = (fb?.stocks || []).find(s => s.code === code) || {}, st = (D.sect?.stocks || {})[mk + ':' + code] || {};
  const x = {...st, ...fx, price: fx.price ?? st.price, chg1d: fx.chg1d ?? st.chg1d, mcap: fx.mcap ?? st.mcap, per: fx.per ?? st.per, pbr: fx.pbr ?? st.pbr, name: fx.name || st.name};
  let co = {};
  if (mk === 'KR') { if (!D.krco) D.krco = await fetch('data/kr_company.json').then(r => r.ok ? r.json() : {}).catch(() => ({})); co = D.krco[code] || {}; }
  const back = SV.flow ? `<button class="icon-btn" style="font-size:12px" onclick="FV.pop=true;flowDraw()">‹ 수급 상위</button> ` : SV.from ? `<button class="icon-btn" style="font-size:12px" onclick="secGroup('${SV.from.mk}','${SV.from.lv}',${esc(JSON.stringify(SV.from.g))})">‹ ${esc(SV.from.g)}</button> ` : fb ? `<button class="icon-btn" style="font-size:12px" onclick="krSector(${esc(JSON.stringify(fb.sector))})">‹ ${esc(fb.sector)}</button> ` : '';
  SV.from = null; SV.flow = false;
  const cap = v => v ? capTxt({mcap: v, market: mk}) : '-', P = v => price(v, mk);
  const ov = mk === 'US' ? `<div class="kv small">${[['섹터', esc(st.big)], ['업종', esc(st.ind) + (st.ind_en ? ` <span class="dim small">${esc(st.ind_en)}</span>` : '')], ['시장', esc(st.ex)], ['매출(최근 연간·TTM)', st.rev ? '$' + (st.rev / 1e9).toFixed(1) + 'B' : '']].filter(([, v]) => v).map(([k, v]) => `<div style="display:grid;grid-template-columns:120px 1fr;gap:6px;padding:3px 0;border-top:1px solid var(--line)"><span class="muted">${k}</span><span>${v}</span></div>`).join('')}</div>`
    : co.ceo || co.est ? `<div class="kv small">${[['대표', esc(co.ceo)], ['설립일', esc(co.est)], ['결산월', co.acc_mt ? esc(co.acc_mt) + '월' : ''], ['시장', esc(co.cls || x.ex || '')],
      ['업종', esc([st.big, st.ind].filter(Boolean).join(' › ') || co.ksic || '')], ['KSIC', esc((co.ksic || '') + (co.induty ? ' · ' + co.induty : ''))], ['영문명', esc(co.eng)], ['주소', esc(co.adres)],
      ['홈페이지', co.hm ? `<a href="${esc(co.hm)}" target="_blank" rel="noopener">${esc(co.hm.replace(/^https?:\/\//, ''))}</a>` : ''],
      ['공시', co.corp ? `<a href="https://dart.fss.or.kr/dsab007/main.do?autoSearch=Y&textCrpCik=${esc(co.corp)}" target="_blank" rel="noopener">DART 공시 목록</a>` : '']]
      .filter(([, v]) => v).map(([k, v]) => `<div style="display:grid;grid-template-columns:84px 1fr;gap:6px;padding:3px 0;border-top:1px solid var(--line)"><span class="muted">${k}</span><span>${v}</span></div>`).join('')}</div>`
    : '<div class="small dim">DART 기업개황 수집 전 (다음 실행부터 표시)</div>';
  const flowPlan = mk === 'KR' && (isNum(x.f20) || isNum(x.f5)) ? `<div class="plan"><div><small>외국인 순매수 5일</small><b>${eokN(x.f5)}억</b><small>20일 ${eokN(x.f20)}억 · 당일 ${eokN(x.f1)}억</small></div>
      <div><small>기관 순매수 5일</small><b>${eokN(x.i5)}억</b><small>20일 ${eokN(x.i20)}억 · 당일 ${eokN(x.i1)}억</small></div>
      <div><small>외+기 20일 · 강도</small><b>${eokN((x.f20 || 0) + (x.i20 || 0))}억</b><small>거래대금 대비 ${isNum(x.int20) ? (x.int20 * 100).toFixed(1) + '%' : '-'}${x.both ? ' · 동반 ' + x.both + '일' : ''}</small></div>
      ${[x.pen20, x.tru20, x.pe20].some(isNum) ? `<div><small>기관 세부 20일</small><b class="small" style="font-size:13px">연기금 ${eokN(x.pen20)} · 투신 ${eokN(x.tru20)} · 사모 ${eokN(x.pe20)}</b></div>` : ''}</div>` : '';
  openModal(`<h3 style="font-size:18px">${back}${esc(x.name || code)} <span class="muted small">${st.name_en ? esc(st.name_en) + ' · ' : ''}${code} · ${esc(x.ex || mk)}${st.ind || st.big ? ' · ' + esc(st.ind || st.big) : ''}</span> <button class="icon-btn" style="font-size:12px" onclick="printReport('${mk}','${code}')">🖨 PDF 리포트</button></h3>
    <div class="plan"><div><small>현재가</small><b>${P(x.price)}</b><small class="${cls(x.chg1d)}">${pct(x.chg1d)}</small></div>
      <div><small>시가총액</small><b>${cap(x.mcap)}</b></div><div><small>PER · PBR</small><b>${f2(x.per, 1)} · ${f2(x.pbr, 2)}</b></div>
      <div><small>영업이익률 · ROE</small><b>${isNum(st.opm) ? (st.opm * 100).toFixed(1) + '%' : '-'} · ${isNum(st.roe) ? (st.roe * 100).toFixed(1) + '%' : '-'}</b><small>매출성장 <span class="${cls(st.revg)}">${pct(st.revg)}</span></small></div>
      ${mk === 'KR' ? `<div><small>외인 보유율</small><b>${isNum(x.fr) ? x.fr.toFixed(2) + '%' : '-'}</b><small>20일 <span class="${cls(x.fr_chg20)}">${isNum(x.fr_chg20) ? sgn(x.fr_chg20, 2) + '%p' : '-'}</span></small></div>` : ''}</div>
    ${retStrip(st)}
    ${flowPlan}
    <div class="legend"><span><i style="background:#f5b021"></i>MA5</span><span><i style="background:#ff7ab6"></i>MA10</span><span><i style="background:#20d3c2"></i>MA20</span><span><i style="background:#7c9cff"></i>MA60</span><span><i style="background:#a78bfa"></i>MA120</span><span><i style="background:#8b94a7"></i>매물대(POC)</span></div>
    <div id="kc" class="chart"></div>
    <div class="grid g2" style="margin-top:12px;align-items:start">
      <div class="card"><h3>종목 개요 <span class="small muted">${mk === 'KR' ? 'DART 기업개황' : '야후 파이낸스'}</span></h3>${ov}</div>
      <div class="card"><h3>매출액 추이 <span class="small muted">${mk === 'KR' ? 'DART · 억원' : '야후 · 백만 달러'}</span></h3><div id="krev"><div class="small dim">불러오는 중…</div></div></div></div>
    ${peerTable(mk, code)}
    ${mk === 'KR' ? `<div class="card" style="margin-top:12px"><h3>일별 순매수 금액 <span class="small muted">최근 20거래일 · 억원</span></h3><div id="kflow"><div class="small dim">불러오는 중…</div></div></div>` : ''}
    <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">${st.extra ? '' : `<button class="icon-btn" onclick="closeModal();detail('${mk === 'KR' ? 'flow' : 'trend'}','${mk}','${code}')">${mk === 'KR' ? '수급·' : ''}매매계획 상세 →</button><button class="icon-btn" onclick="closeModal();comDetail('${mk}','${code}')">AI 위원회·재무 스냅샷 →</button>`}</div>`, async () => {
    const [j, cm] = await Promise.all([fetch(`data/charts/${mk}_${code}.json`).then(r => r.ok ? r.json() : null).catch(() => null),
      fetch(`data/committee/${mk}_${code}.json`).then(r => r.ok ? r.json() : null).catch(() => null)]);
    if (j) stockChart($('#kc'), j, mk, {}); else $('#kc').innerHTML = '<div class="empty">차트 데이터 없음</div>';
    const q = (cm?.quarters || []).filter(r => isNum(r.revenue)).slice().reverse(), yr = (cm?.periods || []).filter(p => isNum(p.revenue));
    const ok = v => v == null ? '-' : mk === 'KR' ? Math.round(v / 1e8).toLocaleString('ko-KR') : Math.round(v / 1e6).toLocaleString();
    const qmx = Math.max(1, ...q.map(r => Math.abs(r.revenue)));
    $('#krev').innerHTML = (q.length ? `<div class="small muted" style="margin-bottom:4px">분기 매출 · 오른쪽 % = 전년 동기 대비</div>${q.map(r => `<div class="comp" style="grid-template-columns:62px 1fr 74px 60px"><span class="small">${esc(r.q)}</span><span>${bar(r.revenue / qmx * 100, 'var(--accent)')}</span><b class="num small">${ok(r.revenue)}</b><span class="num small ${cls(r.revenue_yoy)}">${isNum(r.revenue_yoy) ? pct(r.revenue_yoy, 0) : ''}</span></div>`).join('')}
        <div class="small dim">최근 분기 영업이익률 ${q.slice(-1).map(r => isNum(r.op_margin) ? (r.op_margin * 100).toFixed(1) + '%' : '-')[0]}</div>` : '')
      + (yr.length ? `<div class="tablewrap" style="margin-top:8px"><table><thead><tr><th class="l">기간</th><th>매출</th><th>성장</th><th>영업이익률</th><th>ROE</th></tr></thead><tbody>${yr.map(p => `<tr><td class="l">${esc(p.period)}</td><td class="num">${ok(p.revenue)}</td><td class="num ${cls(p.rev_growth)}">${pct(p.rev_growth)}</td><td class="num">${isNum(p.op_margin) ? (p.op_margin * 100).toFixed(1) + '%' : '-'}</td><td class="num">${isNum(p.roe) ? (p.roe * 100).toFixed(1) + '%' : '-'}</td></tr>`).join('')}</tbody></table></div>` : '')
      || `<div class="small dim">${mk === 'KR' ? 'DART 재무 수집 전 (매 실행마다 일부 종목씩 채워집니다)' : '분기 재무 수집 전'}</div>`;
    if (mk !== 'KR') return;
    const F = (j?.flows || []).slice(-20), cl = Object.fromEntries((j?.bars || []).map(b => [b[0], b[4]]));
    const am = (f, ia, iq) => isNum(f[ia]) ? f[ia] : isNum(f[iq]) && cl[f[0]] ? f[iq] * cl[f[0]] : null;
    $('#kflow').innerHTML = F.length ? `<div class="tablewrap" style="max-height:300px;overflow:auto"><table><thead><tr><th class="l">날짜</th><th>종가</th><th>외국인</th><th>기관</th><th class="hm">연기금</th><th class="hm">투신</th><th class="hm">사모</th><th>외인보유율</th></tr></thead><tbody>
      ${F.slice().reverse().map(f => `<tr><td class="l">${f[0]}</td><td class="num">${price(cl[f[0]], 'KR')}</td><td class="num">${eokN(am(f, 4, 1))}</td><td class="num">${eokN(am(f, 5, 2))}</td><td class="num hm">${eokN(f[6])}</td><td class="num hm">${eokN(f[7])}</td><td class="num hm">${eokN(f[8])}</td><td class="num">${isNum(f[3]) ? f[3].toFixed(2) + '%' : '-'}</td></tr>`).join('')}</tbody></table></div>
      ${F.some(f => !isNum(f[4])) ? '<div class="small dim">금액 칸이 비는 날은 순매수량 × 종가로 근사</div>' : ''}` : '<div class="small dim">수급 자료 없음</div>';
  });
}
const SV = {from: null};
const subTxt = x => [[2, '연기금'], [3, '투신'], [4, '사모']].filter(([j]) => isNum(x[j])).map(([j, n]) => ` · ${n} ${Math.round(x[j] / 1e8).toLocaleString()}억`).join('');
const pc1 = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%</span>` : '<span class="dim">-</span>';
const gcTxt = s => [isNum(s.gc520) ? `GC 5·20 ${s.gc520 ? s.gc520 + '일 전' : '오늘'}` : '', isNum(s.gc2060) ? `GC 20·60 ${s.gc2060 ? s.gc2060 + '일 전' : '오늘'}` : ''].filter(Boolean).join(' · ');
const maTag = s => !s.ma ? '<span class="dim">-</span>' : s.pre ? `<span class="tag" style="color:var(--warn);border-color:var(--warn)" title="${gcTxt(s)}">전환 직전 ${s.ma_n}/5</span><br><span class="dim" style="font-size:10px">${gcTxt(s)}</span>` : `<span class="tag" style="${s.ma === '정배열' ? 'color:var(--up);border-color:var(--up)' : s.ma === '역배열' ? 'color:var(--down);border-color:var(--down)' : ''}">${s.ma} ${s.ma_n}/5</span>`;
function retStrip(s) {
  if (!s || !isNum(s.r20)) return '';
  return `<div class="plan">${[['5일', s.r5], ['10일', s.r10], ['20일', s.r20], ['60일', s.r60], ['120일', s.r120], ['연초 이후', s.ytd]].map(([n, v]) => `<div><small>${n}</small><b>${pc1(v)}</b></div>`).join('')}
    <div><small>이평 배열 (5·10·20·60·120)</small><b style="font-size:14px">${maTag(s)}</b><small>20일선 ${pct(s.gap20)} · 52주 고점 ${pct(s.off_hi)}</small></div></div>`;
}
function peerTable(mk, code) {
  const all = D.sect?.stocks || {}, me = all[mk + ':' + code]; if (!me) return '';
  const key = me.ind ? 'ind' : 'big', g = me[key]; if (!g) return '';
  const ps = Object.values(all).filter(s => s.mk === mk && s[key] === g).sort((a, b) => (b.mcap || 0) - (a.mcap || 0));
  if (ps.length < 2) return '';
  const md = k => { const v = ps.map(s => s[k]).filter(v => isNum(v) && (k !== 'per' || (v > 0 && v < 200))).sort((a, b) => a - b); return v.length ? v[Math.floor(v.length / 2)] : null; };
  const pp = v => isNum(v) ? (v * 100).toFixed(1) + '%' : '-';
  const row = s => `<tr ${s.code === code ? 'style="background:var(--panel2)"' : `onclick="stockView('${mk}','${s.code}')"`}><td class="l name"><b>${esc(s.name)}</b>${s.code === code ? ' <span class="tag">이 종목</span>' : ''}<small>${s.mcap ? capTxt({mcap: s.mcap, market: mk}) : '-'}</small></td>
    <td class="num">${f2(s.per, 1)}</td><td class="num">${f2(s.pbr, 2)}</td><td class="num">${pp(s.roe)}</td><td class="num">${pp(s.opm)}</td><td class="num ${cls(s.revg)}">${pct(s.revg)}</td><td class="num">${pc1(s.r20)}</td><td class="num hm">${pc1(s.r60)}</td><td class="num hm">${pc1(s.ytd)}</td></tr>`;
  const top = ps.slice(0, 12); if (!top.some(s => s.code === code)) top.push(me);
  return `<div class="card" style="margin-top:12px"><h3>동종 업종 비교 <span class="small muted">${esc(g)} · ${ps.length}종목 · 시총순 (상위 12 + 이 종목)</span></h3>
    <div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>PER</th><th>PBR</th><th>ROE</th><th>영업이익률</th><th>매출성장</th><th>20일</th><th class="hm">60일</th><th class="hm">연초 이후</th></tr></thead><tbody>
    ${top.map(row).join('')}<tr style="border-top:2px solid var(--line)"><td class="l"><b>업종 중앙값</b></td><td class="num">${f2(md('per'), 1)}</td><td class="num">${f2(md('pbr'), 2)}</td><td class="num">${pp(md('roe'))}</td><td class="num">${pp(md('opm'))}</td><td class="num">${pct(md('revg'))}</td><td class="num">${pc1(md('r20'))}</td><td class="num hm">${pc1(md('r60'))}</td><td class="num hm">${pc1(md('ytd'))}</td></tr></tbody></table></div>
    <div class="small dim">PER 중앙값은 0~200배만 · 행을 누르면 그 종목으로 이동</div></div>`;
}

/* ---------------- 섹터 탭: 종목 기준 업종 트래커 + 월별 업종 수익률 ---------------- */
async function ensureSect() { if (D.sect === undefined) D.sect = await fetch(`data/sectors.json?t=${Date.now()}`).then(r => r.ok ? r.json() : null).catch(() => null); return D.sect; }
const SC = {mk: 'KR', tab: 'cand', kw: null, lv: 'ind', sort: 'r20', yr: null, mode: 'board', hl: null, all: false, q: '', gs: 'r20'};
const LBL = {'주도 지속': 'var(--up)', '신규 부상': 'var(--warn)', '반짝 후 이탈': 'var(--down)', '꾸준한 강세': 'var(--accent)'};
const lblTag = l => l ? `<span class="tag" style="color:${LBL[l]};border-color:${LBL[l]};white-space:nowrap">${l}</span>` : '';
const heat = (v, mx = 0.15) => isNum(v) ? heatBg(v * 100, mx * 100) : '';
async function viewSector() {
  $('#app').innerHTML = '<div class="empty">섹터 자료 불러오는 중…</div>';
  await ensureSect(); renderSector();
}
const monFit = () => innerWidth < 700 ? 3 : innerWidth < 1100 ? 6 : 12;
let MON_N = monFit(); addEventListener('resize', () => { const n = monFit(); if (n !== MON_N) { MON_N = n; SC.mp = 0; if (document.body.dataset.v === 'sector' && SC.tab === 'mon' && D.sect) renderSector(); } });
function renderSector() {
  const S = D.sect;
  if (SC.mk !== 'KR' && SC.mode === 'flow') SC.mode = 'ret';
  if (!S?.markets) { $('#app').innerHTML = '<div class="empty">섹터 자료는 다음 정기 실행부터 생성됩니다.</div>'; return; }
  const M = S.markets[SC.mk] || Object.values(S.markets)[0], L = M.levels.find(l => l.key === SC.lv) || M.levels[0];
  const btn = (k, v, t, on) => `<button class="${on ? 'on' : ''}" onclick="SC.${k}=${typeof v === 'string' ? `'${v}'` : v};renderSector()">${t}</button>`;
  const q = SC.q.trim().toLowerCase();
  let gs = L.groups.filter(g => !q || g.name.toLowerCase().includes(q) || g.codes.some(c => (S.stocks[SC.mk + ':' + c]?.name || '').toLowerCase().includes(q)));
  const sk = SC.sort, sv = g => sk === 'label' ? ({'주도 지속': 4, '신규 부상': 3, '꾸준한 강세': 2, '반짝 후 이탈': 0}[g.label] ?? 1) : sk === 'mcap' ? g.mcap || 0 : g[sk] ?? -9;
  gs = [...gs].sort((a, b) => sv(b) - sv(a));
  const B = M.bench || {}, mx = 0.12;
  const nShow = SC.all || q ? 999 : 15;
  const moreB = n => n > 15 && !q ? `<button class="more" onclick="SC.all=!SC.all;renderSector()">${SC.all ? '상위 15개만 보기' : `전체 ${n}개 보기`}</button>` : '';
  const cols = [['r1', '1일'], ['r5', '5일'], ['r10', '10일'], ['r20', '20일'], ['r60', '60일'], ['r120', '120일'], ['ytd', '연초']];
  const tbl = gs.length ? `<div class="tablewrap"><table><thead><tr><th class="l">${esc(L.name)}</th>${cols.map(([k, n]) => `<th class="${['r1', 'r10', 'r120'].includes(k) ? 'hm' : ''}" style="cursor:pointer;${SC.sort === k ? 'color:var(--accent)' : ''}" onclick="SC.sort='${k}';renderSector()">${n}${SC.sort === k ? ' ▼' : ''}</th>`).join('')}
      <th class="hm">20일 상승<br><span class="dim small">종목 비율</span></th><th class="hm" style="cursor:pointer" onclick="SC.sort='near_hi';renderSector()">고점 근접<br><span class="dim small">52주 −5% 내</span></th><th class="hm" style="cursor:pointer" onclick="SC.sort='tv_chg';renderSector()">거래대금<br><span class="dim small">5일/20일</span></th><th class="hm">영업이익률<br><span class="dim small">중앙값</span></th><th class="hm">PER</th>${SC.mk === 'KR' ? '<th class="hm">외+기 20일<br><span class="dim small">억원</span></th>' : ''}</tr></thead><tbody>
      <tr style="background:var(--panel2)"><td class="l"><b>시장 전체</b> <span class="dim small">${M.n.toLocaleString()}종목 시총가중</span></td>${cols.map(([k]) => `<td class="num ${['r1', 'r10', 'r120'].includes(k) ? 'hm' : ''}">${pc1(B[k])}</td>`).join('')}<td class="hm"></td><td class="hm"></td><td class="hm"></td><td class="hm"></td><td class="hm"></td>${SC.mk === 'KR' ? '<td class="hm"></td>' : ''}</tr>
      ${gs.slice(0, nShow).map(g => `<tr onclick="secGroup('${SC.mk}','${L.key}',${esc(JSON.stringify(g.name))})"><td class="l name"><b>${esc(g.name)}</b> ${lblTag(g.label)}<small>${g.n}종목${g.mcap ? ' · ' + capTxt({mcap: g.mcap, market: SC.mk}) : ''}${g.streak >= 2 ? ` · 상위권 ${g.streak}개월 연속` : ''}${g.top5 >= 3 ? ` · <b style="color:var(--warn)">5위 안 ${g.top5}개월 연속</b>` : ''}</small></td>
        ${cols.map(([k]) => `<td class="num ${['r1', 'r10', 'r120'].includes(k) ? 'hm' : ''}" style="${heat(g[k], k === 'r1' ? 0.04 : k === 'r5' ? 0.08 : k === 'r120' || k === 'ytd' ? 0.4 : k === 'r60' ? 0.25 : mx)}">${pc1(g[k])}</td>`).join('')}
        <td class="num hm">${isNum(g.up20) ? Math.round(g.up20 * 100) + '%' : '-'}</td><td class="num hm">${isNum(g.near_hi) ? Math.round(g.near_hi * 100) + '%' : '-'}</td><td class="num hm" style="${isNum(g.tv_chg) && g.tv_chg >= 0.3 ? 'color:var(--warn);font-weight:800' : ''}">${pct(g.tv_chg, 0)}</td><td class="num hm">${isNum(g.opm) ? (g.opm * 100).toFixed(1) + '%' : '-'}</td><td class="num hm">${f2(g.per, 1)}</td>${SC.mk === 'KR' ? `<td class="num hm">${eokN((g.f20 || 0) + (g.i20 || 0))}</td>` : ''}</tr>`).join('')}</tbody></table></div>${moreB(gs.length)}`
    : `<div class="empty">${L.key === 'theme' ? 'config/themes.txt 에 이 시장 테마가 없습니다.' : '분류 자료 없음'} <span class="small">(${esc(L.src || '')})</span></div>`;
  // 월별 히트맵
  // 화면 폭에 들어가는 달 수만 표시 → 가로 스크롤 없음, 나머지는 ◀ ▶
  const allM = [...new Set(L.groups.flatMap(g => Object.keys(g.monthly || {})))].sort(), years = [...new Set(allM.map(m => m.slice(0, 4)))];
  const yr = SC.yr && years.includes(SC.yr) ? SC.yr : years[years.length - 1], msY = allM.filter(m => m.slice(0, 4) === yr), nM = monFit(), mpMax = Math.max(0, Math.ceil(msY.length / nM) - 1);
  SC.mp = Math.min(SC.mp || 0, mpMax);
  const mEnd = msY.length - SC.mp * nM, ms = msY.slice(Math.max(0, mEnd - nM), mEnd);
  const pager = mpMax ? `<div class="monpg"><button class="icon-btn" ${SC.mp >= mpMax ? 'disabled' : ''} onclick="SC.mp++;renderSector()">◀ 이전 달</button><b>${+ms[0].slice(5)}~${+ms[ms.length - 1].slice(5)}월</b><button class="icon-btn" ${SC.mp ? '' : 'disabled'} onclick="SC.mp--;renderSector()">다음 달 ▶</button></div>` : '';
  const fsum = (g, m) => { const x = g.mflow?.[m]; return x ? x[0] + x[1] : null; };
  const fmx = Math.max(1, ...L.groups.flatMap(g => Object.values(g.mflow || {}).map(x => Math.abs(x[0] + x[1]))));
  const rc = x => !isNum(x) ? '' : x > 0 ? 'r-up' : x < 0 ? 'r-dn' : '';   // 숫자 색만: + 빨강, - 파랑
  const cell = (g, m) => { const v = g.monthly?.[m], b = B.monthly?.[m], r = g.rank?.[m];
    if (SC.mode === 'flow') { const f = fsum(g, m); return isNum(f) ? `<td class="num" title="${esc(g.name)} ${m}: 외국인 ${Math.round(g.mflow[m][0] / 1e8).toLocaleString()}억 · 기관 ${Math.round(g.mflow[m][1] / 1e8).toLocaleString()}억${subTxt(g.mflow[m])} · 수익률 ${pct(v)}">${f > 0 ? '+' : ''}${Math.round(f / 1e8).toLocaleString('ko-KR')}</td>` : '<td class="num">-</td>'; }
    if (!isNum(v)) return '<td class="num">-</td>';
    const x = SC.mode === 'ex' && isNum(b) ? v - b : v;
    const txt = SC.mode === 'rank' ? (isNum(r) ? Math.round((1 - r) * (L.groups.length - 1)) + 1 + '위' : '-') : `${x > 0 ? '+' : ''}${(x * 100).toFixed(1)}`;
    return `<td class="num ${SC.mode === 'rank' ? '' : rc(x)}" title="${esc(g.name)} ${m}: ${pct(v)} (시장 ${pct(b)})">${txt}</td>`; };
  const mgs = [...gs].sort((a, b) => SC.gs === 'label' ? sv(b) - sv(a) : (b.monthly?.[SC.gs] ?? b.topq12 * -1 - 99) - (a.monthly?.[SC.gs] ?? a.topq12 * -1 - 99) || (b.topq12 - a.topq12));
  const heatT = ms.length ? `${pager}<div class="monw"><table class="mont"><colgroup><col class="c0">${ms.map(() => '<col>').join('')}<col class="cx"><col class="cx"><col class="cs"></colgroup><thead><tr><th class="l">${esc(L.name)}</th>${ms.map(m => `<th class="${SC.gs === m ? 'srt' : ''}" style="cursor:pointer" onclick="SC.gs='${m}';renderSector()">${+m.slice(5)}월${m === S.cur ? '*' : ''}</th>`).join('')}<th class="mx" title="최근 12개 확정 월 중 상위 25% 안에 든 달 수" style="cursor:pointer" onclick="SC.gs='topq';renderSector()">상위권</th><th class="mx" title="최근 12개 확정 월 중 시장(시총가중)보다 오른 달 수">시장<br>이긴 달</th><th class="mx">상태</th></tr></thead><tbody>
      <tr class="mtot"><td class="l"><b>시장 전체</b></td>${ms.map(m => `<td class="num ${SC.mode === 'ret' ? rc(B.monthly?.[m]) : ''}">${SC.mode === 'flow' || SC.mode === 'rank' ? '' : isNum(B.monthly?.[m]) ? (SC.mode === 'ex' ? '0.0' : `${B.monthly[m] > 0 ? '+' : ''}${(B.monthly[m] * 100).toFixed(1)}`) : '-'}</td>`).join('')}<td class="mx"></td><td class="mx"></td><td class="mx"></td></tr>
      ${mgs.slice(0, nShow).map(g => `<tr onclick="secGroup('${SC.mk}','${L.key}',${esc(JSON.stringify(g.name))})"><td class="l"><b>${esc(g.name)}</b></td>${ms.map(m => cell(g, m)).join('')}
        <td class="num mx">${g.topq12}/${g.n12}</td><td class="num mx">${g.beat12}/${g.n12}</td><td class="mx">${g.label || ''}</td></tr>`).join('')}</tbody></table></div>${moreB(mgs.length)}`
    : '<div class="empty">월별 자료 없음</div>';
  const C = M.cands || [], cRow = c => { const s = S.stocks[SC.mk + ':' + c.code] || {}; const ck = (ok, t) => `<span class="tag" style="${ok ? 'color:var(--up);border-color:var(--up)' : 'opacity:.45'}">${ok ? '✓' : '✗'} ${t}</span>`;
      return `<tr onclick="stockView('${SC.mk}','${c.code}')"><td class="l name"><b>${esc(s.name || c.code)}</b> ${c.full ? '<span class="tag" style="color:var(--warn);border-color:var(--warn)">후보</span>' : '<span class="tag">근접</span>'}<small>${s.mcap ? capTxt({mcap: s.mcap, market: SC.mk}) + ' · ' : ''}${c.groups.map(esc).join(', ')}</small></td>
        <td>${lblTag(c.label)}</td><td class="num">${price(s.price, SC.mk)}<br><span class="small">${pc1(s.chg1d)}</span></td><td class="num">${pc1(s.r20)}</td>
        <td>${ck(c.hi, '고점 ' + (isNum(s.off_hi) ? (s.off_hi >= -0.0005 ? '신고가' : pct(s.off_hi)) : '-'))}${ck(c.tv, '거래대금 ' + pct(s.tv_chg, 0))}${ck(c.al, c.align === '정배열' ? '정배열' : '전환 직전 · ' + gcTxt(s))}${c.fl === null || c.fl === undefined ? '' : ck(c.fl, '외+기 5일 ' + (isNum(s.f5) ? eokN((s.f5 || 0) + (s.i5 || 0)) + '억' : '-'))}</td></tr>`; };
  const candH = C.length ? `<div class="card" style="margin-bottom:12px;border-color:var(--warn)"><h3>오늘의 주도주 후보 <span class="small muted">${SC.mk === 'KR' ? '국내' : '미국'} · 후보 ${C.filter(c => c.full).length} · 근접 ${C.filter(c => !c.full).length}</span></h3>
      <div class="tablewrap" style="overflow:auto"><table><thead><tr><th class="l">종목 · 속한 업종</th><th>업종 상태</th><th>현재가</th><th>20일</th><th class="l">조건</th></tr></thead><tbody>${C.map(cRow).join('')}</tbody></table></div>
      <div class="small dim">'주도 지속'·'신규 부상' 소분류·테마 안에서 ① 52주 고점 5% 이내 ② 거래대금 최근 5일 평균이 20일 평균보다 50% 이상 ③ 정배열(5>10>20>60>120) 또는 전환 직전(최근 10거래일 안에 5일선이 20일선, 또는 20일선이 60일선을 위로 돌파 + 현재가가 20일선 위)${SC.mk === 'KR' ? ' ④ 외국인+기관 5일 순매수 합계 플러스' : ''}. 전부 맞으면 후보, ③은 맞고 하나만 빠지면 근접. 매수 신호가 아니라 관찰 목록입니다.</div></div>`
    : `<div class="note small" style="margin-bottom:12px">오늘의 주도주 후보 없음 — '주도 지속'·'신규 부상' 업종 안에 52주 고점 근접·거래대금 증가·정배열(또는 전환 직전) 조건을 함께 맞춘 종목이 없습니다.</div>`;
  const NW = S.news, thL = M.levels.find(l => l.key === 'theme');
  const RT = SC.mk === 'KR' ? S.rising : null;
  const riseH = RT ? (() => {
    const eok = v => Math.round(v / 1e8).toLocaleString('ko-KR') + '억', chip = s => `<button class="kwchip" onclick="stockView('KR','${s.code}')">${esc(s.name)} ${pc1(s.chg)}</button>`;
    const RC = {'추세 상승 중': 'var(--up)', '전환 시도': 'var(--warn)', '하락 중 반등': 'var(--down)'}, rtTag = x => x ? `<span class="tag" style="color:${RC[x]};border-color:${RC[x]}">${x}</span>` : '';
    const regH = (RT.reg || []).length ? `<div class="card" style="margin-bottom:12px;border-color:var(--warn)"><h3>themes.txt 등록 후보 <span class="small muted">최근 10거래일 중 3일 이상 뜬 새 테마</span></h3>${RT.reg.map(a => `<div class="rise"><b>${esc(a.name)}</b> <span class="small">${a.n_days}일 · 마지막 ${esc(a.last)}</span><pre class="regpre">## ${esc(a.name)}\n${a.names.map(esc).join('\n')}</pre></div>`).join('')}<div class="small dim">종목을 확인한 뒤 위 내용을 config/themes.txt 에 붙여 넣으면 다음 실행부터 테마로 등록됩니다.</div></div>` : '';
    const T = RT.track, B1 = RT.base, w = v => isNum(v) ? Math.round(v * 100) + '%' : '-';
    const trkH = T || B1 ? `<details class="card subsec2" style="margin-bottom:12px" ${UI.trkOpen ? 'open' : ''} ontoggle="UI.trkOpen=this.open"><summary><b>뜬 뒤 성적</b> <span class="small muted">이어졌나, 하루 반짝이었나</span></summary>
      ${B1?.rows ? `<div style="margin-top:8px"><b class="small">비교 기준: 최근 약 1년 급등 종목 전체</b> <span class="small dim">${esc(B1.from || '')} ~ ${esc(B1.to)}</span></div>
        <div class="tablewrap"><table><thead><tr><th class="l">뜨기 전 추세</th><th>5일</th><th>20일</th><th>20일<br>시장 대비</th><th>20일 뒤<br>오른 비율</th><th>건수</th></tr></thead><tbody>${B1.rows.map(x => `<tr><td class="l">${rtTag(x.type)}</td><td class="num">${pc1(x.r5)}</td><td class="num">${pc1(x.r20)}</td><td class="num">${pc1(x.x20)}</td><td class="num">${w(x.win20)}</td><td class="num">${x.n.toLocaleString()}</td></tr>`).join('')}</tbody></table></div>` : ''}
      ${T ? `<div style="margin-top:12px"><b class="small">테마 기록</b> <span class="small dim">${T.days}거래일째 쌓는 중</span></div>
        ${T.stats.some(x => x.n5) ? `<div class="small">${T.stats.filter(x => x.n5).map(x => `${rtTag(x.type)} 5일 ${pc1(x.r5)} · 이어짐 ${w(x.cont)} (${x.n5}건)`).join('<br>')}</div>` : '<div class="small muted">5거래일이 지나면 유형별 결과가 나옵니다.</div>'}
        <div class="tablewrap"><table><thead><tr><th class="l">테마 · 뜬 날</th><th>1일</th><th>5일</th><th>20일</th><th>결과</th></tr></thead><tbody>${T.recent.map(x => `<tr><td class="l name"><b>${esc(x.name)}</b><small>${esc(x.day.slice(5))} · ${x.n}종목 · ${esc(x.type || '-')}</small></td><td class="num">${pc1(x.r1)}</td><td class="num">${pc1(x.r5)}</td><td class="num">${pc1(x.r20)}</td><td>${x.res ? `<b style="color:${x.res === '이어짐' ? 'var(--up)' : 'var(--down)'}">${x.res}</b>` : '<span class="dim">대기</span>'}</td></tr>`).join('')}</tbody></table></div>` : ''}
      <div class="small dim" style="margin-top:6px">수익률은 뜬 다음 거래일 시가에서 잰 값(아침 알림을 본 뒤 기준, 비용 제외). 추세 상승 중 = 급등 전날 20일선이 60일선 위이고 주가도 60일선 위 · 하락 중 반등 = 20일선이 60일선 아래이고 급등한 뒤에도 60일선 아래 · 전환 시도 = 그 사이. 이어짐 = 5거래일째 수익률이 플러스이고 전 종목 평균보다도 높음. 비교 기준은 현재 상장 종목만이라 실제보다 좋게 나올 수 있습니다.</div></details>` : '';
    const lk = h => h ? `<a class="kwnews" href="${esc(h.link || '#')}" target="_blank" rel="noopener">${esc(h.title)}</a>` : '';
    return `<div class="card" style="margin-bottom:12px;border-color:var(--accent)"><h3>새로 뜬 테마 <span class="small muted">${esc(RT.day)} 거래일 · 급등 ${RT.n}종목에서 찾음</span></h3>
      ${RT.themes.length ? RT.themes.map(t => `<div class="rise"><div class="riseh"><b>${esc(t.name)}</b>${t.new ? '<span class="tag" style="color:var(--warn);border-color:var(--warn)">신규</span>' : ''}${t.days > 1 ? `<span class="tag">최근 30일 중 ${t.days}일째</span>` : ''}${t.known ? `<span class="tag">등록 테마: ${esc(t.known)}</span>` : ''}${rtTag(t.type)}
          <span class="small">${t.n}종목 · 평균 ${pc1(t.avg)} · 거래대금 ${eok(t.tv)}</span></div>
          <div>${esc(t.reason)}</div><div class="kwrow">${t.stocks.map(chip).join('')}</div>
          ${t.heads.length ? `<details class="small"><summary>근거 기사 ${t.heads.length}건</summary>${t.heads.map(lk).join('')}</details>` : ''}</div>`).join('') : '<div class="empty">같은 이유로 함께 오른 종목 묶음이 없습니다.</div>'}
      ${RT.inds.length ? `<div class="small" style="margin-top:10px"><b>급등이 몰린 업종</b> ${RT.inds.map(x => `${esc(x.name)} ${x.n}/${x.of}`).join(' · ')}</div>` : ''}
      ${RT.singles.length ? `<details class="rise"><summary>종목 고유 이유로 오른 ${RT.singles.length}종목</summary>${RT.singles.map(s => `<div style="padding:6px 0"><b style="cursor:pointer" onclick="stockView('KR','${s.code}')">${esc(s.name)}</b> ${pc1(s.chg)} <span>${esc(s.why)}</span></div>`).join('')}</details>` : ''}
      ${RT.unk.length ? `<details class="rise"><summary>이유 미확인 ${RT.unk.length}종목</summary><div class="kwrow">${RT.unk.map(chip).join('')}</div></details>` : ''}
      <div class="small dim" style="margin-top:8px">하루 +${Math.round(RT.min_chg * 100)}% 이상·거래대금 ${eok(RT.min_tv)} 이상(상한가권 +25%부터는 ${eok(RT.min_tv_limit || RT.min_tv)}), 시총 상위 ${RT.top_excl}위 제외 → 그날 기사로 이유 확인 → ${RT.ai ? 'Claude가 제목만 보고 같은 이유끼리 묶음(참고용)' : '이번에는 AI 분류가 안 돼 같은 업종끼리 묶음'}. '신규' = 최근 30일 기록과 themes.txt 에 없던 것${RT.hist < 20 ? ` (기록이 아직 ${RT.hist}거래일치라 초반엔 신규가 많이 나옵니다)` : ''}. 이미 오른 뒤의 관찰 목록입니다.</div></div>${regH}${trkH}`; })() : '';
  const newsB = SC.mk === 'KR' && NW?.themes?.length ? (() => {
    const top = NW.themes.slice(0, UI.newsAll ? 40 : 8);
    const row = x => { const g = thL?.groups.find(gg => gg.name === x.name), mx = Math.max(1, ...(x.trend || [1]));
      return `<div style="border-top:1px solid var(--line);padding:8px 0">
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b style="cursor:pointer" onclick="${g ? `secGroup('KR','theme',${esc(JSON.stringify(x.name))})` : ''}">${esc(x.name)}</b>
          ${x.spike ? '<span class="tag" style="color:var(--warn);border-color:var(--warn)">기사 급증</span>' : ''}${g ? lblTag(g.label) : ''}
          <span class="small">오늘 기사 <b>${x.n}</b>건${isNum(x.avg7) ? ` <span class="dim">(7일 평균 ${x.avg7})</span>` : ''}</span>
          <span style="display:inline-flex;gap:1px;align-items:end;height:16px" title="최근 14일 기사 수">${(x.trend || []).map(v => `<i style="display:inline-block;width:4px;height:${Math.max(2, v / mx * 16)}px;background:var(--accent);opacity:.7"></i>`).join('')}</span>
          ${x.tone ? `<span class="small">AI 판단 <b style="color:var(--up)">호재 ${x.tone.pos}</b> · <b style="color:var(--down)">악재 ${x.tone.neg}</b></span>` : ''}
          ${g ? `<span class="small">테마 1일 ${pc1(g.r1)} · 5일 ${pc1(g.r5)} · 20일 ${pc1(g.r20)}</span>` : ''}</div>
        ${x.stocks.length ? `<div style="margin:4px 0">${x.stocks.map(st => `<span class="tag" style="cursor:pointer" onclick="stockView('KR','${st.code}')">${esc(st.name)} ${st.n}</span>`).join('')}</div>` : ''}
        <div class="small">${x.heads.slice(0, 3).map(h => `<div>${h.tone ? `<span class="tag" style="${h.tone === '+' ? 'color:var(--up);border-color:var(--up)' : h.tone === '-' ? 'color:var(--down);border-color:var(--down)' : ''}" title="${esc(h.why || '')}">${h.tone === '+' ? '호재' : h.tone === '-' ? '악재' : '중립'}</span> ` : '· '}<a href="${esc(h.link || '#')}" target="_blank" rel="noopener">${esc(h.title)}</a> <span class="dim">${esc(h.source || '')} ${esc(h.time || '')}</span></div>`).join('')}</div></div>`; };
    const nk = (NW.newkw || []).slice(0, 12);
    const ko = nk.find(k => k.kw === SC.kw);
    const nkH = nk.length ? `<div class="card" style="margin-bottom:12px"><h3>새 테마 키워드</h3>
      <div class="kwrow">${nk.map(k => `<button class="kwchip ${ko === k ? 'on' : ''}" aria-expanded="${ko === k}" onclick="SC.kw=${ko === k ? 'null' : esc(JSON.stringify(k.kw))};renderSector()">${esc(k.kw)} <b>${k.n}건</b>${k.days > 1 ? ` · ${k.days}일째` : ''}</button>`).join('')}</div>
      ${ko ? `<div class="kwbox"><b>${esc(ko.kw)}</b>
        ${(ko.cands || []).length ? `<div class="small muted">후보 종목 (관련 기사에 함께 나온 상장사)</div><div class="kwrow">${ko.cands.map(c => `<button class="kwchip" onclick="stockView('KR','${c.code}')">${esc(c.name)} ${c.n}</button>`).join('')}</div>` : ''}
        ${ko.heads.map(h => `<a class="kwnews" href="${esc(h.link || '#')}" target="_blank" rel="noopener">${esc(h.title)}</a>`).join('')}</div>` : '<div class="small muted">키워드를 누르면 바로 아래에 후보 종목과 기사가 나옵니다.</div>'}
      <div class="small dim" style="margin-top:6px">기사 제목의 '○○ 관련주·수혜주·테마주' 중 기존 테마에 없는 것 — 반복되면 themes.txt 에 테마로 추가해 보세요</div></div>` : '';
    return `${nkH}<div class="card" style="margin-bottom:12px"><h3>뉴스로 본 관심 섹터 <span class="small muted">구글 뉴스 최근 1일 ${NW.n_articles}건 · ${esc(NW.asof)} · 기사 수 많은·급증한 테마 순</span></h3>
      ${top.map(row).join('')}
      ${NW.themes.length > 8 ? `<button class="icon-btn" style="font-size:12px;margin-top:6px" onclick="UI.newsAll=!UI.newsAll;renderSector()">${UI.newsAll ? '접기' : `전체 ${NW.themes.length}개 테마 보기`}</button>` : ''}
      <div class="small dim" style="margin-top:6px">출처: Macro Insight 상위 뉴스 + 구글 뉴스 검색(특징주·관련주·테마별 키워드). 제목에 테마 키워드(config/news_keywords.txt)나 종목명이 들어간 기사를 셉니다 — 호재·악재 표시는 Claude가 제목만 보고 한 참고 판단(API 키가 있을 때만). 같은 내용의 기사는 1건으로 합치고 하락 기사는 뺐습니다. 급증 = 5건 이상이면서 7일 평균의 3배 이상.${(NW.errors || []).length ? ' · 수집 오류: ' + NW.errors.map(esc).join(', ') : ''}</div></div>`; })() : '';
  const newsH = riseH + newsB;
  const miss = SC.mk === 'KR' && (M.fix_miss || []).length ? `<details class="note small" style="margin-bottom:8px"><summary>소분류 보정·테마 파일에서 못 찾은 종목 <b>${M.fix_miss.length}개</b> — 눌러서 보기 (정확한 상장 종목명이나 코드로 고쳐 주세요)</summary><div style="margin-top:4px">${M.fix_miss.map(esc).join(' · ')}</div></details>` : '';
  // 월별 순위표: 달마다 1등 → 꼴등 순서로
  const nTop = SC.all ? 999 : 10, hl = SC.hl;
  const board = ms.length ? (() => { const cols = ms.map(m => L.groups.filter(g => isNum(g.monthly?.[m])).sort((a, b) => b.monthly[m] - a.monthly[m]));
      const nRow = Math.min(nTop, Math.max(...cols.map(c => c.length)));
      const hg = hl && L.groups.find(g => g.name === hl);
      return `${hg ? `<div class="note small" style="margin-bottom:6px">선택: <b>${esc(hl)}</b> ${lblTag(hg.label)} — ${ms.map((m, i) => { const r = cols[i].findIndex(g => g.name === hl); return `${+m.slice(5)}월 ${r >= 0 ? r + 1 + '위' : '-'}`; }).join(' · ')}
          <button class="icon-btn" style="font-size:12px" onclick="secGroup('${SC.mk}','${L.key}',${esc(JSON.stringify(hl))})">업종 상세 →</button> <button class="icon-btn" style="font-size:12px" onclick="SC.hl=null;renderSector()">선택 해제</button></div>` : '<div class="small muted" style="margin-bottom:6px">칸을 누르면 그 업종이 달마다 몇 위였는지 모든 달에 표시됩니다.</div>'}
        ${pager}<div class="monw"><table class="mont mbd"><colgroup><col class="cr">${ms.map(() => '<col>').join('')}</colgroup><thead><tr><th>순위</th>${ms.map(m => `<th>${+m.slice(5)}월${m === S.cur ? '*' : ''}<small>시장 ${isNum(B.monthly?.[m]) ? sgn(B.monthly[m] * 100, 1) : '-'}</small></th>`).join('')}</tr></thead><tbody>
        ${Array.from({length: nRow}, (_, r) => `<tr><td class="num"><b>${r + 1}</b></td>${cols.map((c, i) => { const g = c[r]; if (!g) return '<td></td>'; const v = g.monthly[ms[i]], on = hl === g.name;
          return `<td class="${on ? 'on' : ''}" onclick="SC.hl=${on ? 'null' : esc(JSON.stringify(g.name))};renderSector()" title="${esc(g.name)} ${ms[i]}: ${pct(v)}"><span>${esc(g.name)}</span><b class="num ${rc(v)}">${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%</b></td>`; }).join('')}</tr>`).join('')}</tbody></table></div>
        <div style="margin-top:6px"><button class="icon-btn" style="font-size:12px" onclick="SC.all=!SC.all;renderSector()">${SC.all ? '상위 10위만' : `전체 ${L.groups.length}위까지 보기`}</button></div>`; })() : '';
  const tabs = [['cand', `주도주 후보 ${C.length}`], ...(newsH ? [['news', '뉴스·키워드']] : []), ['ind', esc(L.name)], ['mon', '월별 수익률'], ...(SC.mk === 'KR' ? [['flow', '수급 현황']] : [])];
  const tab = tabs.some(t => t[0] === SC.tab) ? SC.tab : 'cand', isT = tab === 'ind' || tab === 'mon';
  $('#app').innerHTML = `<div class="sect"><div class="section"><h2>섹터 트래커</h2><span class="small muted">ETF가 아니라 종목을 업종으로 묶어 계산 (국내 코스피·코스닥 전 종목, 미국 S&P500·나스닥 유니버스) · ${esc(S.asof)} 기준</span></div>
    <div class="stabs" role="tablist">${tabs.map(([k, n]) => `<button role="tab" aria-selected="${tab === k}" class="${tab === k ? 'on' : ''}" onclick="SC.tab='${k}';SC.all=false;renderSector()">${n}</button>`).join('')}</div>
    <div class="controls"><div class="seg">${btn('mk', 'KR', '<span class="mk kr">KR</span> 국내', SC.mk === 'KR')}${btn('mk', 'US', '<span class="mk us">US</span> 미국', SC.mk === 'US')}</div>
      ${isT ? `<div class="seg">${M.levels.map(l => btn('lv', l.key, `${esc(l.name)} <span class="dim small">${l.groups.length}</span>`, l.key === L.key)).join('')}</div>
      <input placeholder="업종·종목 검색" value="${esc(SC.q)}" oninput="SC.q=this.value;clearTimeout(window._sq);window._sq=setTimeout(()=>{renderSector();const e=document.querySelector('#app input');e&&(e.focus(),e.setSelectionRange(e.value.length,e.value.length))},300)" style="width:160px">
      ${tab === 'ind' ? `<select onchange="SC.sort=this.value;renderSector()">${[['r20', '20일 수익률'], ['r5', '5일'], ['r60', '60일'], ['ytd', '연초 이후'], ['label', '주도 상태'], ['near_hi', '52주 고점 근접'], ['tv_chg', '거래대금 증가'], ['mcap', '시총']].map(([k, n]) => `<option value="${k}" ${SC.sort === k ? 'selected' : ''}>${n} 순</option>`).join('')}</select>` : ''}` : ''}</div>
    ${tab === 'flow' ? (FV.pop = false, flowHtml()) : tab === 'news' ? newsH : tab === 'cand' ? candH : tab === 'ind' ? `<div class="small dim" style="margin-bottom:8px">분류: ${esc(L.src || '')} · 업종 수익률 = 시총 가중${L.key === 'theme' ? ' (테마는 동일 비중)' : ''} · 행을 누르면 종목별 시총·영업이익률·PER·5/10/20/60/120일 추이</div>
    ${miss}${tbl}` : `<div class="section" style="margin-top:4px"><h2>월별 ${esc(L.name)} 수익률</h2><span class="small muted">주도 섹터인지, 한 달 반짝한 테마인지 보는 표 · * = 이번 달(진행 중)</span></div>
    <div class="controls"><div class="seg">${years.map(y => btn('yr', y, y + '년', y === yr)).join('')}</div>
      <div class="seg">${btn('mode', 'board', '월별 순위표', SC.mode === 'board')}${btn('mode', 'ret', '수익률 %', SC.mode === 'ret')}${btn('mode', 'ex', '시장 대비 %p', SC.mode === 'ex')}${btn('mode', 'rank', '순위', SC.mode === 'rank')}${SC.mk === 'KR' ? btn('mode', 'flow', '외+기 수급 억원', SC.mode === 'flow') : ''}</div>
      <span class="small muted">${SC.mode === 'board' ? '달마다 1위부터 순서대로' : '월 이름을 누르면 그 달 순으로 정렬'}</span></div>
    ${SC.mode === 'board' ? board : heatT}
    <details class="note small" style="margin-top:8px"><summary><b>상태 판정 규칙</b> — 눌러서 보기</summary>(그 달 업종 간 순위 기준)<br>
      ${lblTag('주도 지속')} 최근 4개월(이번 달 포함) 중 3번 이상 상위 25% · ${lblTag('신규 부상')} 지난달·이번 달에 상위 25%인데 그 전 6개월엔 1번 이하<br>
      ${lblTag('반짝 후 이탈')} 최근 6개월 안에 상위 10%를 찍었지만 지난달·이번 달은 중간 아래, 그 6개월 동안 상위 25%는 2번 이하 · ${lblTag('꾸준한 강세')} 최근 12개월 중 시장보다 오른 달이 3분의 2 이상<br>
      <span class="dim">월별 값은 일봉(약 2년)으로 바로 계산해 저장하고, 확정된 달은 이후에도 바뀌지 않게 쌓아 둡니다 (최근 2개월만 다시 계산). 업종 구성은 현재 기준이라 과거 달에 없던 종목도 포함됩니다.</span></details>`}</div>`;
}
function secGroup(mk, lv, name) {
  const S = D.sect, M = S.markets[mk], L = M.levels.find(l => l.key === lv), g = L?.groups.find(x => x.name === name); if (!g) return;
  SG.k = SG.k || 'r20';
  const allR = g.codes.map(c => S.stocks[mk + ':' + c]).filter(Boolean), k = SG.k, lim = mk === 'US' ? 2e9 : 1e11, limT = mk === 'US' ? '20억 달러' : '1,000억원';
  const bigR = allR.filter(s => !isNum(s.mcap) || s.mcap >= lim), nHid = bigR.length ? allR.length - bigR.length : 0, rows = SG.all || !nHid ? allR : bigR;
  const sv = s => k === 'mcap' ? s.mcap || 0 : k === 'flow' ? (s.f20 || 0) + (s.i20 || 0) : k === 'ma' ? (s.ma_n ?? -1) + (s.ma === '정배열' ? 10 : s.pre ? 6 : 0) : s[k] ?? -9;
  rows.sort((a, b) => sv(b) - sv(a));
  const ms = Object.keys(g.monthly || {}).sort().slice(-12), mmx = Math.max(0.01, ...ms.map(m => Math.abs(g.monthly[m])));
  const pp = v => isNum(v) ? (v * 100).toFixed(1) + '%' : '-';
  const sorts = [['r20', '20일'], ['r5', '5일'], ['r60', '60일'], ['ytd', '연초'], ['mcap', '시총'], ['opm', '영업이익률'], ['revg', '매출성장'], ['ma', '이평 배열'], ['off_hi', '52주 고점 근접'], ['tv_chg', '거래대금 증가']].concat(mk === 'KR' ? [['flow', '외+기 수급']] : []);
  openModal(`<h3 style="font-size:18px">${esc(g.name)} ${lblTag(g.label)} <span class="small muted">${esc(L.name)} · ${g.n}종목${g.mcap ? ' · 시총 ' + capTxt({mcap: g.mcap, market: mk}) : ''}</span></h3>
    <div class="plan">${[['5일', g.r5], ['20일', g.r20], ['60일', g.r60], ['120일', g.r120], ['연초 이후', g.ytd]].map(([n, v]) => `<div><small>${n} <span class="dim">시장 ${pct(M.bench[n === '연초 이후' ? 'ytd' : 'r' + parseInt(n)])}</span></small><b>${pc1(v)}</b></div>`).join('')}
      <div><small>영업이익률 · 매출성장 (중앙값)</small><b>${pp(g.opm)} · ${pct(g.revg)}</b><small>PER ${f2(g.per, 1)} · PBR ${f2(g.pbr, 2)} · ROE ${pp(g.roe)}</small></div>
      <div><small>20일 상승 / 20일선 위</small><b>${isNum(g.up20) ? Math.round(g.up20 * 100) : '-'}% / ${isNum(g.above20) ? Math.round(g.above20 * 100) : '-'}%</b><small>상위권 ${g.topq12}/${g.n12}개월 · 시장 이긴 달 ${g.beat12}/${g.n12}</small></div>
      <div><small>52주 고점 5% 이내 / 거래대금 증가</small><b>${isNum(g.near_hi) ? Math.round(g.near_hi * 100) : '-'}% / ${pct(g.tv_chg, 0)}</b><small>종목 비율 · 최근 5일 ÷ 20일 평균</small></div></div>
    ${ms.length ? `<div class="small muted">최근 12개월 월별 수익률 (진한 막대 = 그 달 상위 25%, 아래 작은 숫자 = 시장 대비 %p)</div><div style="display:grid;grid-template-columns:repeat(${ms.length},1fr);gap:3px;align-items:end;height:90px;margin:4px 0 2px">${ms.map(m => { const v = g.monthly[m]; return `<div title="${m} ${pct(v)} · 시장 ${pct(M.bench.monthly?.[m])}" style="height:${Math.max(3, Math.abs(v) / mmx * 86)}px;background:${v >= 0 ? 'var(--up)' : 'var(--down)'};opacity:${g.rank?.[m] >= 0.75 ? 1 : 0.55};border-radius:3px 3px 0 0"></div>`; }).join('')}</div>
      <div style="display:grid;grid-template-columns:repeat(${ms.length},1fr);gap:3px;text-align:center" class="small">${ms.map(m => `<div><span class="dim">${+m.slice(5)}월</span><br>${pc1(g.monthly[m])}<br><span class="dim" style="font-size:10px">${isNum(M.bench.monthly?.[m]) ? sgn((g.monthly[m] - M.bench.monthly[m]) * 100, 1) : ''}</span></div>`).join('')}</div>
      ${g.mflow && ms.some(m => g.mflow[m]) ? `<div style="display:grid;grid-template-columns:repeat(${ms.length},1fr);gap:3px;text-align:center;margin-top:4px;border-top:1px solid var(--line);padding-top:4px" class="small">${ms.map(m => { const x = g.mflow[m]; return `<div title="${m} 외국인 ${x ? Math.round(x[0] / 1e8).toLocaleString() : '-'}억 · 기관 ${x ? Math.round(x[1] / 1e8).toLocaleString() : '-'}억${x ? subTxt(x) : ''}">${x ? eokN(x[0] + x[1]) : '<span class="dim">-</span>'}</div>`; }).join('')}</div><div class="small dim" style="text-align:right">↑ 월별 외국인+기관 순매수 (억원, 숫자에 대면 외국인·기관 따로)</div>
      ${ms.some(m => (g.mflow[m] || []).slice(2).some(isNum)) ? [[2, '연기금'], [3, '투신'], [4, '사모']].map(([j, n]) => `<div style="display:grid;grid-template-columns:repeat(${ms.length},1fr);gap:3px;text-align:center" class="small">${ms.map(m => { const v = (g.mflow[m] || [])[j]; return `<div>${isNum(v) ? eokN(v) : '<span class="dim">-</span>'}</div>`; }).join('')}</div><div class="small dim" style="text-align:right">↑ ${n}</div>`).join('') : '<div class="small dim" style="text-align:right">연기금·투신·사모 월별은 KRX 금액 자료가 들어오는 달부터 쌓입니다</div>'}` : ''}` : ''}
    <div class="controls" style="margin-top:10px"><span class="small muted">정렬</span> ${sorts.map(([kk, n]) => `<button class="icon-btn" style="font-size:12px;${k === kk ? 'border-color:var(--accent);color:var(--accent)' : ''}" onclick="SG.k='${kk}';secGroup('${mk}','${lv}',${esc(JSON.stringify(name))})">${n}</button>`).join(' ')}${nHid ? ` <button class="icon-btn" style="font-size:12px;color:var(--warn)" aria-pressed="${!!SG.all}" onclick="SG.all=!SG.all;secGroup('${mk}','${lv}',${esc(JSON.stringify(name))})">${SG.all ? `시총 ${limT} 미만 숨기기` : `시총 ${limT} 미만 ${nHid}종목 보기`}</button>` : ''}</div>
    <div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th>5일</th><th class="hm">10일</th><th>20일</th><th>60일</th><th class="hm">120일</th><th>이평</th><th>52주<br><span class="dim small">고점 대비</span></th><th>거래대금<br><span class="dim small">5일/20일</span></th><th class="hm">영업이익률</th><th class="hm">매출성장</th><th class="hm">PER · PBR</th><th class="hm">ROE</th>${mk === 'KR' ? '<th class="hm">외+기 20일<br><span class="dim small">억원</span></th>' : ''}</tr></thead><tbody>
    ${rows.map(s => `<tr onclick="SV.from={mk:'${mk}',lv:'${lv}',g:${esc(JSON.stringify(name))}};stockView('${mk}','${s.code}')"><td class="l name"><b>${esc(s.name)}</b>${s.ind_fix ? ` <span class="tag" title="네이버 분류: ${esc(s.ind_fix)}">보정</span>` : ''}<small>${s.mcap ? capTxt({mcap: s.mcap, market: mk}) + ' · ' : ''}${s.code}${lv !== 'ind' && s.ind ? '<span class="hm"> · ' + esc(s.ind) + '</span>' : ''}</small></td>
      <td class="num">${price(s.price, mk)}<br><span class="small">${pc1(s.chg1d)}</span></td><td class="num" style="${heat(s.r5, 0.1)}">${pc1(s.r5)}</td><td class="num hm" style="${heat(s.r10, 0.12)}">${pc1(s.r10)}</td><td class="num" style="${heat(s.r20, 0.15)}">${pc1(s.r20)}</td><td class="num" style="${heat(s.r60, 0.3)}">${pc1(s.r60)}</td><td class="num hm" style="${heat(s.r120, 0.45)}">${pc1(s.r120)}</td>
      <td>${maTag(s)}</td><td class="num" style="${isNum(s.off_hi) && s.off_hi >= -0.05 ? 'color:var(--up);font-weight:800' : ''}">${isNum(s.off_hi) ? (s.off_hi >= -0.0005 ? '신고가' : pct(s.off_hi)) : '-'}</td>
      <td class="num" style="${isNum(s.tv_chg) && s.tv_chg >= 0.5 ? 'color:var(--warn);font-weight:800' : ''}">${pct(s.tv_chg, 0)}</td><td class="num hm">${pp(s.opm)}</td><td class="num hm ${cls(s.revg)}">${pct(s.revg)}</td><td class="num hm">${f2(s.per, 1)}<br><span class="small">${f2(s.pbr, 2)}</span></td><td class="num hm">${pp(s.roe)}</td>${mk === 'KR' ? `<td class="num hm">${isNum(s.f20) ? eokN((s.f20 || 0) + (s.i20 || 0)) : '-'}</td>` : ''}</tr>`).join('')}</tbody></table></div>
    <div class="small dim">52주 고점 대비 5% 이내는 굵게 · 거래대금 증가 = 최근 5일 평균 ÷ 20일 평균 − 1 (+50% 이상은 노란색) · 이평 = 5·10·20·60·120일선 배열과 현재가가 위에 있는 이평선 수 · 영업이익률·매출성장은 ${mk === 'KR' ? 'DART/네이버 최근 연간·TTM' : '야후 최근 12개월'} · 종목을 누르면 상세(차트·매출 추이·동종 비교)</div>`);
  if (SG.first) { const b = $('#mbody'); b.querySelector('h3').after(b.querySelector('.controls'), b.querySelector('.tablewrap')); }
}
const SG = {k: 'r20'};
/* ---------------- 원칙 스크린 (13F 가 없는 거장: AI 위원회 탭 아래) ---------------- */
function principleBlock() {
  const G = D.gurus; if (!G?.info) return '';
  const order = (G.order || Object.keys(G.info)).filter(k => G.info[k]);
  if (!order.includes(UI.pg)) UI.pg = order[0];
  const k = UI.pg, info = G.info[k], sc = G.screens?.[k];
  return `<div class="gurus">${order.map(g => `<div class="card click ${g === k ? 'on' : ''}" onclick="UI.pg='${g}';$('#prin').innerHTML=principleBlock()"><b>${G.info[g].name}</b><span class="small muted">${G.info[g].style}</span></div>`).join('')}</div>
    <div class="grid g2"><div class="card"><h3>핵심 개념</h3><ul class="clean">${info.concepts.map(c => `<li>${esc(c)}</li>`).join('')}</ul></div>
    <div class="card"><h3>이 툴의 매매 규칙</h3><ul class="clean">${info.rules.map(c => `<li>${esc(c)}</li>`).join('')}</ul>${info.note ? `<div class="note">${esc(info.note)}</div>` : ''}</div></div>
    ${sc ? screenBlock(k, sc) : ''}`;
}
function screenBlock(k, rows) {
  if (!rows.length) return '<div class="section"><h2>원칙 스크리닝</h2></div><div class="empty">조건을 통과한 종목이 없습니다.</div>';
  const extra = {buffett: r => `ROE ${f2(r.roe, 1)}% · PER ${f2(r.per, 1)} · 적정가 ${pct(r.upside, 0)}`,
    lynch: r => `PEG ${f2(r.peg, 2)} · EPS성장 ${pct(r.eps_growth, 0)} · ${r.category}`, oneil: r => `RS ${f2(r.rs6_pct, 0)} · 피벗 ${price(r.pivot, r.market)}`,
    marks: r => `고점대비 ${pct(r.drawdown, 0)} · PER ${f2(r.per, 1)}`, druckenmiller: r => `RS ${f2(r.rs6_pct, 0)}`,
    munger: r => `확신도 ${r.score} · ${esc(r.reason)}`, graham: r => `확신도 ${r.score} · ${esc(r.reason)}`}[k] || (() => '');
  window._guruRows = rows;
  return `<h3 style="margin:14px 0 8px">원칙 스크리닝 결과 <span class="small muted">조건 충족률 순 (데이터 없는 조건은 제외하고 계산)</span></h3>
    <div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>현재가</th><th>충족</th><th class="l">조건</th><th class="l">핵심 수치</th><th>진입</th><th>손절</th><th>목표</th></tr></thead><tbody>
    ${rows.map((r, i) => `<tr onclick="${['munger', 'graham'].includes(k) ? `comDetail('${r.market}','${r.code}')` : `detail('${k}','${r.market}','${r.code}',window._guruRows[${i}])`}"><td class="l name"><b>${esc(r.name)}</b><small>${r.code} · ${r.market}${r.sector ? ' · ' + esc(r.sector) : ''}</small></td>
      <td class="num">${price(r.price, r.market)}</td><td class="num">${r.passed}/${r.total}</td>
      <td class="l" style="white-space:normal;min-width:260px">${r.checks.map(c => `<span class="tag ${c.ok ? 'ok' : 'no'}" style="${c.ok == null ? 'opacity:.35' : ''}">${c.ok ? '✓' : c.ok === false ? '✗' : '–'} ${esc(c.label)}</span>`).join('')}</td>
      <td class="l small" style="white-space:normal;min-width:220px">${extra(r)}</td><td class="num">${price(r.entry, r.market)}</td><td class="num down">${price(r.stop, r.market)}</td><td class="num up">${price(r.target, r.market)}</td></tr>`).join('')}</tbody></table></div>`;
}
/* ---------------- 요약 · 자금흐름 지도 ---------------- */
const TONE_C = {on: ['주식에 우호적', 'var(--good)'], off: ['주식에 비우호적', 'var(--bad)'], rot: ['다른 자산으로 이동', 'var(--warn)'], warn: ['포지션 과밀', 'var(--warn)']};
const KIND_N = {risk: '위험자산 (주식)', credit: '크레딧', safe: '안전자산 (채권)', cash: '현금성', alt: '대체자산'};
const bn = (v, d = 1) => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : v < 0 ? '−' : ''}$${Math.abs(v / 1e9).toFixed(d)}B</span>` : '-';
function bars(pts) {   // 주간 순유입 막대 (빨강 유입·파랑 유출)
  if (!pts?.length) return '';
  const v = pts.map(p => p[1]), mx = Math.max(...v.map(Math.abs)) || 1, w = 100 / v.length;
  return `<svg viewBox="0 0 100 34" preserveAspectRatio="none" style="width:100%;height:30px">${v.map((x, i) => { const h = Math.abs(x) / mx * 16; return `<rect x="${(i * w + w * 0.15).toFixed(2)}" y="${(x >= 0 ? 17 - h : 17).toFixed(2)}" width="${(w * 0.7).toFixed(2)}" height="${Math.max(h, 0.4).toFixed(2)}" fill="${x >= 0 ? 'var(--up)' : 'var(--down)'}"/>`; }).join('')}<line x1="0" x2="100" y1="17" y2="17" stroke="var(--line)" stroke-width=".5"/></svg>`;
}
function flowsHtml() {
  const S = D.sum; if (!S) return {h: '<div class="empty">자금흐름 자료는 다음 정기 실행부터 생성됩니다.</div>', after: () => {}};
  const F = S.flows || {}, E = F.etf || {}, I = F.ici || {}, CF = F.cftc || {};
  const sig = (F.signals || []).map(x => { const t = TONE_C[x.tone] || TONE_C.warn; return `<div class="card sigcard" style="border-left:4px solid ${t[1]}"><span class="tag" style="color:${t[1]};border-color:${t[1]}">${t[0]}</span> <b>${esc(x.title)}</b><div class="det">${esc(x.detail)}</div></div>`; }).join('');
  const B = (E.buckets || []).filter(b => b.ok && isNum(b.f4w)), etfOk = B.length >= (E.buckets || []).length / 2;
  const srt = B.slice().sort((a, b) => a.f4w - b.f4w);
  const outs = srt.filter(b => b.f4w < 0).slice(0, 3), ins = srt.filter(b => b.f4w > 0).reverse().slice(0, 3);
  const route = !etfOk ? '<div class="note">ETF 자금흐름은 지금 표시하지 않습니다. 원천(야후)이 ETF 주식 수를 갱신하지 않아 믿을 만한 숫자를 만들 수 없습니다. 미국 자금흐름은 아래 ICI 주간 공식 통계를 보세요.</div>' : `<div class="card" style="margin-bottom:12px"><h3>4주 자금 이동 경로 <span class="small muted">ETF 설정·환매 추정 · 기준 ${esc(E.asof || '-')}</span></h3>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><div><span class="small muted">빠진 곳</span><br>${outs.map(b => `<span class="tag" style="font-size:13px">${esc(b.name)} ${bn(b.f4w)}</span>`).join(' ') || '<span class="dim">-</span>'}</div>
      <div style="font-size:26px;color:var(--sub)">→</div><div><span class="small muted">들어간 곳</span><br>${ins.map(b => `<span class="tag" style="font-size:13px">${esc(b.name)} ${bn(b.f4w)}</span>`).join(' ') || '<span class="dim">-</span>'}</div></div></div>`;
  const tiles = !etfOk ? '' : Object.keys(KIND_N).map(k => { const xs = (E.buckets || []).filter(b => b.kind === k); if (!xs.length) return '';
    return `<div class="card"><h3>${KIND_N[k]}</h3>${xs.map(b => b.ok ? `<div style="display:grid;grid-template-columns:1fr 90px;gap:6px;align-items:center;padding:6px 0;border-top:1px solid var(--line)">
      <div><b>${esc(b.name)}</b> <span class="dim small">${b.tickers.join('·')}</span><div class="small">4주 ${bn(b.f4w)} <span class="dim">(AUM ${isNum(b.pct4w) ? (b.pct4w * 100).toFixed(1) + '%' : '-'})</span> · 1주 ${bn(b.f1w)} · 13주 ${bn(b.f13w)}</div></div>
      <div title="최근 26주 주간 순유입">${bars(b.weekly)}</div></div>` : `<div class="small dim" style="padding:6px 0;border-top:1px solid var(--line)">${esc(b.name)} — ${b.stale ? '원천이 갱신되지 않아 표시 안 함' : b.pending ? '매일 기록 쌓는 중 (2회 실행 후 표시)' : '자료 없음'}</div>`).join('')}</div>`; }).join('');
  const C = I.combined || {}, cd = C.dates || [], R = C.rows || {};
  const RL = [['Equity', '주식 합계'], ['Domestic', '  美 국내주식'], ['World', '  해외주식'], ['Bond', '채권'], ['Commodity', '원자재'], ['Hybrid', '혼합'], ['Total', '합계']];
  const mb = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : ''}${(v / 1000).toFixed(1)}</span>` : '-';
  const ici = cd.length ? `<div class="tablewrap"><table><thead><tr><th class="l">$B (주간)</th>${cd.slice(-5).map(d => `<th>${d.slice(5).replace('-', '.')}</th>`).join('')}<th>5주 합</th></tr></thead><tbody>
      ${RL.map(([k, n]) => { const v = (R[k] || []).slice(-5); return `<tr><td class="l" style="white-space:pre">${n}</td>${v.map(x => `<td class="num">${mb(x)}</td>`).join('')}<td class="num"><b>${mb(v.reduce((a, b) => a + (b || 0), 0))}</b></td></tr>`; }).join('')}</tbody></table></div>` : '<div class="empty">ICI 자료 없음</div>';
  const M = I.mmf || {}, mt = (M.total || []).filter(isNum), mc = (M.chg || []).filter(isNum);
  const OF = Object.entries(I.mmf_ofr || {}), ofl = OF[OF.length - 1], ofp = OF[OF.length - 2], of12 = OF[OF.length - 13];
  const ofr = ofl ? `<div class="plan" style="margin-top:10px"><div><small>전체 MMF (OFR, 월말 ${esc(ofl[0].slice(0, 7))})</small><b>$${(ofl[1] / 1000).toFixed(2)}T</b></div>
      <div><small>전월 대비</small><b class="${cls(ofp ? ofl[1] - ofp[1] : null)}">${ofp ? sgn(ofl[1] - ofp[1], 0) + 'B' : '-'}</b></div><div><small>1년 전 대비</small><b class="${cls(of12 ? ofl[1] - of12[1] : null)}">${of12 ? pct(ofl[1] / of12[1] - 1, 1) : '-'}</b></div></div>
      <div class="small dim">개인+기관 전체 · SEC N-MFP 기반 월간 (위 주간 자료가 개인 MMF뿐일 때 기관 자금까지 보완)</div>` : '';
  const m4 = mc.slice(-4).reduce((a, b) => a + b, 0), mavg = mc.length >= 8 ? mc.slice(-13).reduce((a, b) => a + b, 0) / mc.slice(-13).length * 4 : null;
  const mmf = mt.length ? `<div class="plan"><div><small>MMF 잔고</small><b>$${(mt[mt.length - 1] / 1000).toFixed(2)}T</b></div><div><small>1주 변화</small><b class="${cls(mc[mc.length - 1])}">${sgn(mc[mc.length - 1], 0)}B</b></div>
      <div><small>4주 변화</small><b class="${cls(m4)}">${sgn(m4, 0)}B</b></div><div><small>평소 4주(13주 평균)</small><b>${isNum(mavg) ? sgn(mavg, 0) + 'B' : '-'}</b></div></div>
      <div class="small muted">${isNum(mavg) ? (m4 > mavg ? '평소보다 빠르게 쌓이는 중 → <b>대기자금(드라이파우더) 적립</b>' : '평소보다 덜 쌓이거나 빠지는 중 → <b>현금이 위험자산으로 이동</b> 가능성') : '이력 쌓이는 중 (매주 누적)'}</div><div id="mmfc" class="chart sm" style="height:150px"></div>` : '<div class="empty">MMF 자료 없음</div>';
  const cft = (CF.rows || []).length ? `<div class="tablewrap"><table><thead><tr><th class="l">시장</th><th>레버리지 펀드 순포지션</th><th>1주</th><th>4주</th><th>52주 위치</th><th>자산운용사 순포지션</th></tr></thead><tbody>
      ${CF.rows.map((r, i) => `<tr onclick="cftcChart(${i})"><td class="l"><b>${esc(r.name)}</b> <span class="dim small">${esc(r.asof)}</span></td><td class="num ${cls(r.net)}">${sgn(r.net / 1000, 1)}K</td><td class="num ${cls(r.chg1w)}">${sgn(r.chg1w / 1000, 1)}K</td>
        <td class="num ${cls(r.chg4w)}">${isNum(r.chg4w) ? sgn(r.chg4w / 1000, 1) + 'K' : '-'}</td><td class="num" style="min-width:110px">${isNum(r.pct52) ? `${bar(r.pct52, r.pct52 <= 10 || r.pct52 >= 90 ? 'var(--warn)' : 'var(--accent)')} ${r.pct52.toFixed(0)}` : '-'}</td>
        <td class="num ${cls(r.am_net)}">${sgn(r.am_net / 1000, 1)}K</td></tr>`).join('')}</tbody></table></div><div class="small dim">계약 수(K=천 계약). 52주 위치 0 = 1년 중 가장 숏, 100 = 가장 롱. 행을 누르면 추이.</div>` : `<div class="empty">CFTC 자료 없음${CF.error ? ' · ' + esc(CF.error) : ''}</div>`;
  const K = F.kr || {}, jo = v => isNum(v) ? (v / 1e12).toFixed(1) + '조' : '-', joc = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : ''}${(v / 1e12).toFixed(1)}조</span>` : '-';
  const kr = (K.deposit || K.credit) ? `<div class="card" style="margin-bottom:12px"><h3><span class="mk kr">KR</span> 국내 증시 자금 <span class="small muted">금투협 종합통계 · 다음 영업일 13시 갱신${K.deposit ? ' · 기준 ' + esc(K.deposit.asof) : ''}</span></h3>
      <div class="plan"><div><small>투자자예탁금</small><b>${jo(K.deposit?.now)}</b><small>20일 ${joc(K.deposit?.chg20)} · 1년 중앙값 대비 ${pct(K.deposit?.vs_median, 0)}</small></div>
      <div><small>신용거래융자</small><b>${jo(K.credit?.now)}</b><small>20일 <span class="${cls(K.credit?.chg20_pct)}">${pct(K.credit?.chg20_pct)}</span> · 5일 ${pct(K.credit?.chg5_pct)}</small></div>
      <div><small>반대매매 비중</small><b ${K.forced && K.forced.pct >= Math.max(8, K.forced.pct_avg20 * 1.5) ? 'style="color:var(--warn)"' : ''}>${isNum(K.forced?.pct) ? K.forced.pct.toFixed(1) + '%' : '-'}</b><small>20일 평균 ${isNum(K.forced?.pct_avg20) ? K.forced.pct_avg20.toFixed(1) + '%' : '-'}</small></div>
      <div><small>대고객 RP 매도잔고</small><b>${jo(K.rp?.now)}</b><small>20일 ${joc(K.rp?.chg20)}</small></div></div>
      <div class="grid g2" style="align-items:start"><div><b class="small">투자자예탁금 (조)</b><div id="krdep" class="chart sm" style="height:150px"></div><b class="small" style="display:block;margin-top:8px">신용거래융자 (조)</b><div id="krcrd" class="chart sm" style="height:150px"></div></div>
      <div>${K.funds?.rows?.length ? `<div class="tablewrap"><table><thead><tr><th class="l">펀드 순자산 (공모+사모)</th><th>현재</th><th>5일</th><th>20일</th><th>60일</th></tr></thead><tbody>
        ${K.funds.rows.map(r => `<tr><td class="l">${esc(r.name)}</td><td class="num">${jo(r.now)}</td><td class="num">${joc(r.chg5)}</td><td class="num">${joc(r.chg20)}</td><td class="num">${joc(r.chg60)}</td></tr>`).join('')}
        ${K.cma ? `<tr><td class="l">CMA 잔고 (전체)</td><td class="num">${jo(K.cma.now)}</td><td class="num">${joc(K.cma.chg5)}</td><td class="num">${joc(K.cma.chg20)}</td><td class="num">-</td></tr>` : ''}</tbody></table></div>
        <div class="small dim">MMF·채권형은 순자산 변화 ≈ 자금 유출입, 주식형은 주가 변동(평가손익)이 섞여 있음 · 기준 ${esc(K.funds.asof)}</div>` : ''}</div></div>
      <div class="small dim">예탁금 = 주식 매수 대기자금(개인), 신용융자 = 빚투 규모(결제일 기준이라 실제보다 이틀 늦음), RP 매도잔고 = 증권사 단기 현금성 운용.${(K.errors || []).length ? ' · ' + K.errors.map(esc).join(' · ') : ''}</div></div>` : (K.errors?.length ? `<div class="note small">국내 자금(금투협) 수집 실패: ${K.errors.map(esc).join(' · ')}</div>` : '');
  const KM = S.kr_market || {}, ek = v => isNum(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : ''}${Math.round(v / 1e8).toLocaleString('ko-KR')}억</span>` : '-';
  const secOf = n => typeof n === 'string' ? (KM.secs || []).find(b => b.sector === n) : n;
  const secT = (xs, t) => xs?.length ? `<div><b class="small">${t}</b>${xs.map(secOf).filter(Boolean).map(b => `<div class="comp click" style="grid-template-columns:1fr 90px 90px;cursor:pointer" onclick="krSector(${esc(JSON.stringify(b.sector))})" title="누르면 종목별 순매수 금액"><span>${esc(b.sector)} <span class="dim small">${b.n}종목 ›</span></span><span class="num small">외 ${ek(b.f20)}</span><span class="num small">기 ${ek(b.i20)}</span></div>`).join('')}</div>` : '';
  const krm = KM.n ? `<div class="card" style="margin-bottom:12px"><h3><span class="mk kr">KR</span> 외국인·기관 수급 (시장 합산) <span class="small muted">수급 탭 ${KM.n}종목 합산 · 20거래일</span></h3>
      <div class="plan"><div><small>외국인 순매수 5일 / 20일</small><b>${ek(KM.f5)}</b><small>20일 ${ek(KM.f20)}</small></div>
      <div><small>기관 순매수 5일 / 20일</small><b>${ek(KM.i5)}</b><small>20일 ${ek(KM.i20)}</small></div>
      <div><small>외국인 보유율 (시총 가중)</small><b>${isNum(KM.fr_now) ? KM.fr_now.toFixed(2) + '%' : '-'}</b><small>20일 <span class="${cls(KM.fr_chg20)}">${isNum(KM.fr_chg20) ? sgn(KM.fr_chg20, 2) + '%p' : '-'}</span></small></div></div>
      <div class="grid g2">${secT(KM.sec_in, '돈이 들어간 업종 (외국인+기관 20일)')}${secT(KM.sec_out, '돈이 빠진 업종 (외국인+기관 20일)')}</div>
      ${(KM.secs || []).length ? `<div style="margin-top:8px"><button class="icon-btn" style="font-size:12px" onclick="krSector('')">전체 업종 보기 (${KM.secs.length}개) ›</button></div>` : ''}
      <div class="small dim">업종을 누르면 종목별 외국인·기관 순매수 금액(5일·20일)과 종목 상세(개요·차트·매출 추이). 유니버스 종목만 합산한 값이라 시장 전체 공식 집계와 다를 수 있습니다. 보유율은 현재 시총을 가중치로 고정해 20일 전과 비교.</div></div>` : '';
  const h = `<div class="note small" style="margin-bottom:10px">돈이 <b>주식 → 현금성(대기)</b>으로 빠지면 재진입 여력이지만, <b>주식 → 금·채권·이머징·인프라 등 다른 시장</b>으로 빠지면 주식에는 비우호입니다. ${esc(F.notes || '')} 생성 ${esc(S.generated || '')}</div>
    ${sig ? `<div class="g22" style="margin-bottom:12px">${sig}</div>` : ''}
    ${kr}${krm}
    ${route}<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(250px,1fr))">${tiles}</div>
    ${creditHtml()}
    ${sub('usflow', '美 펀드 흐름 · MMF · CFTC 레버리지 펀드 포지션', `<div class="grid g2"><div class="card"><h3>ICI 주간 펀드·ETF 순유출입 <span class="small muted">장기 뮤추얼펀드 + ETF 합산 추정${I.combined_src ? ' · ' + esc(I.combined_src) : ''}</span></h3>${ici}${I.upload?.stale ? `<div class="small" style="color:var(--bad)">⚠ 집 PC 업로드가 10일 넘게 없음${I.upload.last ? ' (마지막 ' + esc(I.upload.last) + ')' : ''} — 표 숫자는 이전 기록. PC의 ici_upload.log 확인</div>` : ''}${(I.errors || []).length ? `<div class="small dim">${I.errors.map(esc).join(' · ')}</div>` : ''}</div>
      <div class="card"><h3>美 MMF 잔고 <span class="small muted">${esc(M.src || 'ICI 주간')} · 대기자금</span></h3>${mmf}${ofr}</div></div>
    <div class="card" style="margin-top:12px"><h3>CFTC 레버리지 펀드 포지션 <span class="small muted">헤지펀드·CTA (TFF, 선물)</span></h3>${cft}</div>`, true)}`;
  const after = () => {
    const drawMmf = () => { if (mt.length && $('#mmfc') && !$('#mmfc').dataset.done) { $('#mmfc').dataset.done = 1; lwcLines($('#mmfc'), [{points: (M.dates || []).map((d, i) => [d, M.total[i]])}]); } };
    const ic = $('#s-usflow'); if (ic) { if (ic.open) drawMmf(); ic.addEventListener('toggle', () => ic.open && drawMmf()); }
    if (K.deposit && $('#krdep')) lwcLines($('#krdep'), [{points: K.deposit.series}]);
    if (K.credit && $('#krcrd')) lwcLines($('#krcrd'), [{points: K.credit.series}]);
  };
  return {h, after};
}
/* ---------------- 크레딧: BDC·CLO·사모신용 (자금흐름 '크레딧' 칸과 함께) ---------------- */
const fbn = v => isNum(v) ? (Math.abs(v) >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : '$' + (v / 1e9).toFixed(1) + 'B') : '-';
function mixBars(o, color = 'var(--accent)') {
  const xs = Object.entries(o || {}).filter(([, v]) => isNum(v) && v > 0).sort((a, b) => (['기타', '미분류'].includes(a[0]) - ['기타', '미분류'].includes(b[0])) || b[1] - a[1]);
  if (!xs.length) return '<div class="small dim">자료 없음</div>';
  const mx = Math.max(...xs.map(x => x[1]));
  return xs.map(([k, v]) => `<div class="comp" style="grid-template-columns:120px 1fr 56px"><span>${esc(k)}</span><span>${bar(v * 100 / mx, color)}</span><b class="num small">${(v * 100).toFixed(1)}%</b></div>`).join('');
}
function creditHtml() {
  const CR = D.sum?.flows?.credit; if (!CR) return '';
  const cards = D.macro?.cards || {}, B = CR.bdc || {}, CL = CR.clo || {}, N = CR.news || {};
  const sp = (CR.spread_keys || []).map(k => cards[k]).filter(Boolean);
  const spH = sp.length ? `<div class="plan">${sp.map(c => { const q = c.key === 'SLOOS', ch = q ? c.chg3m : c.chg1m;
      return `<div class="click" onclick="macroChart('${c.key}')"><small>${esc(c.name)}</small><b>${c.last.toFixed(2)}%</b><small>${q ? '전분기' : '1개월'} <span class="${cls(ch)}">${isNum(ch) ? (q ? sgn(ch, 1) + '%p' : sgn(ch * 100, 0) + 'bp') : '-'}</span> · ${esc(c.date)}</small></div>`; }).join('')}</div>
    <div class="small dim">스프레드(OAS)가 벌어지면(빨강) 신용 위험 회피. SLOOS = 기업대출 기준을 강화한 은행 비율(분기) — 높을수록 돈줄이 마름. 누르면 차트.</div>` : '<div class="small dim">스프레드 자료 없음 (FRED)</div>';
  const R = B.rows || [], ok = R.filter(r => r.ok), A = B.all || {};
  const bdc = ok.length ? `<div class="tablewrap"><table><thead><tr><th class="l">BDC</th><th>주당 NAV<br><span class="dim small">전분기</span></th><th>P/NAV<br><span class="dim small">1년</span></th><th>추이</th></tr></thead><tbody>
      ${R.map((r, i) => r.ok ? `<tr onclick="bdcDetail(${i})" style="cursor:pointer"><td class="l"><b>${esc(r.ticker)}</b> <span class="small muted">${esc(r.name)}</span><br><span class="dim small">${esc(r.asof)} 기준</span></td>
        <td class="num">$${r.nav.toFixed(2)}<br><span class="small ${cls(r.qoq)}">${pct(r.qoq)}</span></td>
        <td class="num"><span style="${isNum(r.p_nav) && (r.p_nav < 0.9 || r.p_nav > 1.15) ? 'color:var(--warn)' : ''}">${isNum(r.p_nav) ? r.p_nav.toFixed(2) + '배' : '-'}</span><br><span class="small ${cls(r.yoy)}">${pct(r.yoy)}</span></td><td style="width:70px">${spark(r.series)}</td></tr>` : '').join('')}
      ${A.n ? `<tr onclick="bdcDetail(-1)" style="cursor:pointer"><td class="l"><b>BDC 전체</b><br><span class="small muted">SEC 신고 ${A.n}개사</span></td><td class="num" colspan="2">투자 ${fbn(A.total)}${(A.net_assets || []).length ? '<br><span class="small">순자산 ' + fbn(A.net_assets[A.net_assets.length - 1][1]) + '</span>' : ''}</td><td style="width:70px">${spark(A.net_assets)}</td></tr>` : ''}</tbody></table></div>
      <div class="small dim">행을 누르면 업종별·투자유형별 대출 비중. P/NAV 1배 미만 = 순자산보다 싸게 거래(시장이 대출 부실을 의심). ${esc(B.source || '')} · 분기 공시라 1~2개월 늦음${B.pending ? ` · 과거 자료 받는 중(남은 파일 ${B.pending}개)` : ''}</div>`
    : `<div class="empty">BDC 자료 받는 중 — SEC 파일을 몇 번의 정기 실행에 나눠 받습니다${B.pending ? ` (남은 파일 ${B.pending}개)` : ''}</div>`;
  const cl = ['clo_liab', 'clo_loans'].map(k => CL[k]).filter(Boolean);
  const clo = cl.length ? `<div class="plan">${cl.map(c => `<div class="click" onclick="cloDetail()"><small>${esc(c.name)}</small><b>$${(c.last / 1000).toFixed(0)}B</b><small>전분기 <span class="${cls(c.qoq)}">${pct(c.qoq)}</span> · 1년 <span class="${cls(c.yoy)}">${pct(c.yoy)}</span> · ${esc(c.asof.slice(0, 7))}</small></div>`).join('')}</div>
      <div class="small dim">${esc(CL.source || '')} · 2~3개월 늦게 발표. 누르면 추이와 CLO ETF 자금흐름.</div>` : '<div class="small dim">CLO 자료 없음 (FRED)</div>';
  const nl = (N.items || []).slice(0, 10);
  const news = `<div style="margin-top:6px"><div class="small muted" style="margin-bottom:6px">최근 3일 헤드라인 · ${esc(N.asof || '-')}</div>
      ${(N.summary || []).length ? `<div class="note small" style="margin-bottom:8px"><b>요약</b> (AI가 헤드라인만 보고 정리 — 원문 확인 필요)<ul style="margin:4px 0 0 16px;padding:0">${N.summary.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
      ${nl.length ? nl.map(x => `<div style="padding:5px 0;border-top:1px solid var(--line)"><a href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="dim small">${esc(x.source)} · ${esc(x.time)}</span></div>`).join('') : '<div class="small dim">최근 3일 뉴스 없음</div>'}
      <div class="small dim" style="margin-top:6px">비상장 BDC 모집액·사모신용 펀드 자금처럼 유료 집계(Stanger·PitchBook 등)를 인용한 숫자는 공식 자료가 아닙니다.</div></div>`;
  const warnTag = '<span class="tag" style="color:var(--warn);border-color:var(--warn)">확실하지 않은 사실</span>';
  return `<div class="card" style="margin-top:12px" id="creditbox"><h3>BDC·CLO·사모신용 크레딧 <span class="small muted">공식 자료: SEC·연준 · ETF 흐름은 위 '크레딧' 칸</span></h3>
    <b class="small">신용 스프레드·대출 태도</b>${spH}</div>
    ${sub('cr-bdc', `BDC 주당 순자산(NAV) · 업종별 대출 비중 <span class="dim small">${ok.length}곳</span>`, bdc, false)}
    ${sub('cr-clo', 'CLO 잔액 · CLO ETF 흐름', clo, false)}
    ${sub('cr-news', `사모신용·BDC·CLO 뉴스 ${warnTag}`, news, false)}`;
}
const covN = (c, w) => isNum(c) ? ` <span class="small" style="color:${c < 0.5 ? 'var(--warn)' : 'var(--sub)'}">· 분류된 ${Math.round(c * 100)}% 기준${c < 0.5 ? ` — 나머지는 회사가 표준 태그 없이 공시(${w} 원문 확인)` : ''}</span>` : '';
function bdcDetail(i) {
  const B = D.sum?.flows?.credit?.bdc || {};
  if (i < 0) {
    const A = B.all || {};
    return openModal(`<h3>BDC 전체 <span class="muted small">SEC 신고 ${A.n}개사 · 공시 기준 ${esc(A.period_min || '')}~${esc(A.period_max || '')}</span></h3>
      <div class="plan"><div><small>투자 공정가치 합계</small><b>${fbn(A.total)}</b></div>${(A.net_assets || []).length ? `<div><small>순자산 합계 (${esc(A.net_assets[A.net_assets.length - 1][0])})</small><b>${fbn(A.net_assets[A.net_assets.length - 1][1])}</b></div>` : ''}</div>
      <div class="grid g2" style="align-items:start"><div><b class="small">업종별 대출 비중</b>${covN(A.ind_cov, '각 사')}${mixBars(A.ind)}</div><div><b class="small">투자 유형</b>${covN(A.type_cov, '각 사')}${mixBars(A.type, 'var(--accent2)')}</div></div>
      <b class="small" style="display:block;margin-top:10px">BDC 전체 순자산 합계 ($B, 분기말)</b><div id="bdcc" class="chart sm" style="height:180px"></div>
      <div class="small dim">회사별 가장 최근 투자 명세를 공정가치로 가중 합산. 업종 이름은 회사마다 표기가 달라 키워드로 묶었습니다(미분류·기타 포함).</div>`,
      () => (A.net_assets || []).length && lwcLines($('#bdcc'), [{points: A.net_assets.map(([d, v]) => [d, Math.round(v / 1e8) / 10])}]));
  }
  const r = (B.rows || [])[i]; if (!r) return;
  const m = r.mix || {};
  openModal(`<h3>${esc(r.ticker)} · ${esc(r.name)} <span class="muted small">SEC BDC Data Sets · ${esc(r.asof)}</span></h3>
    <div class="plan"><div><small>주당 NAV</small><b>$${r.nav.toFixed(2)}</b></div><div><small>전분기</small><b class="${cls(r.qoq)}">${pct(r.qoq)}</b></div><div><small>1년</small><b class="${cls(r.yoy)}">${pct(r.yoy)}</b></div>
      <div><small>주가 / P/NAV</small><b>${isNum(r.price) ? '$' + r.price.toFixed(2) : '-'} <span class="small">${isNum(r.p_nav) ? r.p_nav.toFixed(2) + '배' : ''}</span></b></div><div><small>순자산</small><b>${fbn(r.net_assets)}</b></div></div>
    <div id="bdcc" class="chart sm" style="height:180px"></div>
    ${m.period ? `<div class="grid g2" style="align-items:start;margin-top:10px"><div><b class="small">업종별 대출 비중 <span class="dim">(${esc(m.period)} 명세 ${m.n}건 · ${fbn(m.total)})</span></b>${covN(m.ind_cov, '공시')}${m.ind_src ? `<span class="small dim"> · ${esc(m.ind_src)}</span>` : ''}${mixBars(m.ind)}</div><div><b class="small">투자 유형</b>${covN(m.type_cov, '공시')}${m.type_src ? `<span class="small dim"> · ${esc(m.type_src)}</span>` : ''}${mixBars(m.type, 'var(--accent2)')}</div></div>
      ${(m.raw || []).length ? `<details style="margin-top:8px"><summary class="small">공시 원래 업종 이름 (상위 15)</summary>${m.raw.map(([k, v]) => `<div class="comp" style="grid-template-columns:1fr 56px"><span class="small">${esc(k)}</span><b class="num small">${(v * 100).toFixed(1)}%</b></div>`).join('')}</details>` : ''}
      ${m.url ? `<div class="small" style="margin-top:6px"><a href="${esc(m.url)}" target="_blank" rel="noopener">원 공시 보기 (SEC)</a></div>` : ''}` : '<div class="small dim">투자 명세(SOI) 자료 없음</div>'}`,
    () => lwcLines($('#bdcc'), [{points: r.series}]));
}
function cloDetail() {
  const F = D.sum?.flows || {}, CL = F.credit?.clo || {};
  const bk = (F.etf?.buckets || []).filter(b => ['clo_aaa', 'clo_bbb', 'loan'].includes(b.key));
  openModal(`<h3>CLO 상세 <span class="muted small">${esc(CL.source || '')}</span></h3>
    <b class="small">잔액 추이 ($B)</b> <span class="small" style="color:#7c9cff">■ CLO 채권 잔액</span> <span class="small" style="color:#8b94a7">■ CLO 보유 미국 기업대출</span>
    <div id="cloc" class="chart sm" style="height:200px"></div>
    <b class="small" style="display:block;margin-top:10px">CLO·레버리지론 ETF 자금흐름 (ETF 설정·환매)</b>
    ${bk.map(b => b.ok ? `<div style="display:grid;grid-template-columns:1fr 90px;gap:6px;align-items:center;padding:6px 0;border-top:1px solid var(--line)"><div><b>${esc(b.name)}</b> <span class="dim small">${b.tickers.join('·')}</span><div class="small">4주 ${bn(b.f4w)} · 1주 ${bn(b.f1w)} · 13주 ${bn(b.f13w)}</div></div><div>${bars(b.weekly)}</div></div>`
      : `<div class="small dim" style="padding:6px 0;border-top:1px solid var(--line)">${esc(b.name)} — ${b.stale ? '원천이 갱신되지 않아 표시 안 함' : b.pending ? '매일 기록 쌓는 중' : '자료 없음'}</div>`).join('')}
    <div class="note small" style="margin-top:10px">CLO의 업종별 대출 비중은 무료 공식 자료가 없습니다(트러스티 보고서·Intex 등 유료). 대신 AAA(JAAA)와 BBB(JBBB) ETF 자금 방향 차이로 투자자들이 위험을 어느 쪽으로 지는지 봅니다. Z.1 잔액은 해외(케이맨) 발행분이며, 일부 항목은 연준이 대출 자료로 추정한 값입니다.</div>`,
    () => lwcLines($('#cloc'), ['clo_liab', 'clo_loans'].filter(k => CL[k]).map(k => ({points: CL[k].series}))));
}
function cftcChart(i) {
  const r = D.sum?.flows?.cftc?.rows?.[i]; if (!r) return;
  openModal(`<h3>${esc(r.name)} · 레버리지 펀드 순포지션 <span class="muted small">계약 수, 최근 1년</span></h3><div id="cfc" class="chart sm"></div>`, () => lwcLines($('#cfc'), [{points: r.series}], {hist: true}));
}

/* ---------------- 모의매매 ---------------- */
function viewPaper() {
  $('#app').innerHTML = `<h2>모의매매</h2>${paperBlock().replace(/^\s*<div class="section"><h2>[\s\S]*?<\/h2>([\s\S]*?)<\/div>/, '<div class="small muted" style="margin:-6px 0 10px">$1</div>')}`;
  drawPaperChart();
}
/* ---------------- 검증 · 백테스트 ---------------- */
function liveBlock() {
  const T = D.track || {summary: {}, recent: []};
  const nm = {trend: '추세추종', value: '가치투자', flow: '수급단타(종료)', oneil: '오닐 CAN SLIM'};
  const sm = Object.entries(T.summary), rec = T.recent || [];
  return `<div class="section"><h2>규칙 전략 신호 성과 (실시간 기록)</h2><span class="small muted">'매수' 신호가 나온 날 기록 → 이후 일봉으로 목표/손절/만기 판정 · 같은 날 목표·손절이 모두 닿으면 손절로 보수 처리 · 수수료·세금 미반영</span></div>
    <div class="grid g3">${sm.length ? sm.map(([k, s]) => `<div class="card"><h3>${nm[k] || k}</h3><div class="plan"><div><small>신호</small><b>${s.signals}</b></div><div><small>종료</small><b>${s.closed}</b></div><div><small>진행</small><b>${s.open}</b></div>
      <div><small>승률</small><b>${s.win_rate == null ? '-' : (s.win_rate * 100).toFixed(0) + '%'}</b></div><div><small>평균 수익</small><b class="${cls(s.avg_ret)}">${pct(s.avg_ret)}</b></div><div><small>평균 R</small><b>${sgn(s.avg_r)}</b></div></div></div>`).join('') : '<div class="empty">아직 기록된 신호가 없습니다.</div>'}</div>
    <h3 style="margin:14px 0 8px">최근 신호</h3><div class="tablewrap" style="max-height:520px;overflow:auto"><table><thead><tr><th class="l">일자</th><th class="l">전략</th><th class="l">종목</th><th>진입</th><th>손절</th><th>목표</th><th class="l">상태</th><th>수익률</th><th>R</th></tr></thead><tbody>
    ${rec.map(s => `<tr onclick="detail('${s.strategy}','${s.market}','${s.code}',${esc(JSON.stringify(s))})"><td class="l">${s.date}</td><td class="l">${nm[s.strategy] || s.strategy}</td><td class="l name"><b>${esc(s.name)}</b><small>${s.code} · ${s.market}</small></td>
      <td class="num">${price(s.entry, s.market)}</td><td class="num">${price(s.stop, s.market)}</td><td class="num">${price(s.target, s.market)}</td>
      <td class="l"><span class="tag">${s.status}</span></td><td class="num ${cls(s.ret)}">${pct(s.ret)}</td><td class="num">${sgn(s.r_mult)}</td></tr>`).join('')}</tbody></table></div>`;
}
const VT = [['sig', '추세 신호', sgBlock], ['bt', 'DART 백테스트', btBlock], ['lpt', '저PBR 점수', lptBlock], ['live', '실시간 신호', liveBlock]];
function viewVerify() {
  const cur = VT.find(t => t[0] === UI.vt) || VT[0];
  $('#app').innerHTML = `<h2>검증 · 백테스트</h2>
    <div class="subtabs" role="tablist">${VT.map(([k, n]) => `<button role="tab" aria-selected="${k === cur[0]}" class="${k === cur[0] ? 'on' : ''}" onclick="UI.vt='${k}';viewVerify()">${n}</button>`).join('')}</div>
    ${cur[2]()}`;
  drawBtChart();
  const sgt = $('#sgt'); if (sgt) sgt.onclick = e => { if (e.target.dataset.v) { SG_SEL = e.target.dataset.v; viewVerify(); } };
}

function lptBlock() {
  const T = D.lpt;
  const head = `<div class="section"><h2>정책 저PBR 점수 검증</h2><span class="small muted">매주 첫 실행에 금융·비금융 상위 20종목(동일가중)을 기록 → 코스피 대비 성과 · 3개월=63거래일, 6개월=126거래일</span></div>`;
  if (!T?.cohorts?.length) return head + '<div class="empty">다음 정기 실행부터 기록됩니다.</div>';
  const S = T.summary || {}, sm = (g, k) => { const x = S[`${g}_${k}`] || {}; return x.n ? `<b class="${cls(x.avg_excess)}">${pct(x.avg_excess, 1)}</b> <span class="dim">(${x.n}회 · 승률 ${(x.hit * 100).toFixed(0)}%)</span>` : '<span class="dim">아직 기간 미도달</span>'; };
  return head + `<div class="grid g2" style="margin-bottom:10px">${['비금융', '금융'].map(g => `<div class="card"><h3>${g} 상위 20</h3><div class="small">3개월 초과수익 평균 ${sm(g, 'ret3m')}</div><div class="small">6개월 초과수익 평균 ${sm(g, 'ret6m')}</div></div>`).join('')}</div>
    <div class="tablewrap" style="max-height:320px;overflow:auto"><table><thead><tr><th class="l">기록일</th><th class="l">구분</th><th>현재까지</th><th>코스피</th><th>초과</th><th>3개월</th><th class="hm">코스피 3M</th><th>6개월</th><th class="hm">코스피 6M</th><th class="l hm">상위 5종목</th></tr></thead><tbody>
    ${T.cohorts.map(c => `<tr><td class="l">${c.date}</td><td class="l">${c.group}</td><td class="num ${cls(c.ret)}">${pct(c.ret, 1)}</td><td class="num ${cls(c.bench)}">${pct(c.bench, 1)}</td>
      <td class="num ${cls(c.ret - c.bench)}">${isNum(c.ret) && isNum(c.bench) ? pct(c.ret - c.bench, 1) : '-'}</td><td class="num ${cls(c.ret3m)}">${pct(c.ret3m, 1)}</td><td class="num hm">${pct(c.bench3m, 1)}</td>
      <td class="num ${cls(c.ret6m)}">${pct(c.ret6m, 1)}</td><td class="num hm">${pct(c.bench6m, 1)}</td><td class="l hm small">${(c.names || []).map(esc).join(', ')}</td></tr>`).join('')}</tbody></table></div>`;
}

/* ---------------- 13F 기관 포트폴리오 ---------------- */
function viewInst13() {
  const I = D.i13;
  if (!I?.groups) return $('#app').innerHTML = '<h2>13F 기관 포트폴리오</h2><div class="empty">다음 정기 실행부터 생성됩니다. (첫 실행은 펀드·분기 공시를 나눠 받아 2~4회 실행에 걸쳐 채워집니다)</div>';
  const G = I.groups[UI.ig] || {periods: [], quarters: {}, funds: []};
  const qs = G.periods || [];
  if (!qs.includes(UI.iq)) UI.iq = qs[qs.length - 1] || '';
  const Q = G.quarters?.[UI.iq] || {};
  const qn = p => p ? `${p.slice(0, 4)}Q${Math.ceil(+p.slice(5, 7) / 3)}` : '-';
  const sig = typeof qdSignals === 'function' ? qdSignals() : {};
  const flag = t => t && sig['US|' + t] ? ` <b style="color:var(--warn)" title="${esc(sig['US|' + t].join(', '))}">⚑</b>` : '';
  const stock = r => r.ticker ? `<b>${esc(r.ticker)}</b>${flag(r.ticker)} <span class="dim small">${esc((r.name || '').slice(0, 28))}</span>` : `<b>${esc((r.name || '-').slice(0, 30))}</b> <span class="dim small">티커 미확인</span>`;
  const wp = x => isNum(x) ? (x * 100).toFixed(1) + '%' : '-';
  const usd = x => !isNum(x) ? '-' : (x < 0 ? '−' : '') + (Math.abs(x) >= 1e9 ? '$' + (Math.abs(x) / 1e9).toFixed(1) + 'B' : '$' + (Math.abs(x) / 1e6).toFixed(0) + 'M');
  const who = arr => (arr || []).map(([f, a, w]) => `<span class="tag" title="비중 ${wp(w)}">${esc(f.split(' (')[0])} ${a}</span>`).join('');
  const consT = (rows, side) => rows?.length ? `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>${side === 'buy' ? '매수' : '매도'} 펀드</th><th>반대</th><th>보유 펀드<br><span class="dim small">전 분기→</span></th><th>${side === 'buy' ? '순매수' : '순매도'}(추정)</th><th class="l hm">펀드 (신규·증가 / 청산·감소)</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="l">${stock(r)}</td><td class="num"><b class="${side === 'buy' ? 'up' : 'down'}">${side === 'buy' ? r.n_buy : r.n_sell}</b></td><td class="num dim">${side === 'buy' ? r.n_sell : r.n_buy}</td>
      <td class="num">${r.holders_prev}→<b>${r.holders}</b></td><td class="num ${side === 'buy' ? 'up' : 'down'}">${usd(side === 'buy' ? r.dv_buy : r.dv_sell)}</td><td class="l hm small">${who(side === 'buy' ? r.buy : r.sell)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">2곳 이상이 함께 움직인 종목이 없습니다.</div>';
  const chgT = (rows, kind) => rows?.length ? `<div class="tablewrap"><table><thead><tr><th class="l">펀드</th><th class="l">종목</th><th>비중<br><span class="dim small">전→이번</span></th><th>비중 변화</th><th>금액<br><span class="dim small">전→이번</span></th><th>순매수(추정)</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="l small">${esc(r.fund)}</td><td class="l">${stock(r)}</td><td class="num">${wp(r.w0)}→<b>${wp(r.w1)}</b></td><td class="num ${cls(r.w1 - r.w0)}">${sgn((r.w1 - r.w0) * 100, 1)}%p</td>
      <td class="num">${usd(r.v0)}→<b>${usd(r.v1)}</b></td><td class="num ${cls(r.dv)}">${usd(r.dv)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">해당 없음</div>';
  const LO = UI.ig === 'longonly';
  const holdT = (rows) => rows?.length ? `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>보유 펀드 수</th><th>변화</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="l">${stock(r)}</td><td class="num">${r.holders_prev}→<b>${r.holders}</b></td><td class="num ${cls(r.holders - r.holders_prev)}">${sgn(r.holders - r.holders_prev, 0)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">해당 없음</div>';
  const views = [['cons', '함께 산·판 종목'], ['notable', '주목할 변화'], ['opt', '옵션 (풋·콜)'], ['funds', '펀드별 포트폴리오']];
  const optT = (rows, k, amtk) => rows?.length ? `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>펀드 수</th><th>명목가 합계</th><th class="l">펀드</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="l">${stock(r)}</td><td class="num"><b>${(r[k] || []).length}</b></td><td class="num">${usd(r[amtk])}</td><td class="l small">${(r[k] || []).map(([f, a, v, h]) => `<span class="tag" title="${usd(v)}" ${h === '하락 베팅' ? 'style="color:var(--down);border-color:var(--down)"' : ''}>${esc(f.split(' (')[0])} ${a}${h ? ' · ' + h : ''}</span>`).join('')}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">해당 없음</div>';
  let body = '';
  if (UI.iv === 'cons') body = `<div class="grid g2"><div class="card"><h3>여러 펀드가 함께 <span class="up">산</span> 종목 <span class="small muted">신규 편입 또는 주식 수 +20%↑</span></h3>${consT(Q.cons_buy, 'buy')}</div>
      <div class="card"><h3>여러 펀드가 함께 <span class="down">판</span> 종목 <span class="small muted">전량 매도 또는 주식 수 −20%↓</span></h3>${consT(Q.cons_sell, 'sell')}</div></div>
      <div class="card" style="margin-top:12px"><h3>의견이 갈린 종목 <span class="small muted">2곳 이상 사고 2곳 이상 판 종목</span></h3>${consT(Q.contested, 'buy')}</div>`;
  else if (UI.iv === 'opt') body = `<div class="note small" style="margin-bottom:10px">13F 옵션 값은 프리미엄이 아니라 <b>기초자산 명목가</b>(계약 주식 수 × 분기말 주가)입니다. 풋이 반드시 하락 베팅은 아니고 보유 주식의 헤지일 수 있습니다.</div>
      <div class="grid g2"><div class="card"><h3>풋을 새로 사거나 늘린 종목 <span class="small muted">같은 펀드가 주식도 보유 = 헤지 추정 · 주식 없음 = <span class="down">하락 베팅</span></span></h3>${optT(Q.opt_put, 'puts', 'put_amt')}</div>
      <div class="card"><h3>콜을 새로 사거나 늘린 종목 <span class="small muted">상승 베팅</span></h3>${optT(Q.opt_call, 'calls', 'call_amt')}</div></div>
      <div class="card" style="margin-top:12px"><h3>옵션 청산 <span class="small muted">풋·콜 포지션을 정리한 종목</span></h3>${Q.opt_exit?.length ? `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th class="l">풋 청산</th><th class="l">콜 청산</th></tr></thead><tbody>
        ${Q.opt_exit.map(r => `<tr><td class="l">${stock(r)}</td><td class="l small">${r.put_exit.map(([f]) => `<span class="tag">${esc(f.split(' (')[0])}</span>`).join('') || '-'}</td><td class="l small">${r.call_exit.map(([f]) => `<span class="tag">${esc(f.split(' (')[0])}</span>`).join('') || '-'}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">해당 없음</div>'}</div>`;
  else if (UI.iv === 'notable') body = `<div class="grid g2">
      <div class="card"><h3>${LO ? '큰 금액 신규 편입 <span class="small muted">$5억 이상</span>' : '비중 큰 신규 편입 <span class="small muted">2% 이상</span>'}</h3>${chgT(Q.big_new)}</div>
      <div class="card"><h3>${LO ? '큰 금액 전량 매도 <span class="small muted">$5억 이상</span>' : '비중 컸던 종목 전량 매도 <span class="small muted">2% 이상</span>'}</h3>${chgT(Q.big_exit)}</div>
      <div class="card"><h3>${LO ? '대규모 순매수 <span class="small muted">+$5억 이상</span>' : '비중 급증 <span class="small muted">+3%p 이상</span>'}</h3>${chgT(Q.w_up)}</div>
      <div class="card"><h3>${LO ? '대규모 순매도 <span class="small muted">−$5억 이상</span>' : '비중 급감 <span class="small muted">−3%p 이상</span>'}</h3>${chgT(Q.w_dn)}</div>
      <div class="card"><h3>보유 펀드 수 증가</h3>${holdT(Q.holders_up)}</div>
      <div class="card"><h3>보유 펀드 수 감소</h3>${holdT(Q.holders_down)}</div></div>`;
  else {
    const F = (G.funds || []).find(f => f.key === UI.ifund) || (G.funds || [])[0];
    body = `<div class="seg" id="ifund" style="margin-bottom:10px;flex-wrap:wrap">${(G.funds || []).map(f => `<button data-v="${f.key}" class="${F && f.key === F.key ? 'on' : ''}" ${f.stale ? 'style="opacity:.6" title="최신 분기 공시 없음"' : ''}>${esc(f.label.split(' (')[0])}${f.stale ? ' ⏸' : ''}</button>`).join('')}</div>` + (F ? `
      ${F.profile ? `<div class="note" style="margin-top:0"><b>${esc(F.profile[0])}</b> — ${esc(F.profile[1])}${F.profile[2] ? `<br><span class="dim">${esc(F.profile[2])}</span>` : ''}</div>` : ''}
      <div class="card"><h3>${esc(F.label)} <span class="small muted">${esc(F.edgar_name || '')} · ${qn(F.period)} (공시 ${esc(F.filed || '-')})</span>${F.stale ? ` <span class="tag" style="color:var(--warn)">마지막 공시 ${qn(F.period)} — 이후 13F 없음</span>` : ''}</h3>
      <div class="plan"><div><small>13F 평가액</small><b>${usd(F.total)}</b></div><div><small>종목 수</small><b>${F.n_pos}</b></div><div><small>상위 10 비중</small><b>${wp(F.top10_w)}</b></div><div><small>분기 회전율</small><b>${wp(F.turnover)}</b></div></div>
      <div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>비중</th><th>평가액</th><th class="l">이번 분기</th><th>비중 변화</th><th class="l hm">분기별 비중 (${F.periods.map(qn).join(' → ')})</th></tr></thead><tbody>
      ${F.top.map(r => `<tr><td class="l">${stock(r)}</td><td class="num"><b>${wp(r.w)}</b></td><td class="num">${usd(r.value)}</td><td class="l"><span class="tag ${r.act === '신규' || r.act === '증가' ? 'ok' : r.act === '감소' ? 's-매도' : ''}">${r.act}</span></td>
        <td class="num ${cls(r.dw)}">${isNum(r.dw) ? sgn(r.dw * 100, 1) + '%p' : '-'}</td><td class="l hm small num">${r.hist.map(x => x ? (x * 100).toFixed(1) : '·').join(' → ')}</td></tr>`).join('')}</tbody></table></div>
      ${F.options?.length ? `<div class="small" style="margin-top:8px"><b>옵션 포지션(명목가)</b> ${F.options.map(o => `<span class="tag">${esc(o.ticker || o.name)} 풋 ${usd(o.put)} · 콜 ${usd(o.call)}</span>`).join('')}</div>` : ''}</div>` : '<div class="empty">펀드 자료 없음</div>');
  }
  const profs = UI.ig === 'guru' && UI.iv !== 'funds' ? `<div class="gurus" style="margin-bottom:10px">${(G.funds || []).filter(f => f.profile).map(f => `<div class="card click" onclick="UI.iv='funds';UI.ifund='${f.key}';viewInst13()" title="${esc(f.profile[2] || '')}"><b>${esc(f.profile[0])}</b><span class="small muted">${esc(f.label.split(' (')[0])} · ${esc(f.profile[1])}</span></div>`).join('')}</div>` : '';
  $('#app').innerHTML = `<h2>13F 거장·기관 포트폴리오</h2>
    <div class="note small" style="margin-bottom:10px">미국 SEC 13F(분기말 기준, <b>분기 종료 후 최대 45일 늦게</b> 공시)로 본 대형 운용사의 미국 상장 <b>롱 포지션</b> 변화입니다. 공매도·해외주식·채권은 빠지고, 옵션은 따로 표시합니다.
      <b>거장 펀드</b> = 인물이 직접 운용하는 집중형(버핏·드러켄밀러·애크먼·클라만·테퍼 등) — 거장 본인의 실제 포트폴리오. 멀티매니저(Citadel·Millennium 등)와 인덱스 운용사(Vanguard·BlackRock 등)는 단기 회전·지수 추종이라 제외했습니다. 순매수 금액은 '주식 수 변화 × 분기말 가격' 추정치. ⚑ = Quant Desk 매수·관심 신호 종목.</div>
    <div class="controls">
      <div class="seg" id="ig">${Object.entries(I.labels || {}).map(([k, t]) => `<button data-v="${k}" class="${UI.ig === k ? 'on' : ''}">${t} <span class="dim">${(I.groups[k]?.funds || []).length}</span></button>`).join('')}</div>
      <select id="iq">${qs.slice().reverse().map(p => `<option value="${p}" ${p === UI.iq ? 'selected' : ''}>${qn(p)} (전 분기 대비)</option>`).join('')}</select>
      <div class="seg" id="iv">${views.map(([v, t]) => `<button data-v="${v}" class="${UI.iv === v ? 'on' : ''}">${t}</button>`).join('')}</div>
      <span class="small muted">${UI.iv !== 'funds' ? `비교 가능한 펀드 ${Q.n_funds ?? 0}곳` : ''} · 생성 ${esc(I.generated || '')}</span>
    </div>${G.missing?.length ? `<div class="small muted" style="margin-bottom:6px">아직 수집 전: ${G.missing.map(esc).join(', ')}</div>` : ''}${profs}${body}`;
  for (const id of ['ig', 'iv', 'ifund']) if ($('#' + id)) $('#' + id).onclick = e => { const v = e.target.closest('button')?.dataset.v; if (v) { UI[id] = v; viewInst13(); } };
  $('#iq').onchange = e => { UI.iq = e.target.value; viewInst13(); };
}

/* ---------------- 방법론 ---------------- */
function viewMethod() {
  const w = D.meta?.warnings || [];
  $('#app').innerHTML = `<h2>방법론 · 데이터</h2><div class="grid g2" style="align-items:stretch">
  <div class="card"><h3>매크로 레짐 점수 (0~100)</h3><ul class="clean small">
    <li>구성요소별 신호 −1~+1 × 가중치 → 가중평균 → 50+50×평균</li><li>미국: S&P·나스닥 200일선 추세, VIX, 하이일드 스프레드(수준+1M 변화), 10Y-3M, 순유동성 3M, 실질금리, 달러, 시장폭</li>
    <li>한국: 코스피·코스닥 추세, 원/달러 1M, 반도체지수, 시장폭, 외국인 20일 순매수(유니버스 합), 미국 레짐, VIX</li>
    <li>권장 주식비중 = 20% + 0.8 × 점수 (방어 20% ~ 공격 100%)</li></ul></div>
  <div class="card"><h3>공통 매매 계획</h3><ul class="clean small"><li>손절폭은 전략별 최소~최대 범위로 제한 (추세 2~12%, 가치 6~15%, 오닐 7~8%)</li>
    <li>국내 가격은 호가단위로 반올림 (진입 반올림, 손절 내림, 목표 올림)</li><li>손익비 = (목표−진입) ÷ (진입−손절)</li>
    <li>포지션 = 원금 × 리스크% ÷ (진입−손절) — 손절 시 손실이 원금의 리스크%로 고정</li><li>신호: 매수점수와 매도점수를 함께 보고 '매수/관심/매도/중립' 분류</li></ul></div>
  <div class="card"><h3>데이터 출처</h3><ul class="clean small"><li>국내 종목·시총: KRX Open API(2027-01-29 종료) → KRX 웹 → 공공데이터포털 → 네이버 · 일봉: 네이버 → 공공데이터포털 → Yahoo</li>
    <li>국내 수급(외국인·기관·연기금·투신·사모): KRX 정보데이터시스템(12/25부터 비로그인) → 네이버</li><li>국내 재무·PBR: DART(사업·분기보고서, 주당순자산) · 업종: KRX 분류 → DART 산업분류</li>
    <li>미국 시세·펀더멘털·지수·환율·원자재: Yahoo Finance · 금리·유동성: FRED·美 재무부 · 국고채: 한국은행 ECOS</li><li>심리: CNN 공포탐욕, alternative.me · 13F: SEC EDGAR, 티커 변환 OpenFIGI · 경제지표·섹터·일정: Macro Insight</li></ul></div>
  <div class="card"><h3>한계와 주의</h3><ul class="clean small"><li>전략 계산은 하루 2회 스냅샷입니다 (미국 종목 가격·등락만 미국 장중 30분마다 갱신)</li><li>야후·네이버 비공식 경로는 구조 변경 시 깨질 수 있습니다 (아래 수집 경고 확인)</li>
    <li>수급현황은 매수·매도 신호가 아니라 외국인·기관 순매수/순매도 강도를 보여주는 참고 지표입니다</li><li>규칙 기반 점수이며 백테스트로 검증된 수익을 보장하지 않습니다</li></ul></div></div>
  <div class="section"><h2>수집 경고</h2><span class="small muted">${D.meta?.n_warnings || 0}건</span></div>
  <div class="card small">${w.length ? w.map(x => `<div class="muted">· ${esc(x)}</div>`).join('') : '<span class="muted">경고 없음</span>'}</div>
  <div class="small dim" style="margin-top:8px">분석 종목: KR ${D.meta?.counts?.KR ?? '-'} · US ${D.meta?.counts?.US ?? '-'} · 시작 ${D.meta?.started_at} → 완료 ${D.meta?.updated_at}</div>`;
}

/* ---------------- AI 직원 위원회 ---------------- */
const CUI = {strat: 'deep_value', mk: 'ALL', filter: 'ALL', q: '', basket: new Set(), cap: 100000000, mcap: 'ALL'};
const AG = ['buffett', 'munger', 'graham', 'lynch', 'druckenmiller'];
const sigCls = s => s === '사자' ? 's-매수' : s === '팔자' ? 's-매도' : s === '비쌈' ? 's-관심' : s === '기권' ? '' : 's-중립';
const VCLS = {매수: 's-매수', 관망: 's-중립', 회피: 's-매도', 보유: 's-관심', 매도: 's-매도', 자료부족: ''};
const vTag = (v, w) => v ? `<span class="tag ${VCLS[v[w]] || ''}">${v[w]}</span>` : '-';
function f13Badges(list) {
  if (!list || !list.length) return '';
  return `<div class="note small" style="margin:8px 0"><b>거장 펀드 실제 13F 보유</b> <span class="dim">(규칙으로 흉내 낸 아래 직원 의견과 별개인 실제 포트폴리오)</span><br>${list.map(h => `${esc(h.person || h.guru)} · ${esc(h.firm || '')} — 비중 <b>${(h.weight * 100).toFixed(1)}%</b> · ${esc(h.action || '')}${h.share_chg != null && h.action !== '신규' ? ` (${(h.share_chg * 100).toFixed(0)}%)` : ''} · ${esc(h.period || '')} 기준`).join('<br>')}</div>`;
}
function agBadge(x) { return `<span class="tag ${sigCls(x.l)}" style="${x.ab ? 'opacity:.4' : ''}">${x.l}${x.ab ? '' : ' ' + x.c}</span>${x.src === 'LLM' ? '<sup class="dim">AI</sup>' : ''}`; }
function blendWeights(rows, k) {
  const st = D.com.strategies[k], cap = D.com.max_position, sc = {};
  rows.forEach(r => sc[r.market + ':' + r.code] = r.conv[k].score);
  let w = {}, flat = null;
  const vals = Object.values(sc);
  if (st.mode === 'dollar_neutral') {
    const L = vals.filter(v => v > 0).reduce((a, b) => a + b, 0), S = -vals.filter(v => v < 0).reduce((a, b) => a + b, 0);
    if (L < 1e-9 && S < 1e-9) flat = '편입 가능한 종목 없음'; else if (L < 1e-9) flat = '롱 쪽 없음 — 달러 중립 불가'; else if (S < 1e-9) flat = '숏(회피) 쪽 없음 — 달러 중립 불가 (드러켄밀러 팔자 필요)';
    else for (const [t, s] of Object.entries(sc)) w[t] = s / (s > 0 ? L : S) * 0.5;
  } else {
    const G = vals.reduce((a, b) => a + Math.abs(b), 0);
    if (G < 1e-9) flat = '모든 종목 확신 0 — 전액 현금'; else for (const [t, s] of Object.entries(sc)) w[t] = s / G;
  }
  const clamps = [];
  for (const t in w) if (Math.abs(w[t]) > cap) { clamps.push([t, w[t], Math.sign(w[t]) * cap]); w[t] = Math.sign(w[t]) * cap; }
  const scap = D.com.sector_cap || 1, secOf = {}, bySec = {};
  rows.forEach(r => secOf[r.market + ':' + r.code] = r.sector || '');
  for (const t in w) if (w[t] > 0 && secOf[t]) (bySec[secOf[t]] = bySec[secOf[t]] || []).push(t);
  for (const [s, ts] of Object.entries(bySec)) { const tot = ts.reduce((a, t) => a + w[t], 0); if (tot > scap + 1e-9) { ts.forEach(t => w[t] *= scap / tot); clamps.push(['업종 ' + s, tot, scap]); } }
  const longs = Object.values(w).filter(v => v > 0).reduce((a, b) => a + b, 0), shorts = -Object.values(w).filter(v => v < 0).reduce((a, b) => a + b, 0);
  return {w, clamps, flat, longs, shorts, cash: Math.max(0, 1 - longs)};
}
function viewCommittee() {
  if (!D.com) return $('#app').innerHTML = '<div class="empty">committee.json 이 없습니다.</div>';
  const S = D.com.strategies;
  $('#app').innerHTML = `<h2>AI 직원 위원회 · 버핏 · 멍거 · 그레이엄 · 린치 · 드러켄밀러</h2>
    <div class="muted small" style="margin-bottom:10px">5명이 같은 재무 스냅샷(최소 4개 기간)을 보고 각자 사자·팔자·중립과 확신도(0~100)를 냅니다. 의견은 AI가, 비중은 계산식이 정합니다 — 선택한 전략으로 표를 섞어 목표 비중을 만들고, 한 종목 최대 ${(D.com.max_position * 100).toFixed(0)}%로 자른 뒤 나머지는 현금입니다. ${D.com.llm ? '<b>LLM 모드 켜짐</b>(상위 종목, AI 표시)' : '판단 엔진: 체크리스트 규칙(무료)'}</div>
    ${myBlock()}
    <div class="controls" style="margin-top:14px">
      <div class="seg" id="cst">${Object.entries(S).map(([k, s]) => `<button data-v="${k}" class="${CUI.strat === k ? 'on' : ''}">${s.name}</button>`).join('')}</div>
      <div class="seg" id="cmk">${['ALL', 'KR', 'US'].map(x => `<button data-v="${x}" class="${CUI.mk === x ? 'on' : ''}">${{ALL: '전체', KR: '국내', US: '미국'}[x]}</button>`).join('')}</div>
      <div class="seg" id="cfl">${[['ALL', '전체'], ['BULL', '사자 다수'], ['SPLIT', '의견 갈림'], ['BEAR', '팔자 다수']].map(([v, n]) => `<button data-v="${v}" class="${CUI.filter === v ? 'on' : ''}">${n}</button>`).join('')}</div>
      <div class="seg" id="ccap">${['ALL', '초대형', '대형', '중형', '소형'].map(x => `<button data-v="${x}" class="${CUI.mcap === x ? 'on' : ''}">${x === 'ALL' ? '전체 시총' : x}</button>`).join('')}</div>
      <input id="cq" placeholder="종목 검색" value="${esc(CUI.q)}" style="width:140px">
    </div>
    <div class="small muted" style="margin-bottom:8px">${esc(S[CUI.strat].desc)} · 가중치: ${Object.entries(S[CUI.strat].weights).map(([a, w]) => { const m = D.com.multipliers?.KR?.[a] ?? 1; return `${D.com.agents[a].name} ${w}배${m !== 1 ? ` <b style="color:${m > 1 ? 'var(--good)' : 'var(--bad)'}">(국내 ×${m.toFixed(2)})</b>` : ''}`; }).join(', ')}
      ${D.com.multipliers?.source ? `<br><span class="dim">국내 직원 가중치는 ${D.com.multipliers.source} 백테스트 성적표로 조정 (미국은 채점 기록이 없어 기본값)</span>` : ''}</div>
    <div class="grid" style="grid-template-columns:minmax(0,1fr) 340px;align-items:start" id="cgrid"><div id="ctbl"></div><div id="cbasket"></div></div>
    ${sec('prin', '원칙 스크린 · 13F가 없는 거장', '그레이엄·멍거·린치·오닐 — 실제 포트폴리오를 볼 수 없는 거장의 원칙을 규칙으로 옮겨 종목을 거릅니다', `<div id="prin">${principleBlock()}</div>`, false)}`;
  const re = () => viewCommittee();
  LIM.com = 0;
  $('#cst').onclick = e => { if (e.target.dataset.v) { CUI.strat = e.target.dataset.v; re(); } };
  $('#cmk').onclick = e => { if (e.target.dataset.v) { CUI.mk = e.target.dataset.v; re(); } };
  $('#cfl').onclick = e => { if (e.target.dataset.v) { CUI.filter = e.target.dataset.v; re(); } };
  $('#ccap').onclick = e => { if (e.target.dataset.v) { CUI.mcap = e.target.dataset.v; re(); } };
  $('#cq').oninput = e => { CUI.q = e.target.value; comTable(); };
  if (window.innerWidth < 900) $('#cgrid').style.gridTemplateColumns = '1fr';
  comTable(); comBasket(); renderMy();
  $('#mylist').addEventListener('keydown', e => { if (e.key === 'Enter') saveMy(); });
}
function comTable() {
  const k = CUI.strat, q = CUI.q.trim().toLowerCase();
  let rows = D.com.rows.filter(r => (CUI.mk === 'ALL' || r.market === CUI.mk) && (!q || r.name.toLowerCase().includes(q) || r.code.toLowerCase().includes(q)));
  if (CUI.mcap !== 'ALL') rows = rows.filter(r => capBucket(r) === CUI.mcap);
  if (CUI.filter === 'SPLIT') rows = rows.filter(r => r.split);
  if (CUI.filter === 'BULL') rows = rows.filter(r => r.n_bull >= 3);
  if (CUI.filter === 'BEAR') rows = rows.filter(r => r.n_bear >= 3);
  rows = rows.slice().sort((a, b) => b.conv[k].score - a.conv[k].score || b.conv[k].conv - a.conv[k].conv);
  const total = rows.length; rows = lim('com', rows);
  const used = Object.keys(D.com.strategies[k].weights);
  $('#ctbl').innerHTML = rows.length ? `<div class="tablewrap"><table><thead><tr><th></th><th class="l">종목</th><th>현재가</th>
    ${AG.map(a => `<th class="l hm" style="${used.includes(a) ? '' : 'opacity:.45'}">${D.com.agents[a].name.split(' ').pop()}</th>`).join('')}<th class="l om">5명 의견</th><th>확신</th><th class="l">신규 / 보유</th></tr></thead><tbody>
    ${rows.map(r => { const id = r.market + ':' + r.code, c = r.conv[k]; return `<tr>
      <td onclick="event.stopPropagation()"><input type="checkbox" ${CUI.basket.has(id) ? 'checked' : ''} onchange="toggleBasket('${id}',this.checked)"></td>
      <td class="l name" onclick="comDetail('${r.market}','${r.code}')"><b>${esc(r.name)}</b><small>${r.code} · ${r.exchange || r.market}${r.sector ? ' · ' + esc(r.sector) : ''}${r.mcap ? ` · ${capBucket(r)} ${capTxt(r)}` : ''}${r.split ? ' · <span style="color:var(--warn)">의견 갈림</span>' : ''}</small></td>
      <td class="num" onclick="comDetail('${r.market}','${r.code}')">${price(r.price, r.market)}<br><span class="dim small">PER ${f2(r.pe, 1)}${isNum(r.sec_per) ? ` <span title="업종 중앙 PER">(업종 ${f2(r.sec_per, 1)})</span>` : ''}</span></td>
      ${AG.map(a => `<td class="l hm" onclick="comDetail('${r.market}','${r.code}')" style="${used.includes(a) ? '' : 'opacity:.45'}">${agBadge(r.agents[a])}</td>`).join('')}
      <td class="l om small" onclick="comDetail('${r.market}','${r.code}')"><span class="up">사자 ${r.n_bull ?? 0}</span> · <span class="down">팔자 ${r.n_bear ?? 0}</span>${r.n_price ? ` · 비쌈 ${r.n_price}` : ''}</td>
      <td class="num ${cls(c.conv)}" onclick="comDetail('${r.market}','${r.code}')"><b>${sgn(c.conv)}</b></td><td class="l">${vTag(r.verdict, 'entry')} ${vTag(r.verdict, 'hold')}${r.f13?.length ? ' <span class="tag" title="거장 펀드 실제 13F 보유">13F</span>' : ''}</td></tr>`; }).join('')}</tbody></table></div>
    ${moreBtn('com', total, 'comTable()')}
    <div class="small dim" style="margin-top:6px">체크하면 오른쪽 포트폴리오에 담김 · 흐린 열은 이 전략에서 표가 반영되지 않는 직원</div>` : '<div class="empty">조건에 맞는 종목이 없습니다.</div>';
}
function toggleBasket(id, on) { on ? CUI.basket.add(id) : CUI.basket.delete(id); comBasket(); }
function comBasket() {
  const k = CUI.strat, st = D.com.strategies[k];
  let rows = D.com.rows.filter(r => CUI.basket.has(r.market + ':' + r.code)), auto = false;
  if (!rows.length) { auto = true; rows = D.com.rows.filter(r => CUI.mk === 'ALL' || r.market === CUI.mk).slice().sort((a, b) => b.conv[k].score - a.conv[k].score).slice(0, 5); }
  const b = blendWeights(rows, k), name = id => { const r = rows.find(x => x.market + ':' + x.code === id); return r ? r.name : id; };
  const ordered = Object.entries(b.w).sort((x, y) => y[1] - x[1]);
  $('#cbasket').innerHTML = `<div class="card"><h3>목표 비중 · ${st.name}</h3>
    <div class="small muted">${auto ? '선택한 종목이 없어 확신 상위 5종목으로 예시 계산' : rows.length + '종목 선택'} · 모드 ${{long_only: '롱 온리', long_short: '롱숏', dollar_neutral: '달러 중립'}[st.mode]}</div>
    ${b.flat ? `<div class="note">${b.flat}</div>` : ''}
    <div style="margin:8px 0">${ordered.map(([id, w]) => `<div class="brk" style="grid-template-columns:1fr 90px 52px"><span>${esc(name(id))}</span><span class="b"><i style="width:${Math.abs(w) / D.com.max_position * 100}%;background:${w >= 0 ? 'var(--up)' : 'var(--down)'}"></i></span><span class="num" style="text-align:right">${(w * 100).toFixed(1)}%</span></div>`).join('')}
      <div class="brk" style="grid-template-columns:1fr 90px 52px"><b>현금</b><span class="b"><i style="width:${Math.min(100, b.cash * 100)}%;background:var(--sub)"></i></span><b class="num" style="text-align:right">${(b.cash * 100).toFixed(1)}%</b></div></div>
    ${b.shorts > 0 ? `<div class="small muted">음수 = 숏(국내 개인은 '보유 시 매도·회피'로 해석) 합계 ${(b.shorts * 100).toFixed(1)}%</div>` : ''}
    ${b.clamps.length ? `<div class="note"><b>리스크 한도가 깎은 내역</b><br>${b.clamps.map(([id, a, c]) => `${esc(id.startsWith('업종 ') ? id : name(id))}: ${(a * 100).toFixed(1)}% → ${(c * 100).toFixed(0)}%`).join('<br>')}</div>` : ''}
    <div class="controls" style="margin-top:8px"><label class="small">투자원금 <input type="number" value="${CUI.cap}" style="width:130px" oninput="CUI.cap=+this.value;comBasket()"></label></div>
    <div class="small">${ordered.filter(([, w]) => w > 0).map(([id, w]) => { const r = rows.find(x => x.market + ':' + x.code === id); const amt = CUI.cap * w; return `${esc(name(id))} <b class="num">${Math.round(amt).toLocaleString()}</b>${r && r.market === 'KR' ? ` (≈${Math.floor(amt / r.price).toLocaleString()}주)` : ''}`; }).join('<br>')}</div>
    <div class="small dim" style="margin-top:8px">원 저장소 규칙: 기권 제외·중립은 투표 / 롱 온리 직원의 '팔자'는 비중만 낮추고 숏 근거는 아님 / 점수 합으로 정규화 후 종목당 ${(D.com.max_position * 100).toFixed(0)}% 상한 + 업종당 ${((D.com.sector_cap || 1) * 100).toFixed(0)}% 상한, 남는 몫은 현금.</div>
    ${CUI.basket.size ? `<button class="icon-btn" style="margin-top:8px" onclick="CUI.basket.clear();viewCommittee()">선택 초기화</button>` : ''}</div>`;
}
async function comDetail(mk, code) {
  const r = D.com.rows.find(x => x.market === mk && x.code === code);
  const j = await fetch(`data/committee/${mk}_${code}.json`).then(x => x.ok ? x.json() : null).catch(() => null);
  if (!r || !j) return;
  const A = j.agents, bulls = AG.filter(a => A[a].signal === 'bullish' && !A[a].abstained), bears = AG.filter(a => A[a].signal === 'bearish' && A[a].kind !== 'price');
  const card = a => { const x = A[a], m = D.com.agents[a]; return `<div class="card"><div style="display:flex;justify-content:space-between;gap:8px"><b>${m.name}</b><span><span class="tag ${sigCls(x.label)}">${x.label}</span> <b class="num">${x.confidence}</b>${x.source === 'LLM' ? ' <span class="tag">AI</span>' : ''}</span></div>
    <div class="small dim">${esc(m.role)} · 보유 ${m.horizon}${m.approach === 'long_short' ? ' · 숏 가능' : ''}</div>
    <ul class="clean small" style="margin-top:6px">${x.reasons.map(t => `<li>${esc(t)}</li>`).join('')}</ul>
    ${x.flips?.length ? `<div class="note small" style="margin:6px 0"><b>의견이 바뀌는 조건</b><br>${x.flips.map(esc).join('<br>')}</div>` : ''}
    <div>${(x.checks || []).map(c => `<span class="tag ${c.ok ? 'ok' : c.ok === false ? 'no' : ''}" style="${c.ok == null ? 'opacity:.4' : ''}">${c.ok ? '✓' : c.ok === false ? '✗' : '–'} ${esc(c.label)} <span class="dim">${esc(c.value)}</span></span>`).join('')}</div>
    ${x.rule ? `<div class="small dim" style="margin-top:6px">규칙 엔진 판단: ${x.rule.label} ${x.rule.confidence}</div>` : ''}</div>`; };
  const per = j.periods || [];
  const fp = (v, p) => v == null ? '-' : p ? (v * 100).toFixed(1) + '%' : (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(2));
  openModal(`<h3 style="font-size:18px">${esc(r.name)} <span class="muted small">${code} · ${mk}${r.sector ? ' · ' + esc(r.sector) : ''} · ${price(r.price, mk)} · PER ${f2(r.pe, 1)}${isNum(r.sec_per) ? ` (업종 ${f2(r.sec_per, 1)} · 보정 ${f2(r.pe_adj, 1)})` : ''} · PBR ${f2(r.pb, 2)}${isNum(r.sec_pbr) ? ` (업종 ${f2(r.sec_pbr, 2)})` : ''}</span></h3>
    <div class="plan">${Object.entries(D.com.strategies).map(([k, s]) => `<div><small>${s.name} 확신</small><b class="${cls(r.conv[k].conv)}">${sgn(r.conv[k].conv)}</b></div>`).join('')}<div><small>신규 진입</small><b>${vTag(r.verdict, 'entry')}</b></div><div><small>보유 중이라면</small><b>${vTag(r.verdict, 'hold')}</b></div>
      <div><small>사자 / 비쌈 / 팔자 / 기권</small><b>${r.n_bull} / ${r.n_price || 0} / ${r.n_bear} / ${r.n_abst || 0}</b></div></div>
    <div class="small muted" style="margin-bottom:6px">'비쌈' = 좋은 회사지만 지금 가격엔 새로 사지 않는다는 뜻 (보유 매도 사유 아님) · '팔자' = 이익·마진·부채 등 펀더멘털 훼손 · '기권' = 자료 부족(적자 아님)</div>
    ${f13Badges(j.f13 || r.f13)}
    ${r.split ? `<div class="grid g2" style="margin-bottom:12px"><div class="card" style="border-color:var(--up)"><h3>사자 쪽 근거</h3>${bulls.map(a => `<div class="small"><b>${D.com.agents[a].name}</b> (${A[a].confidence}) ${esc(A[a].reasons.join(' / '))}</div>`).join('<br>')}</div>
      <div class="card" style="border-color:var(--down)"><h3>팔자(펀더멘털) 쪽 근거</h3>${bears.map(a => `<div class="small"><b>${D.com.agents[a].name}</b> (${A[a].confidence}) ${esc(A[a].reasons.join(' / '))}</div>`).join('<br>')}</div></div>` : ''}
    <div class="grid g2">${AG.map(card).join('')}</div>
    <div class="section"><h2>재무 스냅샷</h2><span class="small muted">${mk === 'KR' ? (per[0]?.source === 'DART' ? 'DART 사업보고서 3개년 + 최신 분기보고서 TTM(직전 연간+올해 누적−전년 동기 누적) · 지배주주 기준 ROE·BPS · 부채=부채비율(총부채/자본)' : '네이버 기업실적(연간 확정치 + 최근 4분기 합산 TTM) · 부채=부채비율, 유동=당좌비율') : 'Yahoo 연간 재무제표 + 최근 4분기 합산 TTM (결산 직후 중복 시 TTM 생략) · EPS 행이 없으면 순이익÷희석주식수로 계산 · 성장률은 기간 간격 기준 연율'}</span></div>
    <div class="tablewrap"><table><thead><tr><th class="l">기간</th><th>매출성장</th><th>매출총이익률</th><th>영업이익률</th><th>순이익률</th><th>ROE</th><th>부채(배)</th><th>유동/당좌</th><th>EPS</th><th>BPS</th><th>FCF/주</th></tr></thead><tbody>
    ${per.map(p => `<tr><td class="l">${esc(p.period)}</td><td class="num ${cls(p.rev_growth)}">${fp(p.rev_growth, 1)}</td><td class="num">${fp(p.gross_margin, 1)}</td><td class="num">${fp(p.op_margin, 1)}</td><td class="num">${fp(p.net_margin, 1)}</td><td class="num">${fp(p.roe, 1)}</td><td class="num">${fp(p.de)}</td><td class="num">${fp(p.current_ratio)}</td><td class="num">${fp(p.eps)}${p.eps_est ? '<sup class="dim">추정</sup>' : ''}</td><td class="num">${fp(p.bvps)}</td><td class="num">${fp(p.fcfps)}</td></tr>`).join('')}</tbody></table></div>
    ${qtrTable(j.quarters, mk)}
    <div style="margin-top:10px;display:flex;gap:8px"><button class="icon-btn" onclick="closeModal();detail('trend','${mk}','${code}')">차트·추세 계획 보기 →</button><button class="icon-btn" onclick="printReport('${mk}','${code}')">🖨 PDF 리포트</button>${posInputs(mk)}</div>`);
}

function qtrTable(q, mk) {
  if (!q || !q.length) return `<div class="section"><h2>분기 실적</h2><span class="small muted">${mk === 'KR' ? 'DART 분기보고서 수집 중 (매 실행마다 일부 종목씩 채워집니다)' : '분기 재무 수집 중'}</span></div>`;
  const big = v => v == null ? '-' : mk === 'KR' ? (v / 1e8).toLocaleString(undefined, {maximumFractionDigits: 0}) : (v / 1e6).toLocaleString(undefined, {maximumFractionDigits: 0});
  const yy = v => v == null ? '<span class="dim">-</span>' : `<span class="${cls(v)}">${(v > 0 ? '+' : '') + (v * 100).toFixed(1)}%</span>`;
  return `<div class="section"><h2>분기 실적</h2><span class="small muted">${mk === 'KR' ? 'DART 분기·반기·사업보고서 누적값 차감 (4분기 = 연간 − 3분기 누적) · 단위 억원 · 지배주주 순이익' : 'Yahoo 분기 재무 · 단위 $백만'} · YoY = 전년 동기 대비</span></div>
    <div class="tablewrap"><table><thead><tr><th class="l">분기</th><th>매출</th><th>YoY</th><th>영업이익</th><th>YoY</th><th>영업이익률</th><th>순이익</th><th>EPS</th><th>EPS YoY</th></tr></thead><tbody>
    ${q.map(x => `<tr><td class="l">${esc(x.q)}</td><td class="num">${big(x.revenue)}</td><td class="num">${yy(x.revenue_yoy)}</td><td class="num">${big(x.op)}</td><td class="num">${yy(x.op_yoy)}</td>
      <td class="num">${x.op_margin == null ? '-' : (x.op_margin * 100).toFixed(1) + '%'}</td><td class="num">${big(x.ni)}</td><td class="num">${x.eps == null ? '-' : mk === 'KR' ? Math.round(x.eps).toLocaleString() : x.eps.toFixed(2)}</td><td class="num">${yy(x.eps_yoy)}</td></tr>`).join('')}</tbody></table></div>`;
}

/* ---------------- 위원회 모의매매 ---------------- */
let PAPER_SEL = null;
function paperBlock() {
  const P = D.paper;
  if (!P || !P.funds?.length) return `<div class="section"><h2>AI 위원회 모의매매</h2></div><div class="empty">아직 기록이 없습니다. LIVE 모드로 첫 실행되는 주부터 가상 펀드 6개(전략 3 × 국내·미국)가 매매를 시작합니다.</div>`;
  const R = P.rules, sel = PAPER_SEL || P.funds[0].id, f = P.funds.find(x => x.id === sel) || P.funds[0];
  const card = x => `<div class="card click ${x.id === f.id ? 'on' : ''}" style="${x.id === f.id ? 'border-color:var(--accent)' : ''}" onclick="PAPER_SEL='${x.id}';viewPaper()">
    <div style="display:flex;justify-content:space-between"><b>${x.strategy_name}</b><span class="small muted">${x.market === 'KR' ? '<span class="mk kr">KR</span> 국내' : '<span class="mk us">US</span> 미국'}</span></div>
    <div class="kpi ${cls(x.ret)}" style="font-size:22px">${pct(x.ret, 2)}</div>
    ${x.live ? `<div class="small">장중 ${x.live.slice(11)} <b class="${cls(x.ret_live)}">${pct(x.ret_live, 2)}</b> <span class="dim">(정기 실행 후 시세 반영)</span></div>` : ''}
    <div class="small muted">벤치(${x.market === 'KR' ? '코스피' : 'S&P500'}) <span class="${cls(x.bench_ret)}">${pct(x.bench_ret, 2)}</span> · MDD <span class="down">${pct(x.mdd, 1)}</span></div>
    <div class="small"><span class="tag ${x.status === '정상' ? '' : x.status === '정지' ? 's-매도' : 's-관심'}">${x.status}</span> 롱 ${(x.long_w * 100).toFixed(0)}%${x.short_w > 0 ? ` · 숏 ${(x.short_w * 100).toFixed(0)}%` : ''} · ${x.positions.length}종목 · 시작 ${x.start}</div></div>`;
  return `<div class="section"><h2>AI 위원회 모의매매</h2><span class="small muted">가짜 돈(국내 1억원 / 미국 $10만)으로 실제 종가에 체결 · 장부 ${P.ledger_n}건 <span class="tag ${P.ledger_ok ? 'ok' : 's-매도'}">${P.ledger_ok ? '해시 체인 무결성 OK' : '장부 변조 감지'}</span></span></div>
    <div class="note small">운용 규칙(12/10 개정): <b>${R.rebal_days ? '2주 1회' : '주 1회'} 리밸런싱</b> · 확신 상위 ${R.basket}종목 편입, 보유 종목은 <b>${R.buffer || R.basket}위 안이면 유지</b> · 목표 비중과 <b>±${((R.band || 0) * 100).toFixed(0)}%p</b> 안이면 수량 조정 안 함 · 같은 회사(우선주·클래스주)는 한 종목만 · 종목당 ${(R.max_position * 100).toFixed(0)}% 상한 · 고점 대비 −${(R.halve_dd * 100).toFixed(0)}% 절반 운용, −${(R.stop_dd * 100).toFixed(0)}% 전액 현금 후 정지 → ${R.resume_days || 28}일 뒤 지수가 정지 당시보다 높으면 절반으로 재진입 · 체결 ±${R.spread_bps}bp · 국내 수수료 ${(R.kr_commission * 100).toFixed(3)}% + 매도세 ${(R.kr_sell_tax * 100).toFixed(2)}% · 국내는 공매도 대신 롱 온리. 과거 성과는 미래 수익을 보장하지 않습니다.</div>
    ${(D.alerts?.recent || []).length ? `<div class="card" style="margin-bottom:12px"><h3>최근 알림 <span class="small muted">메일 설정 시 같은 내용이 발송됩니다</span></h3>
      ${D.alerts.recent.slice(0, 8).map(a => `<details style="margin:4px 0"><summary class="small"><span class="tag ${a.level === 'warn' ? 's-관심' : ''}">${a.ts}</span> ${esc(a.title)}</summary><div class="small muted" style="padding:4px 0 4px 16px">${a.lines.map(esc).join('<br>')}</div></details>`).join('')}</div>` : ''}
    <div class="grid g3">${P.funds.map(card).join('')}</div>
    ${(P.archive || []).length ? `<div class="small muted" style="margin-top:6px">이전 규칙(v1) 기록 — 12/10 규칙 개정으로 원금에서 재시작: ${P.archive.map(a => `${esc(a.id.replace(/_v\d+$/, '').replace('deep_value', '딥밸류').replace('fundamental_ls', '롱숏').replace('inflections', '인플렉션'))} ${a.start}~${a.end} <span class="${cls(a.ret)}">${pct(a.ret, 1)}</span>`).join(' · ')}</div>` : ''}
    ${stratOverview(f)}
    ${paperHoldings(f)}
    <div class="card" style="margin-top:12px"><h3>${f.strategy_name} · ${f.market} 수익 곡선 <span class="small muted">NAV ${price(f.nav, f.market)}${f.live ? ` · 장중 ${price(f.nav_live, f.market)} (${f.live.slice(11)})` : ''} · 마지막 리밸런싱 ${f.last_rebal_week || '-'}</span></h3>
      <div class="legend"><span><i style="background:#7c9cff"></i>펀드 NAV</span><span><i style="background:#8b94a7"></i>벤치마크(같은 원금)</span></div><div id="pchart" class="chart sm"></div></div>
    <div class="grid g2" style="margin-top:12px"><div class="card"><h3>연도별 · 누적 수익률 <span class="small muted">시작 원금 ${f.market === 'KR' ? '1억원' : '$10만'} 대비</span></h3>
      <div class="tablewrap"><table><thead><tr><th class="l">연도</th><th>연 수익률</th><th>누적</th><th>${f.market === 'KR' ? '코스피' : 'S&P500'}</th><th>누적</th><th>초과(연)</th></tr></thead><tbody>
      ${(f.yearly || []).map(y => `<tr><td class="l">${y.year}</td><td class="num ${cls(y.ret)}">${pct(y.ret, 1)}</td><td class="num ${cls(y.cum)}"><b>${pct(y.cum, 1)}</b></td><td class="num ${cls(y.bench)}">${pct(y.bench, 1)}</td><td class="num ${cls(y.bench_cum)}">${pct(y.bench_cum, 1)}</td><td class="num ${cls(y.ret - y.bench)}">${pct(y.ret - y.bench, 1)}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">기록 없음</td></tr>'}</tbody></table></div></div>
      <div class="card"><h3>마지막 리밸런싱 근거 <span class="small muted">${esc(f.last_why?.ts || '-')} · ${esc(f.last_why?.reason || '')}</span></h3>
      ${Object.keys(f.last_why?.acts || {}).length ? `<div class="tablewrap" style="max-height:340px;overflow:auto"><table><thead><tr><th class="l">종목</th><th>동작</th><th>비중</th><th class="l">근거 (순위 · 직원 의견)</th></tr></thead><tbody>
      ${Object.entries(f.last_why.acts).sort((a, b) => Math.abs(b[1].w) - Math.abs(a[1].w)).map(([t, a]) => `<tr><td class="l"><b>${esc((f.last_why.names || {})[t] || t)}</b> <span class="dim small">${esc(t)}</span></td><td><span class="tag ${a.act === '신규' || a.act === '증액' ? 'ok' : a.act === '편출' || a.act === '감액' ? 's-매도' : ''}">${a.act}</span></td><td class="num">${(a.w0 * 100).toFixed(1)}→${(a.w * 100).toFixed(1)}%</td><td class="l small" style="white-space:normal;min-width:280px">${esc(a.why || '')}</td></tr>`).join('')}</tbody></table></div>` : '<div class="muted small">다음 리밸런싱부터 종목별 근거가 기록됩니다.</div>'}</div></div>
    <div><div class="card" style="margin-top:12px"><h3>장부 (최근)</h3><div class="tablewrap" style="max-height:340px;overflow:auto"><table><thead><tr><th class="l">일자</th><th class="l">내용</th><th>수량</th><th>체결가</th><th>비용</th></tr></thead><tbody>
      ${P.recent.filter(r => r.fund === f.id).slice(0, 60).map(r => r.type === 'reset' ? `<tr><td class="l">${r.ts}</td><td class="l" colspan="4"><b style="color:var(--warn)">${esc(r.note)}</b></td></tr>` : r.type === 'rebalance' ? `<tr><td class="l">${r.ts}</td><td class="l" colspan="4"><b>${esc(r.note)}</b>${r.why ? `<details><summary class="small muted">종목별 근거 ${Object.keys(r.why).length}건</summary><div class="small muted">${Object.entries(r.why).map(([t, w]) => `${esc(t)}: ${esc(w)}`).join('<br>')}</div></details>` : ''}</td></tr>`
        : `<tr><td class="l">${r.ts}</td><td class="l">${r.qty > 0 ? '매수' : '매도'} ${esc((f.positions.find(p => p.code === r.ticker) || (f.closed || []).find(p => p.code === r.ticker) || {}).name || r.ticker)}</td><td class="num ${r.qty > 0 ? 'up' : 'down'}">${r.qty.toLocaleString()}</td><td class="num">${price(r.price, f.market)}</td><td class="num">${price(r.cost, f.market)}</td></tr>`).join('')}</tbody></table></div>
        <div class="small dim" style="margin-top:6px">각 기록은 직전 기록의 해시를 포함해 저장되므로, 과거 체결을 고치면 무결성 검사에서 드러납니다.</div></div></div>`;
}
// 현재 보유 — 매수/공매도로 나눠 매입가·현재가·수익률 (미국은 30분 시세가 있으면 그 가격으로)
function paperHoldings(f) {
  const mk = f.market, money = v => !isNum(v) ? '-' : (v > 0 ? '+' : v < 0 ? '-' : '') + price(Math.abs(v), mk);
  if (!f.positions.length) return `<div class="card" style="margin-top:12px"><h3>현재 보유</h3><div class="muted small">보유 없음 (전액 현금)</div></div>`;
  const rows = f.positions.map(p => {
    const now = isNum(p.price_live) ? p.price_live : p.price, ok = isNum(p.avg) && isNum(now);
    return {...p, now, val: now * p.shares, pl: ok ? (now - p.avg) * p.shares : null, r: ok ? (now / p.avg - 1) * (p.shares < 0 ? -1 : 1) : null};
  });
  const table = (list, short) => {
    if (!list.length) return '';
    const known = list.filter(p => isNum(p.pl)), pl = known.reduce((s, p) => s + p.pl, 0), cost = known.reduce((s, p) => s + Math.abs(p.avg * p.shares), 0);
    return `<div style="margin-top:10px"><b><span class="tag ${short ? 's-매도' : 'ok'}">${short ? '공매도' : '매수'}</span> ${list.length}종목</b>
      ${cost ? `<span class="small muted">평가손익 <b class="${cls(pl)}">${money(pl)} (${pct(pl / cost, 1)})</b></span>` : ''}</div>
      <div class="tablewrap"><table class="phold"><thead><tr><th class="l">종목</th><th>수익률</th><th>${short ? '매도가' : '매입가'}</th><th>현재가</th><th>평가손익</th><th>수량</th><th>평가액</th><th>비중</th><th>${short ? '매도일' : '매입일'}</th></tr></thead><tbody>
      ${list.map(p => `<tr onclick="comDetail('${mk}','${p.code}')"><td class="l name"><b>${esc(p.name)}</b><small>${p.code}</small></td><td class="num ${cls(p.r)}"><b>${pct(p.r, 1)}</b></td><td class="num">${price(p.avg, mk)}</td><td class="num">${price(p.now, mk)}</td><td class="num ${cls(p.pl)}">${money(p.pl)}</td><td class="num">${Math.abs(p.shares).toLocaleString()}</td><td class="num">${price(Math.abs(p.val), mk)}</td><td class="num">${(Math.abs(p.weight) * 100).toFixed(1)}%</td><td class="num small muted">${p.since ? p.since.slice(5).replace('-', '/') : '-'}</td></tr>`).join('')}</tbody></table></div>`;
  };
  const S = rows.filter(p => p.shares < 0);
  return `<div class="card" style="margin-top:12px"><h3>현재 보유 <span class="small muted">${f.strategy_name} · ${mk === 'KR' ? '국내' : '미국'}${f.live ? ` · 시세 ${f.live.slice(11)}` : ''}</span></h3>
    ${table(rows.filter(p => p.shares > 0), false)}${table(S, true)}
    <div class="small dim" style="margin-top:6px">매입가는 장부 체결가의 평균(수수료·세금·배당 제외)입니다.${S.length ? ' 공매도는 판 가격보다 주가가 내리면 수익(+)입니다.' : ''}</div></div>`;
}
// 매매방식 개요 — 규칙은 scripts/strategies(committee·selection), scripts/paper.py 와 같은 내용
const STRAT_INFO = {
  deep_value: {one: '버는 돈과 가진 자산에 비해 주가가 싼 우량주를 사서 기다리는 방식',
    who: '그레이엄(2배 반영) · 버핏 · 멍거',
    buy: ['이익과 순자산 대비 싼지 먼저 거름: 국내 PER 15배 이하이고 PER×PBR 22.5 이하, 미국 PER 20배 이하이고 PER×PBR 40 이하', '적자·자본잠식 기업 제외', '남은 종목 중 확신 상위 10종목 매수'],
    sell: ['점수가 20위 밖으로 밀리거나 의견이 바뀔 때', '주가가 올라 더 이상 싸지 않을 때(가치 조건 미달)'],
    short: '공매도 없음', good: '금리가 높거나 실적 대비 주가가 중요해지는 장', bad: '성장주·테마가 이끄는 장, 싼 이유가 있는 종목에 오래 묶일 때'},
  fundamental_ls: {one: '좋은 기업은 사고 나빠지는 기업은 공매도해, 시장 방향보다 종목 차이로 버는 방식',
    who: '버핏 · 멍거 · 그레이엄 · 린치 · 드러켄밀러 (동일 비중)',
    buy: ['5명 의견을 같은 비중으로 합쳐 상위 10종목 매수'],
    sell: ['점수가 20위 밖으로 밀리거나 의견이 바뀔 때'],
    short: '미국만. 드러켄밀러의 매도 의견이 있는 하위 10종목을 매수와 같은 금액으로 공매도. 국내는 공매도를 하지 않아 절반 가까이 현금',
    good: '종목 간 차이가 크게 벌어지는 장, 횡보장', bad: '모든 종목이 함께 급등하는 장(공매도 손실)'},
  inflections: {one: '실적이 막 좋아지기 시작했거나 꺾이기 시작한 변곡점을 먼저 잡는 방식',
    who: '드러켄밀러 · 린치 (동일 비중)',
    buy: ['매출 성장·영업이익률·EPS 증가율이 빨라지는지 확인', '성장 대비 싼 종목(PEG)을 더해 상위 10종목 매수'],
    sell: ['성장이 느려져 점수가 20위 밖으로 밀리거나 의견이 바뀔 때'],
    short: '미국만. 실적이 꺾이는 하위 10종목. 국내는 공매도분만큼 현금',
    good: '실적 개선 업종이 뚜렷한 장', bad: '실적 기대가 이미 주가에 반영됐거나, 금리·환율로 흔들리는 장'}};
function stratOverview(f) {
  const s = STRAT_INFO[f.strategy], R = D.paper.rules; if (!s) return '';
  const row = (t, v) => `<div class="ovr"><b>${t}</b><div>${Array.isArray(v) ? v.map(x => `<div>· ${x}</div>`).join('') : v}</div></div>`;
  return `<div class="card ov" style="margin-top:12px"><h3>${esc(f.strategy_name)} — 어떤 매매인가</h3><p>${s.one}</p>
    ${row('판단하는 사람', s.who)}${row('사는 기준', s.buy)}${row('파는 기준', [...s.sell, `펀드가 고점 대비 ${(R.halve_dd * 100).toFixed(0)}% 빠지면 절반으로, ${(R.stop_dd * 100).toFixed(0)}% 빠지면 전부 매도`])}${row('공매도', s.short)}
    ${row('매매 주기', `2주에 한 번 점검 · 한 종목 최대 ${(R.max_position * 100).toFixed(0)}% · 한 업종 최대 ${((R.sector_cap || 0.4) * 100).toFixed(0)}%`)}${row('유리한 장', s.good + ' <span class="dim">(Claude의 의견)</span>')}${row('불리한 장', s.bad + ' <span class="dim">(Claude의 의견)</span>')}</div>`;
}
/* ---------------- 매매 복기: 실현손익 · 승률 · 산 이유/판 이유 ---------------- */
let REV = {f: 'ALL', open: null};
const mny = (v, mk) => !isNum(v) ? '-' : (v > 0 ? '+' : v < 0 ? '-' : '') + price(Math.abs(v), mk);
function viewReview() {
  const P = D.paper, F = P?.funds || [];
  if (!F.length || !F[0].review) return $('#app').innerHTML = '<h2>매매 복기</h2><div class="empty">다음 정기 실행부터 표시됩니다.</div>';
  const fn = f => `${esc(f.strategy_name)} <span class="mk ${f.market.toLowerCase()}">${f.market}</span>`, wr = (w, n) => n ? Math.round(w / n * 100) + '%' : '-';
  const upl = f => f.positions.reduce((a, p) => a + (isNum(p.avg) ? ((isNum(p.price_live) ? p.price_live : p.price) - p.avg) * p.shares : 0), 0);
  const sel = F.filter(f => REV.f === 'ALL' || f.id === REV.f);
  const C = sel.flatMap(f => f.closed.map(c => ({...c, f}))).sort((a, b) => b.date.localeCompare(a.date) || Math.abs(b.ret) - Math.abs(a.ret));
  const nAll = F.reduce((a, f) => a + f.review.n, 0), wAll = F.reduce((a, f) => a + f.review.win, 0);
  const O = sel.flatMap(f => f.positions.filter(p => isNum(p.avg)).map(p => { const now = isNum(p.price_live) ? p.price_live : p.price; return {...p, f, side: p.shares < 0 ? 'short' : 'long', in: p.avg, out: now, ret: (now / p.avg - 1) * (p.shares < 0 ? -1 : 1), hold: true}; }));
  const seen = new Set(), uniq = l => l.filter(x => { const k = x.f.market + x.code + x.side; if (seen.has(k)) return false; seen.add(k); return true; });
  const all = [...C, ...O].sort((a, b) => b.ret - a.ret), best = uniq(all.filter(x => x.ret > 0)).slice(0, 3), worst = uniq(all.filter(x => x.ret < 0).reverse()).slice(0, 3);
  const why = t => esc(String(t || '').replace(/ · (?=(버핏|멍거|그레이엄|린치|드러켄밀러) (사자|팔자|중립|비쌈))/g, '\n')).split('\n').map(x => `<div>${x}</div>`).join('') || '<div class="dim">기록 없음</div>';
  const sd = c => c.side === 'short' ? '<span class="tag s-매도">공매도</span>' : '<span class="tag ok">매수</span>';
  const note = x => `<details class="rv"><summary><b>${esc(x.name)}</b> <b class="${cls(x.ret)}">${pct(x.ret, 1)}</b><br><span class="small">${sd(x)} ${fn(x.f)} · ${x.hold ? '보유 중' : '청산'} · ${price(x.in, x.f.market)} → ${price(x.out, x.f.market)}</span></summary><div class="why"><b>${x.side === 'short' ? '공매도한 이유' : '산 이유'}</b>${why(x.why_in)}${x.hold ? '' : `<b>${x.side === 'short' ? '되산 이유' : '판 이유'}</b>${why(x.why_out)}`}</div></details>`;
  const rows = C.map((c, i) => { const k = c.f.id + c.code + c.date, op = REV.open === k, mk = c.f.market;
    return `<tr onclick="REV.open=${op ? 'null' : `'${k}'`};viewReview()"><td class="l name"><b>${esc(c.name)}</b><small>${c.date.slice(5).replace('-', '/')} · ${c.full ? '전량' : '일부'}</small></td><td class="num ${cls(c.ret)}"><b>${pct(c.ret, 1)}</b></td><td class="num hm">${price(c.in, mk)}</td><td class="num hm">${price(c.out, mk)}</td><td class="num ${cls(c.pnl)}">${mny(c.pnl, mk)}</td><td class="num hm">${c.days}일</td><td class="num">${isNum(c.now) ? pct(c.now / c.out - 1, 1) : '-'}</td><td class="hm">${sd(c)}</td><td class="l small hm">${fn(c.f)}</td></tr>
      ${op ? `<tr class="whyr"><td class="l" colspan="9"><div class="why"><div>${sd(c)} ${fn(c.f)} · ${price(c.in, mk)} → ${price(c.out, mk)} · ${c.days}일 보유</div><b>${c.side === 'short' ? '공매도한 이유' : '산 이유'}</b>${why(c.why_in)}<b>${c.side === 'short' ? '되산 이유' : '판 이유'}</b>${why(c.why_out)}</div></td></tr>` : ''}`; }).join('');
  $('#app').innerHTML = `<div class="rvw"><h2>매매 복기</h2>
    <p>청산 ${nAll}건 중 ${wAll}건 이익, 승률 <b>${wr(wAll, nAll)}</b>${nAll < 30 ? ' <span class="muted">· 30건 미만이라 아직 방식의 우열을 판단하기 이릅니다</span>' : ''}</p>
    <div class="card"><h3>매매방식별 성적</h3><div class="tablewrap"><table><thead><tr><th class="l">매매방식</th><th>승률</th><th>실현손익</th><th>평가손익</th><th class="hm">청산</th><th class="hm">평균 이익</th><th class="hm">평균 손실</th><th class="hm">평균 보유</th></tr></thead><tbody>
      ${F.map(f => { const r = f.review; return `<tr onclick="REV.f=REV.f==='${f.id}'?'ALL':'${f.id}';viewReview()" class="${REV.f === f.id ? 'onr' : ''}"><td class="l"><b>${fn(f)}</b></td><td class="num"><b>${wr(r.win, r.n)}</b></td><td class="num ${cls(r.pnl)}">${mny(r.pnl, f.market)}</td><td class="num ${cls(upl(f))}">${mny(upl(f), f.market)}</td><td class="num hm">${r.n}건</td><td class="num hm ${cls(r.avg_win)}">${pct(r.avg_win, 1)}</td><td class="num hm ${cls(r.avg_loss)}">${pct(r.avg_loss, 1)}</td><td class="num hm">${isNum(r.days) ? r.days.toFixed(0) + '일' : '-'}</td></tr>`; }).join('')}</tbody></table></div>
      <div class="small dim" style="margin-top:6px">행을 누르면 그 방식만 봅니다. 실현손익은 수수료·세금을 뺀 값, 평가손익은 보유 종목 기준. 일부 매도도 1건으로 셉니다.</div></div>
    <div class="controls" style="margin-top:14px"><select onchange="REV.f=this.value;viewReview()"><option value="ALL">전체 매매방식</option>${F.map(f => `<option value="${f.id}" ${REV.f === f.id ? 'selected' : ''}>${esc(f.strategy_name)} ${f.market === 'KR' ? '국내' : '미국'}</option>`).join('')}</select></div>
    <div class="grid g2"><div class="card"><h3>잘된 매매</h3>${best.map(note).join('') || '<div class="muted">없음</div>'}</div><div class="card"><h3>안된 매매</h3>${worst.map(note).join('') || '<div class="muted">없음</div>'}</div></div>
    <div class="card" style="margin-top:12px"><h3>청산한 매매 ${C.length}건</h3>${C.length ? `<div class="tablewrap"><table><thead><tr><th class="l">종목</th><th>수익률</th><th class="hm">진입가</th><th class="hm">청산가</th><th>실현손익</th><th class="hm">보유</th><th>청산 후<br>주가</th><th class="hm">구분</th><th class="l hm">매매방식</th></tr></thead><tbody>${rows}</tbody></table></div><div class="small dim" style="margin-top:6px">행을 누르면 사고판 이유가 나옵니다. '청산 후 주가'는 청산가에서 지금까지의 변화로, 너무 일찍 팔았는지 보는 칸입니다. 12/10 규칙 개정 뒤 매매만 셉니다.</div>` : '<div class="muted">아직 청산한 매매가 없습니다.</div>'}</div></div>`;
}
function drawPaperChart() {
  const P = D.paper; if (!P || !P.funds?.length || !$('#pchart')) return;
  const f = P.funds.find(x => x.id === (PAPER_SEL || P.funds[0].id)) || P.funds[0];
  const ch = LightweightCharts.createChart($('#pchart'), {...chartTheme(), localization: {priceFormatter: v => price(v, f.market)}});
  ch.addLineSeries({color: '#7c9cff', lineWidth: 2}).setData(f.history.map(h => ({time: h.d, value: h.nav})));
  const b = f.history.filter(h => h.bench != null);
  if (b.length) ch.addLineSeries({color: '#8b94a7', lineWidth: 1, lineStyle: 2}).setData(b.map(h => ({time: h.d, value: h.bench})));
  ch.timeScale().fitContent();
}

/* ---------------- 내 종목 점검 ---------------- */
let MYLIST = '';
try { MYLIST = localStorage.qdMyList || ''; } catch (e) {}
const SIG_L = {B: '사자', S: '팔자', N: '중립', A: '기권', P: '비쌈'};
function matchStocks(text) {
  const toks = text.split(/[,\n;/]+|\s{2,}/).map(s => s.trim()).filter(Boolean);
  const rows = D.com.rows, found = [], miss = [];
  for (const t of toks) {
    const u = t.toUpperCase().replace(/\s/g, '');
    let r = rows.find(x => x.code.toUpperCase() === u) || rows.find(x => x.name.replace(/\s/g, '').toUpperCase() === u)
      || rows.find(x => x.name.replace(/\s/g, '').toUpperCase().includes(u));
    if (!r && /^\d{1,6}$/.test(u)) r = rows.find(x => x.code === u.padStart(6, '0'));
    if (r) { if (!found.includes(r)) found.push(r); } else miss.push(t);
  }
  return {found, miss};
}
function myBlock() {
  return `<div class="card" style="margin-bottom:14px"><h3>내 종목 점검 <span class="small muted">종목명·종목코드·티커를 쉼표로 적으면 5명의 판단을 바로 보여줍니다 (이 브라우저에 기억)</span></h3>
    <div class="controls"><input id="mylist" style="flex:1;min-width:260px" placeholder="예: 삼성전자, 000660, AAPL, LS ELECTRIC" value="${esc(MYLIST)}">
    <button class="icon-btn" onclick="saveMy()">점검</button></div><div id="myres"></div></div>`;
}
function saveMy() { MYLIST = $('#mylist').value; try { localStorage.qdMyList = MYLIST; } catch (e) {} renderMy(); }
function renderMy() {
  const el = $('#myres'); if (!el) return;
  if (!MYLIST.trim()) return el.innerHTML = '';
  const {found, miss} = matchStocks(MYLIST), prev = D.comPrev?.signals || {}, k = CUI.strat;
  const rows = found.map(r => {
    const now = AG.map(a => r.agents[a].ab ? 'A' : ({사자: 'B', 팔자: 'S', 중립: 'N', 비쌈: 'P'})[r.agents[a].l]).join('');
    const pv = prev[r.market + ':' + r.code];
    return {r, now, pv, changed: pv && pv !== now};
  }).sort((a, b) => (b.changed - a.changed));
  el.innerHTML = `${miss.length ? `<div class="small muted">찾지 못함: ${miss.map(esc).join(', ')} — 대시보드 유니버스(코스피200·코스닥150·S&P500·나스닥100) 밖이거나 이름이 다릅니다</div>` : ''}
    ${rows.length ? `<div class="tablewrap" style="margin-top:8px"><table><thead><tr><th class="l">종목</th><th>현재가</th>${AG.map(a => `<th class="l">${D.com.agents[a].name.split(' ').pop()}</th>`).join('')}<th>${D.com.strategies[k].name} 확신</th><th class="l">지난주(${esc(D.comPrev?.week || '-')}) 대비</th></tr></thead><tbody>
    ${rows.map(({r, now, pv, changed}) => `<tr onclick="comDetail('${r.market}','${r.code}')" style="${changed ? 'background:color-mix(in srgb,var(--warn) 10%,transparent)' : ''}">
      <td class="l name" style="${changed ? 'background:color-mix(in srgb,var(--warn) 10%,var(--panel))' : ''}"><b>${esc(r.name)}</b><small>${r.code} · ${r.market}</small></td><td class="num">${price(r.price, r.market)}</td>
      ${AG.map(a => `<td class="l">${agBadge(r.agents[a])}</td>`).join('')}<td class="num ${cls(r.conv[k].conv)}"><b>${sgn(r.conv[k].conv)}</b></td>
      <td class="l small">${!pv ? '<span class="dim">기록 없음</span>' : changed ? AG.map((a, i) => pv[i] !== now[i] ? `<b style="color:var(--warn)">${D.com.agents[a].name.split(' ').pop()} ${SIG_L[pv[i]]}→${SIG_L[now[i]]}</b>` : '').filter(Boolean).join('<br>') : '<span class="dim">변화 없음</span>'}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
}

/* ---------------- 국내 백테스트 ---------------- */
let BT_SEL = 'deep_value';
function btBlock() {
  const B = D.bt;
  if (!B) return `<div class="section"><h2>국내 백테스트 · DART 과거공시</h2></div><div class="empty">DART_API_KEY 설정 후 첫 실행 주에 생성됩니다. 과거공시는 실행당 80종목씩 모으므로 전 종목 반영까지 며칠 걸립니다.</div>`;
  const S = B.strategies, s = S[BT_SEL] || Object.values(S)[0], R = B.rules;
  const card = ([k, v]) => `<div class="card click" style="${k === BT_SEL ? 'border-color:var(--accent)' : ''}" onclick="BT_SEL='${k}';viewVerify()"><b>${v.name}</b>
    <div class="kpi ${cls(v.stats.total)}" style="font-size:22px">${pct(v.stats.total, 1)}</div>
    <div class="small muted">연 ${pct(v.stats.cagr, 1)} · 샤프 ${f2(v.stats.sharpe, 2)} · MDD <span class="down">${pct(v.stats.mdd, 1)}</span></div>
    <div class="small muted">코스피 ${pct(v.stats.bench_total, 1)} (MDD ${pct(v.stats.bench_mdd, 1)}) · 연회전 ${f2(v.stats.turnover, 1)}배${v.stats.stopped_on ? ` · <span class="down">${v.stats.stopped_on} 정지</span>` : ''}</div>
    <div class="small">매매 <b>${(v.stats.trades ?? 0).toLocaleString()}건</b>${v.stats_legacy ? ` <span class="dim">(기존 규칙 ${v.stats_legacy.trades.toLocaleString()}건 · ${pct(v.stats_legacy.total, 1)})</span>` : ''}${v.stats.n_resume ? ` · 재진입 ${v.stats.n_resume}회` : ''}</div>
    ${v.stats_base ? `<div class="small dim">기본 가중치였다면 ${pct(v.stats_base.total, 1)} (MDD ${pct(v.stats_base.mdd, 1)})</div>` : ''}</div>`;
  const sc = B.scorecard || {};
  return `<div class="section"><h2>국내 백테스트 · DART 과거공시 (시점 기준)</h2><span class="small muted">${B.start} ~ ${B.end} · ${B.universe_n}종목 · ${R.rebal_days ? '2주' : '주간'} 리밸런싱 ${s.stats.n_rebal}회 · 생성 ${B.generated}</span></div>
    <div class="note small">각 리밸런싱 날짜에 <b>그날까지 접수된</b> 사업·분기보고서만으로 5명이 판단합니다(미래 정보 차단). 운용 규칙은 모의매매와 같습니다(${R.rebal_days ? '2주 1회' : '주 1회'} · 상위 ${R.basket}종목 편입·${R.buffer || R.basket}위 안 유지 · 허용 오차 ±${((R.band || 0) * 100).toFixed(0)}%p · 같은 회사 1종목 · 정지 후 ${R.resume_days || 28}일 뒤 지수 회복 시 절반 재진입 · 종목당 ${(R.max_position * 100).toFixed(0)}% · −${(R.halve_dd * 100).toFixed(0)}% 절반 · −${(R.stop_dd * 100).toFixed(0)}% 정지 · 수수료 ${(R.commission * 100).toFixed(3)}% + 매도세 ${(R.sell_tax * 100).toFixed(2)}% · ±${R.spread_bps}bp, 롱 온리).
      <br><b>주의:</b> 유니버스가 '현재' 시총 상위 종목이라 생존자 편향으로 성과가 실제보다 좋게 나올 수 있고, 정정공시 이전 원본 수치는 반영하지 못합니다. 과거 성과는 미래 수익을 보장하지 않습니다.</div>
    <div class="grid g3">${Object.entries(S).map(card).join('')}</div>
    <div class="grid g2" style="margin-top:12px;align-items:stretch"><div class="card"><h3>${s.name} 누적 수익 (1억원 기준)</h3><div class="legend"><span><i style="background:#20d3c2"></i>점수표 가중치</span><span><i style="background:#f5b021"></i>기본 가중치</span><span><i style="background:#8b94a7"></i>코스피(같은 원금)</span></div><div id="btchart" class="chart sm"></div>
      <h3 style="margin-top:12px">마지막 보유</h3><div class="small">${s.holdings.map(h => `${esc(h.name)} ${(h.weight * 100).toFixed(1)}%`).join(' · ') || '없음'}</div></div>
      <div class="card"><h3>연도별 · 누적 수익률 <span class="small muted">누적 = 시작 원금 1억원 대비</span></h3><div class="tablewrap"><table><thead><tr><th class="l">연도</th><th>연 수익률</th><th>누적</th>${s.yearly[0]?.ret_legacy != null ? '<th>기존 규칙</th><th>누적</th>' : '<th>기본 가중</th>'}<th>코스피</th><th>누적</th><th>초과(연)</th></tr></thead><tbody>
      ${s.yearly.map(y => `<tr><td class="l">${y.year}</td><td class="num ${cls(y.ret)}">${pct(y.ret, 1)}</td><td class="num ${cls(y.cum)}"><b>${y.cum == null ? '-' : pct(y.cum, 1)}</b></td>${y.ret_legacy != null ? `<td class="num ${cls(y.ret_legacy)}">${pct(y.ret_legacy, 1)}</td><td class="num ${cls(y.cum_legacy)}">${pct(y.cum_legacy, 1)}</td>` : `<td class="num ${cls(y.ret_base)}">${pct(y.ret_base, 1)}</td>`}<td class="num ${cls(y.bench)}">${pct(y.bench, 1)}</td><td class="num ${cls(y.bench_cum)}">${y.bench_cum == null ? '-' : pct(y.bench_cum, 1)}</td><td class="num ${cls(y.ret - y.bench)}">${pct(y.ret - y.bench, 1)}</td></tr>`).join('')}</tbody></table></div>
      <div class="small dim" style="margin-top:4px">연 수익률 = 전년 말 평가금액 대비 그해 말. 원금을 해마다 1억으로 되돌리지 않고 계속 굴린 결과입니다.</div></div></div>
      <div class="card" style="margin-top:12px"><h3>직원별 성적표 <span class="small muted">판단 후 보유기간 코스피 대비 초과수익</span></h3><div class="tablewrap"><table><thead><tr><th class="l">직원</th><th>기간</th><th>사자 횟수</th><th>사자 후 초과</th><th>사자 적중</th><th>팔자 횟수</th><th>팔자 후 초과</th><th>팔자 적중</th><th>IC</th><th>IC t값</th><th>채점일</th><th>가중치 배수</th></tr></thead><tbody>
      ${Object.values(sc).map(a => `<tr><td class="l">${a.name}</td><td class="num">${a.horizon === 252 ? '1년' : '6개월'}</td><td class="num">${a.bull_n}</td><td class="num ${cls(a.bull_avg)}">${pct(a.bull_avg, 1)}</td><td class="num">${a.bull_hit == null ? '-' : (a.bull_hit * 100).toFixed(0) + '%'}</td>
        <td class="num">${a.bear_n}</td><td class="num ${cls(a.bear_avg)}">${pct(a.bear_avg, 1)}</td><td class="num">${a.bear_hit == null ? '-' : (a.bear_hit * 100).toFixed(0) + '%'}</td><td class="num">${f2(a.ic, 2)}</td><td class="num">${f2(a.ic_t, 1)}</td><td class="num">${a.n_dates ?? '-'}</td><td class="num"><b style="color:${(a.mult ?? 1) > 1 ? 'var(--good)' : (a.mult ?? 1) < 1 ? 'var(--bad)' : 'var(--sub)'}">×${f2(a.mult ?? 1, 2)}</b></td></tr>`).join('')}</tbody></table></div>
      <div class="small dim" style="margin-top:6px">월 1회 표본. 적중 = 사자 후 초과수익 &gt; 0, 팔자 후 초과수익 &lt; 0. IC = 판단 날짜마다 확신(부호 포함)과 이후 수익률의 순위상관, t값 = IC 평균 ÷ 표준편차 × √날짜수. 가중치 배수 = clip(1 + ${B.alloc?.slope ?? 0.15} × t, ${B.alloc?.floor ?? 0.6}, ${B.alloc?.cap ?? 1.5}) — 채점일 ${B.alloc?.min_evidence ?? 20}개 미만이면 ×1. 백테스트 안에서는 각 시점까지 채점이 끝난 판단만 사용. 마지막 1년(드러켄밀러 6개월) 판단은 아직 채점 불가.</div></div>`;
}
function drawBtChart() {
  const B = D.bt; if (!B || !$('#btchart')) return;
  const s = B.strategies[BT_SEL] || Object.values(B.strategies)[0];
  const ch = LightweightCharts.createChart($('#btchart'), {...chartTheme(), localization: {priceFormatter: v => Math.round(v).toLocaleString('ko-KR')}});
  ch.addLineSeries({color: '#20d3c2', lineWidth: 2}).setData(s.nav.map(([t, v]) => ({time: t, value: v})));
  if (s.nav_base) ch.addLineSeries({color: '#f5b021', lineWidth: 1}).setData(s.nav_base.map(([t, v]) => ({time: t, value: v})));
  ch.addLineSeries({color: '#8b94a7', lineWidth: 1, lineStyle: 2}).setData(s.bench.map(([t, v]) => ({time: t, value: v})));
  ch.timeScale().fitContent();
}

/* ---------------- 상담용 1장 리포트 (PDF 저장) ---------------- */
function posInputs(mk) {
  let cap = ''; try { cap = localStorage.qdCap || ''; } catch (e) {}
  return `<span class="small muted" style="display:inline-flex;gap:6px;align-items:center;margin-left:6px;flex-wrap:wrap">매입 <input id="rp_lots" placeholder="${mk === 'US' ? '180.5×30, 172×20' : '170000×30, 180000×20'}" title="한 번에 샀으면 단가×수량 하나만, 나눠 샀으면 쉼표로" style="width:190px;padding:3px 6px">
    총 투자금 <input id="rp_cap" type="number" value="${cap}" placeholder="계좌 전체" style="width:120px;padding:3px 6px"></span>`;
}
function parseLots(txt) {
  const lots = (txt || '').split(/[,;\n]+/).map(s => s.trim()).filter(Boolean).map(s => {
    const m = s.replace(/,/g, '').match(/([\d.]+)\s*[×xX*@]\s*([\d.]+)/);
    return m ? {px: +m[1], q: +m[2]} : null;
  }).filter(x => x && x.px > 0 && x.q > 0);
  const q = lots.reduce((a, l) => a + l.q, 0), amt = lots.reduce((a, l) => a + l.px * l.q, 0);
  return {lots, qty: q, avg: q ? amt / q : 0, cost: amt};
}
async function printReport(mk, code) {
  const P = parseLots($('#rp_lots')?.value), buy = P.avg, qty = P.qty, capAll = +($('#rp_cap')?.value || 0);
  try { if (capAll) localStorage.qdCap = String(capAll); } catch (e) {}
  const w = window.open('', '_blank');
  if (!w) return alert('팝업이 차단되었습니다. 이 사이트의 팝업을 허용해 주세요.');
  w.document.write('<p style="font-family:sans-serif;padding:20px">리포트 만드는 중…</p>');
  const [cj, com] = await Promise.all([fetch(`data/charts/${mk}_${code}.json`).then(r => r.ok ? r.json() : null).catch(() => null),
    fetch(`data/committee/${mk}_${code}.json`).then(r => r.ok ? r.json() : null).catch(() => null)]);
  const cr = D.com?.rows.find(x => x.market === mk && x.code === code);
  const plans = ['trend', 'value'].map(k => [k, findRow(k, mk, code)]).filter(x => x[1] && x[1].entry);
  const name = cr?.name || plans[0]?.[1]?.name || code, px = cr?.price ?? plans[0]?.[1]?.price;
  const rg = D.macro?.regime?.[mk];
  // 차트 이미지 (밝은 테마로 별도 렌더)
  let img = '';
  if (cj) {
    const box = document.createElement('div');
    box.style.cssText = 'position:fixed;left:-9999px;top:0;width:900px;height:165px';
    document.body.appendChild(box);
    const ch = LightweightCharts.createChart(box, {width: 900, height: 165, layout: {background: {color: '#ffffff'}, textColor: '#333'},
      grid: {vertLines: {color: '#eee'}, horzLines: {color: '#eee'}}, localization: {priceFormatter: v => mk === 'US' ? v.toFixed(2) : Math.round(v).toLocaleString('ko-KR')}});
    const bars = cj.bars.slice(-130);
    const cs = ch.addCandlestickSeries({upColor: '#e5484d', downColor: '#2f6fed', borderUpColor: '#e5484d', borderDownColor: '#2f6fed', wickUpColor: '#e5484d', wickDownColor: '#2f6fed'});
    cs.setData(bars.map(b => ({time: b[0], open: b[1], high: b[2], low: b[3], close: b[4]})));
    const closes = cj.bars.map(b => b[4]);
    [[20, '#16a394'], [60, '#5b7cfa'], [120, '#9b6bf2']].forEach(([n, c]) => {
      const pts = [];
      for (let i = n - 1; i < closes.length; i++) { let s = 0; for (let k = i - n + 1; k <= i; k++) s += closes[k]; pts.push({time: cj.bars[i][0], value: s / n}); }
      ch.addLineSeries({color: c, lineWidth: 1, priceLineVisible: false, lastValueVisible: false}).setData(pts.filter(p => p.time >= bars[0][0]));
    });
    const tp = plans.find(([k]) => k === 'trend')?.[1];
    if (tp?.entry) { cs.createPriceLine({price: tp.entry, color: '#d99a00', lineStyle: 2, title: '진입'}); cs.createPriceLine({price: tp.stop, color: '#2f6fed', lineStyle: 2, title: '손절'}); cs.createPriceLine({price: tp.target, color: '#e5484d', lineStyle: 2, title: '목표'}); }
    ch.timeScale().fitContent();
    await new Promise(r => setTimeout(r, 300));
    img = ch.takeScreenshot().toDataURL('image/png');
    ch.remove(); box.remove();
  }
  const pc = x => !isNum(x) ? '-' : (x > 0 ? '+' : '') + (x * 100).toFixed(1) + '%';
  const sigTxt = {사자: '매수', 팔자: '매도', 중립: '중립', 기권: '자료부족', 비쌈: '비쌈(관망)'};
  const A = com?.agents || {};
  const agentRows = AG.filter(a => A[a]).map(a => `<tr><td><b>${D.com.agents[a].name}</b></td>
    <td class="c ${A[a].label === '사자' ? 'pos' : A[a].label === '팔자' ? 'neg' : ''}">${sigTxt[A[a].label] || A[a].label}<br><span class="s">${A[a].confidence || ''}</span></td>
    <td>${(A[a].reasons || []).map(esc).join('<br>')}${A[a].flips?.length ? `<div class="flip">판단이 바뀌는 조건: ${A[a].flips.map(esc).join(' / ')}</div>` : ''}</td></tr>`).join('');
  const planRows = plans.map(([k, r]) => `<tr><td>${{trend: '추세추종', value: '가치'}[k]}</td><td class="c">${r.signal}</td><td class="r">${price(r.entry, mk)}<br><span class="s">${esc(r.entry_type || '')}</span></td>
    <td class="r neg">${price(r.stop, mk)}<br><span class="s">${pc(-r.risk_pct)}</span></td><td class="r pos">${price(r.target, mk)}<br><span class="s">${pc(r.reward_pct)}</span></td><td class="r">${f2(r.rr, 2)}</td><td class="c">${esc(r.horizon || '')}</td></tr>`).join('');
  const per = (com?.periods || []).slice(0, 3);
  const fp = (v, p) => v == null ? '-' : p ? (v * 100).toFixed(1) + '%' : (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(2));
  const today = D.meta?.updated_at || '';
  w.document.open();
  w.document.write(`<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>${esc(name)} 종목 점검 리포트</title>
  <style>@page{size:A4;margin:9mm 10mm}*{box-sizing:border-box}body{font-family:Pretendard,"Malgun Gothic","Apple SD Gothic Neo",sans-serif;color:#1d2230;font-size:9.5pt;margin:0}
  h1{font-size:18pt;margin:0}h2{font-size:10.5pt;margin:8px 0 4px;padding-bottom:3px;border-bottom:2px solid #1d2230}
  .hd{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:3px solid #1d2230;padding-bottom:6px}.s{color:#6b7280;font-size:8.5pt}
  table{width:100%;border-collapse:collapse;font-size:8.5pt}th,td{border-bottom:1px solid #e3e6ec;padding:2px 5px;vertical-align:top;text-align:left}th{background:#f3f5f8;font-weight:600}
  .c{text-align:center}.r{text-align:right;font-variant-numeric:tabular-nums}.pos{color:#d6343a}.neg{color:#2563d6}.flip{margin-top:3px;color:#8a5a00;font-size:8.5pt}
  .kpis{display:flex;gap:8px;margin:6px 0}.kpis div{flex:1;background:#f3f5f8;border-radius:6px;padding:6px 8px}.kpis b{display:block;font-size:12pt}
  img{width:100%;border:1px solid #e3e6ec;border-radius:4px}.ft{margin-top:10px;padding-top:6px;border-top:1px solid #c9ced8;font-size:8pt;color:#6b7280;line-height:1.5}
  .no-print{position:fixed;top:8px;right:8px}@media print{.no-print{display:none}}</style></head><body>
  <button class="no-print" onclick="print()" style="padding:8px 14px;font-size:11pt">PDF로 저장 / 인쇄</button>
  <div class="hd"><div><h1>${esc(name)} <span class="s" style="font-size:10pt">${code} · ${mk === 'KR' ? '국내' : '미국'}</span></h1>
    <div class="s">종목 점검 · 기준 ${esc(today)} KST</div></div><div class="r"><b style="font-size:14pt">${price(px, mk)}</b><br><span class="s">PER ${f2(cr?.pe, 1)} · PBR ${f2(cr?.pb, 2)}</span></div></div>
  <div class="kpis"><div><span class="s">시장 국면(${mk === 'KR' ? '코스피' : 'S&P500'})</span><b>${D.com?.market_card?.[mk] ? D.com.market_card[mk].phase + ' · ' + D.com.market_card[mk].mood : '-'}</b></div>
    <div><span class="s">매크로 레짐 / 권장 주식비중</span><b>${rg ? rg.score.toFixed(0) + '점 ' + rg.label.split(' ')[0] + ' / ' + rg.exposure + '%' : '-'}</b></div>
    <div><span class="s">위원회 신규 / 보유 의견</span><b>${cr?.verdict ? cr.verdict.entry + ' / ' + cr.verdict.hold : '-'}</b></div>
    <div><span class="s">딥밸류 · 인플렉션 확신</span><b>${cr ? sgn(cr.conv.deep_value.conv) + ' · ' + sgn(cr.conv.inflections.conv) : '-'}</b></div></div>
  ${buy > 0 && isNum(px) ? (() => {
    const tp = plans.find(([k]) => k === 'trend')?.[1], vp = plans.find(([k]) => k === 'value')?.[1];
    const q = qty > 0 ? qty : 0, pl = (px - buy) * q, plp = px / buy - 1;
    const stopRow = (lab, r) => r?.stop ? `<tr><td>${lab} 손절선</td><td class="r">${price(r.stop, mk)}</td><td class="r neg">${pc(r.stop / px - 1)}</td><td class="r">${q ? price((r.stop - buy) * q, mk) : '-'}${q ? acct((r.stop - buy) * q) : ''}</td><td class="r">${pc(r.stop / buy - 1)}</td></tr>` : '';
    const tgtRow = (lab, r) => r?.target ? `<tr><td>${lab} 목표가</td><td class="r">${price(r.target, mk)}</td><td class="r pos">${pc(r.target / px - 1)}</td><td class="r">${q ? price((r.target - buy) * q, mk) : '-'}${q ? acct((r.target - buy) * q) : ''}</td><td class="r">${pc(r.target / buy - 1)}</td></tr>` : '';
    const acct = (v) => capAll ? `<br><span class="s">계좌 대비 ${pc(v / capAll)}</span>` : '';
    return `<h2>내 포지션</h2><div class="kpis"><div><span class="s">평균단가 × 수량${P.lots.length > 1 ? ` (${P.lots.length}회 분할)` : ''}</span><b>${price(buy, mk)} × ${q ? q.toLocaleString() : '-'}</b>${P.lots.length > 1 ? `<span class="s">${P.lots.map(l => price(l.px, mk) + '×' + l.q.toLocaleString()).join(', ')}</span>` : ''}</div>
      <div><span class="s">평가금액${capAll ? ' · 계좌 내 비중' : ''}</span><b>${q ? price(px * q, mk) : '-'}${capAll && q ? ' · ' + pc(px * q / capAll).replace('+', '') : ''}</b></div>
      <div><span class="s">평가손익</span><b class="${plp >= 0 ? 'pos' : 'neg'}">${q ? price(pl, mk) + ' ' : ''}(${pc(plp)})</b></div></div>
      <table><tr><th>기준선</th><th class="r">가격</th><th class="r">현재가 대비</th><th class="r">도달 시 손익</th><th class="r">매입가 대비</th></tr>
      ${stopRow('추세추종', tp)}${stopRow('가치', vp)}${tgtRow('추세추종', tp)}${tgtRow('가치', vp)}</table>`;
  })() : ''}
  ${img ? `<h2>최근 6개월 주가 (20·60·120일선${plans.find(([k]) => k === 'trend') ? ', 추세추종 진입·손절·목표' : ''})</h2><img src="${img}">` : ''}
  ${agentRows ? `<h2>투자 대가 관점 점검 (재무 데이터 기반 규칙 판단)</h2><table><tr><th style="width:14%">관점</th><th class="c" style="width:9%">판단</th><th>근거</th></tr>${agentRows}</table>` : ''}
  ${planRows ? `<h2>전략별 참고 가격대</h2><table><tr><th>전략</th><th class="c">신호</th><th class="r">진입 참고</th><th class="r">손절 참고</th><th class="r">목표 참고</th><th class="r">손익비</th><th class="c">기간</th></tr>${planRows}</table>` : ''}
  ${per.length ? `<h2>재무 요약</h2><table><tr><th>기간</th><th class="r">매출성장</th><th class="r">영업이익률</th><th class="r">ROE</th><th class="r">부채(배)</th><th class="r">EPS</th><th class="r">BPS</th></tr>
    ${per.map(p => `<tr><td>${esc(p.period)}</td><td class="r">${fp(p.rev_growth, 1)}</td><td class="r">${fp(p.op_margin, 1)}</td><td class="r">${fp(p.roe, 1)}</td><td class="r">${fp(p.de)}</td><td class="r">${fp(p.eps)}</td><td class="r">${fp(p.bvps)}</td></tr>`).join('')}</table>
    <div class="s">출처: ${per[0]?.source === 'DART' ? '금융감독원 DART 사업·분기보고서' : mk === 'KR' ? '네이버 금융 기업실적' : 'Yahoo Finance 재무제표'}${mk === 'KR' ? ' · 부채=부채비율(총부채/자본)' : ' · 부채=D/E'}</div>` : ''}
  <div class="ft">기준 ${esc(today)} KST · 규칙 기반 계산값 (Quant Desk)</div>
  </body></html>`);
  w.document.close();
}

/* ---------------- 신호 검증 (추세·수급) ---------------- */
let SG_SEL = null;
function sgBlock() {
  const G = D.sg;
  if (!G || !Object.keys(G.results || {}).length) return `<div class="section"><h2>신호 검증 · 추세추종</h2></div><div class="empty">매주 첫 실행에서 생성됩니다.</div>`;
  const keys = Object.keys(G.results), k = SG_SEL && G.results[SG_SEL] ? SG_SEL : keys[0], R = G.results[k];
  const nm = x => ({trend: '추세추종', flow: '수급단타(종료)'})[x.split('_')[0]] + ' · ' + (x.endsWith('KR') ? '국내' : '미국');
  const cell = s => s?.n ? `<td class="num">${s.n}</td><td class="num">${(s.win * 100).toFixed(0)}%</td><td class="num ${cls(s.avg_ret)}">${pct(s.avg_ret, 2)}</td><td class="num ${cls(s.avg_r)}">${f2(s.avg_r, 2)}</td>` : '<td class="num" colspan="4">-</td>';
  const tabs = keys.map(x => { const r = G.results[x]; return `<button data-v="${x}" class="${x === k ? 'on' : ''}">${nm(x)}${r.apply ? ' ✓' : ''}</button>`; }).join('');
  if (!R.sweep) return `<div class="section"><h2>신호 검증 · 추세추종</h2></div><div class="seg" id="sgt">${tabs}</div><div class="note">${nm(k)}: ${esc(R.note || '')} (후보 ${R.n_candidates}, 완료 거래 ${R.n_trades})</div>`;
  return `<div class="section"><h2>신호 검증 · 추세추종</h2><span class="small muted">과거 일봉에 같은 점수식을 날짜별로 재계산 · 다음 봉 시가 체결 · 왕복비용 ${pct(R.cost, 2).replace('+', '')} 차감 · 생성 ${G.generated}</span></div>
    <div class="seg" id="sgt" style="margin-bottom:10px">${tabs}</div>
    <div class="grid g3"><div class="card"><h3>적용 중인 매수 기준</h3><div class="kpi">${R.live_cut}점</div>
      <div class="small muted">${R.apply ? `검증 통과 → 기본 ${R.default_cut}점 대신 자동 적용` : `검증 미통과 → 기본 ${R.default_cut}점 유지`}</div></div>
      <div class="card"><h3>검증 기간</h3><div class="small">${R.start} ~ ${R.end}<br>앞 60% (기준점 찾기) ~ ${R.split}<br>뒤 40% (검증) ${R.split} ~</div><div class="small dim">${R.n_stocks}종목 · 후보 ${R.n_candidates.toLocaleString()} · 완료 거래 ${R.n_trades.toLocaleString()}</div></div>
      <div class="card"><h3>읽는 법</h3><div class="small muted">평균 R = 손절폭 1단위 대비 평균 손익(0보다 커야 돈이 됨). 기준점을 올릴수록 거래는 줄고 질은 좋아져야 정상. 뒤 40%에서도 양수여야 실제로 쓸 수 있는 규칙입니다.</div></div></div>
    <div class="grid g2" style="margin-top:12px;align-items:stretch"><div class="card"><h3>매수 기준점별 성과</h3><div class="tablewrap"><table><thead><tr><th>기준</th><th colspan="4">앞 60% (거래·승률·평균수익·평균R)</th><th colspan="4">뒤 40% 검증</th></tr></thead><tbody>
      ${R.sweep.map(s => `<tr style="${s.cut === R.live_cut ? 'background:color-mix(in srgb,var(--accent) 14%,transparent)' : ''}"><td class="num"><b>${s.cut}</b></td>${cell(s.is)}${cell(s.oos)}</tr>`).join('')}</tbody></table></div>
      <div class="small dim" style="margin-top:6px">같은 종목은 앞 거래 청산 전 재진입 없음. 강조된 행이 현재 적용 기준.</div></div>
      <div class="card"><h3>점수 구간별 예측력 <span class="small muted">(중복 허용, 전체 기간)</span></h3><div class="tablewrap"><table><thead><tr><th class="l">매수점수</th><th>거래</th><th>승률</th><th>평균수익</th><th>평균R</th><th>목표도달</th><th>평균보유</th></tr></thead><tbody>
      ${R.buckets.map(b => `<tr><td class="l">${b.range}</td>${b.n ? `<td class="num">${b.n}</td><td class="num">${(b.win * 100).toFixed(0)}%</td><td class="num ${cls(b.avg_ret)}">${pct(b.avg_ret, 2)}</td><td class="num ${cls(b.avg_r)}">${f2(b.avg_r, 2)}</td><td class="num">${(b.target_rate * 100).toFixed(0)}%</td><td class="num">${b.avg_days.toFixed(0)}일</td>` : '<td colspan="6" class="num">-</td>'}</tr>`).join('')}</tbody></table></div>
      </div></div>
      <div class="grid g2" style="margin-top:12px;align-items:stretch">${R.parts?.length ? `<div class="card"><h3>점수 항목별 기여도 <span class="small muted">상위 30% vs 하위 30% 평균R · 순위상관</span></h3><div class="tablewrap"><table><thead><tr><th class="l">항목</th><th>앞60% 상위</th><th>앞60% 하위</th><th>앞60% 상관</th><th>뒤40% 상위</th><th>뒤40% 하위</th><th>뒤40% 상관</th><th class="l">판정</th></tr></thead><tbody>
      ${R.parts.map(p => { const good = (p.ic_is ?? 0) > 0.01 && (p.ic_oos ?? 0) > 0.01, bad = (p.ic_is ?? 0) < -0.01 && (p.ic_oos ?? 0) < -0.01;
        return `<tr><td class="l">${esc(p.part)}</td><td class="num">${f2(p.hi_is, 3)}</td><td class="num">${f2(p.lo_is, 3)}</td><td class="num ${cls(p.ic_is)}">${f2(p.ic_is, 3)}</td><td class="num">${f2(p.hi_oos, 3)}</td><td class="num">${f2(p.lo_oos, 3)}</td><td class="num ${cls(p.ic_oos)}">${f2(p.ic_oos, 3)}</td><td class="l"><span class="tag ${good ? 'ok' : bad ? 's-매도' : ''}">${good ? '유효' : bad ? '역효과' : '불분명'}</span></td></tr>`; }).join('')}</tbody></table></div>
      <div class="small dim">'역효과' 항목은 점수가 높을수록 실제 성과가 나빴다는 뜻 → 가중치를 낮추거나 반대로 써야 할 후보.</div></div>` : ''}
      <div class="card"><h3>연도별 (적용 기준)</h3><div class="tablewrap"><table><thead><tr><th class="l">연도</th><th>거래</th><th>승률</th><th>평균수익</th><th>평균R</th></tr></thead><tbody>
      ${R.years.map(y => `<tr><td class="l">${y.year}</td>${y.n ? cell(y) : '<td colspan="4">-</td>'}</tr>`).join('')}</tbody></table></div></div></div>
      ${R.variants?.length ? `<div class="card" style="margin-top:12px"><h3>개선안 비교 <span class="small muted">같은 신호·같은 기준점, 청산·필터 규칙만 변경 · 초과수익 = 같은 보유기간 ${k.endsWith('KR') ? '코스피' : 'S&P500(SPY)'} 수익 차감</span></h3>
      <div class="tablewrap"><table><thead><tr><th class="l">방식</th><th>앞60% 거래</th><th>승률</th><th>거래당</th><th>초과수익</th><th>손익비</th><th>뒤40% 거래</th><th>승률</th><th>거래당</th><th>초과수익</th><th>손익비</th></tr></thead><tbody>
      ${R.variants.map(v => { const c2 = x => x?.n ? `<td class="num">${x.n}</td><td class="num">${(x.win * 100).toFixed(0)}%</td><td class="num ${cls(x.avg_ret)}">${pct(x.avg_ret, 2)}</td><td class="num ${cls(x.avg_excess)}">${x.avg_excess == null ? '-' : pct(x.avg_excess, 2)}</td><td class="num">${f2(x.payoff, 2)}</td>` : '<td colspan="5" class="num">-</td>';
        return `<tr style="${v.name === R.rec_variant ? 'background:color-mix(in srgb,var(--accent) 14%,transparent)' : ''}"><td class="l">${esc(v.label)}${v.name === R.rec_variant ? ' <span class="tag ok">추천·적용</span>' : ''}</td>${c2(v.is)}${c2(v.oos)}</tr>`; }).join('')}</tbody></table></div>
      <div class="small dim">손익비 = 평균 이익 ÷ 평균 손실. 앞 60%와 뒤 40% 모두에서 기본안보다 초과수익이 0.2%p 이상 높을 때만 '추천'으로 실시간 신호에 반영합니다.</div></div>` : ''}`;
}

load();

/* ---------------- Macro Insight 연동: 경제지표·섹터·심리·일정 ----------------
   같은 도메인(pbhyun.github.io)의 Macro Insight 수집 결과(market.json)를 그대로 읽어 표시 → 수집은 한 번만 */
const MM_URLS = ['https://pbhyun.github.io/Macro-insight/data/market.json', '../Macro-insight/data/market.json'];
const MM_SITE = 'https://pbhyun.github.io/Macro-insight/';
// 휴일로 발표가 당겨지면 원래 날짜 일정이 원천에 그대로 남음 → 같은 지표가 5일 안에 앞서 있으면 뒤의 것을 숨김
function mmDup(M) {
  const E = M?.calendar?.events || [];
  for (const e of E) e.dup = (e.kind || 'macro') === 'macro' && E.some(x => x !== e && !x.dup && x.title === e.title && x.country === e.country && x.date < e.date && Date.parse(e.date) - Date.parse(x.date) < 5 * 864e5);
}
async function mmLoad() {
  if (D.mm !== undefined) return D.mm;
  for (const u of MM_URLS) {
    try { const r = await fetch(u + '?t=' + Date.now()); if (r.ok) { D.mm = await r.json(); mmDup(D.mm); return D.mm; } } catch (e) {}
  }
  D.mm = null; return null;
}
const TONE = {hawk: ['금리↑', 'var(--up)'], dove: ['금리↓', 'var(--down)'], flat: ['중립', 'var(--sub)']};
const mmv = (m, v) => v == null ? '-' : Number(v).toLocaleString('ko-KR', {minimumFractionDigits: m.dec ?? 1, maximumFractionDigits: m.dec ?? 1}) + (['%', '%p'].includes(m.unit) ? m.unit : '');
const fd = d => d ? d.slice(5).replace('-', '.') : '';
function qdSignals() {   // Quant Desk 신호 종목 (시장|코드 → [전략·신호])
  const out = {};
  for (const [k, nm] of [['trend', '추세'], ['value', '가치'], ['flow', '수급']])
    for (const r of ((D.strat || {})[k] || [])) if (['매수', '관심', '순매수 관심'].includes(r.signal)) (out[r.market + '|' + r.code] ||= []).push(`${nm} ${r.signal}`);
  return out;
}
function mmTone(t) { const x = TONE[t] || TONE.flat; return `<span class="tag" style="color:${x[1]};border-color:${x[1]}">${x[0]}</span>`; }
function heatBg(v, mx) { if (v == null) return ''; const a = Math.min(.45, Math.abs(v) / (mx || 10) * .45 + .05); return `background:${v >= 0 ? `rgba(255,77,94,${a})` : `rgba(61,139,255,${a})`}`; }

/* 시황 탭 '섹터별 강세' — ETF 대신 종목 기준 대·소분류 (섹터 탭과 같은 sectors.json) */
async function sectorBlock() {
  await ensureSect();
  let hs = '';
  if (D.sect?.markets) {
    const lv = UI.mmLv || 'big';
    hs = `<div class="controls"><div class="seg">${[['big', '대분류'], ['ind', '소분류'], ['theme', '테마']].map(([k, n]) => `<button class="${lv === k ? 'on' : ''}" onclick="UI.mmLv='${k}';renderMM()">${n}</button>`).join('')}</div><span class="small muted">20일 수익률 순 · 행을 누르면 종목별 현황</span></div><div class="grid g2" style="align-items:start">`;
    for (const MK of ['KR', 'US']) {
      const M2 = D.sect.markets[MK]; if (!M2) continue;
      const L = M2.levels.find(l => l.key === lv) || M2.levels[0], B2 = M2.bench || {};
      const gs = [...L.groups].sort((a, b) => (b.r20 ?? -9) - (a.r20 ?? -9)), show = UI.mmAll ? gs : gs.slice(0, 12);
      const cols = [['r1', '1일'], ['r5', '5일'], ['r20', '20일'], ['r60', '60일'], ['ytd', '연초']];
      hs += `<div class="card"><h3>${MK === 'US' ? '<span class="mk us">US</span> 미국' : '<span class="mk kr">KR</span> 국내'} ${esc(L.name)} <span class="small muted">${L.groups.length}개 · 시장 20일 ${pct(B2.r20)}</span></h3><div class="tablewrap" style="border:0"><table><thead><tr><th class="l">${esc(L.name)}</th>${cols.map(([, n]) => `<th>${n}</th>`).join('')}</tr></thead><tbody>
        ${show.map(g => `<tr onclick="secGroup('${MK}','${L.key}',${esc(JSON.stringify(g.name))})"><td class="l"><b>${esc(g.name)}</b> ${lblTag(g.label)} <span class="dim small">${g.n}</span></td>${cols.map(([k]) => `<td class="num" style="${heat(g[k], k === 'r1' ? 0.04 : k === 'r5' ? 0.08 : k === 'r20' ? 0.15 : k === 'r60' ? 0.25 : 0.4)}">${pc1(g[k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></div>`;
    }
    hs += `</div><div style="margin-top:6px"><button class="icon-btn" style="font-size:12px" onclick="UI.mmAll=!UI.mmAll;renderMM()">${UI.mmAll ? '상위 12개만' : '전체 보기'}</button> <a class="icon-btn" style="font-size:12px;text-decoration:none" href="#sector">섹터 탭에서 월별 순위·주도주 후보 보기 →</a></div>`;
  } else hs = '<div class="empty">섹터 자료(sectors.json)를 불러오지 못했습니다.</div>';
  return sec('sector', '섹터별 강세', 'ETF가 아니라 종목을 업종으로 묶어 계산 (국내 코스피·코스닥 전 종목 / 미국 S&P500·나스닥) · 업종 수익률 시총 가중, 테마는 동일 비중', hs);
}
async function renderMM() {
  const box = $('#mmwrap'); if (!box) return;
  const M = await mmLoad();
  if (!$('#mmwrap')) return;
  if (!M) { box.innerHTML = `<div class="note">Macro Insight 데이터(경제지표·심리·일정)를 불러오지 못했습니다. <a href="${MM_SITE}" target="_blank">Macro Insight 열기</a></div>`; mtApply(); return; }
  const S = M.macro_summary || {}, sig = qdSignals();
  document.querySelectorAll('.mmdup').forEach(e => e.remove());
  let h = `<div class="card"><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><span class="tag" style="color:var(--up);border-color:var(--up)">금리↑ 요인 ${S.hawk ?? '-'}</span><span class="tag" style="color:var(--down);border-color:var(--down)">금리↓ 요인 ${S.dove ?? '-'}</span><span class="tag">중립 ${S.flat ?? '-'}</span></div>
    <div style="margin:10px 0">${S.msg || ''}</div>
    ${(S.upcoming || []).length ? `<div class="small muted">다가오는 발표: ${(S.upcoming || []).slice(0, 6).map(u => `<span class="pill">${fd(u.date)} ${esc(u.time)} <b style="font-family:inherit">${esc(u.name.replace(/\s*\(.*\)/, ''))}</b>${u.fc ? ' 예상 ' + esc(u.fc) : ''}</span>`).join(' ')}</div>` : ''}</div>
  <div class="grid gmm" style="margin-top:12px">${(M.macro || []).map((m, i) => `<div class="card click mmc" onclick="mmMacro(${i})">
    <div class="t"><span>${esc(m.name)}</span><span class="dim">${esc(m.date)}</span></div>
    <div style="display:flex;align-items:baseline;gap:8px"><span class="v">${mmv(m, m.value)}</span><span class="small muted">이전 ${mmv(m, m.prev)}</span><span style="margin-left:auto">${mmTone(m.tone)}</span></div>
    <div class="small"><b style="color:${(TONE[m.tone] || TONE.flat)[1]}">${esc(m.tag || '')}</b> <span class="muted">${esc(m.ref || '')}</span></div>
    <div class="small muted" style="margin-top:3px">${esc(m.impact || '')}</div>
    ${m.next ? `<div class="small" style="margin-top:3px">다음 발표 <b>${fd(m.next.date)} ${esc(m.next.time)}</b>${m.next.fc ? ` · 예상 <b>${esc(m.next.fc)}</b>` : ''}</div>` : ''}
    ${spark((m.series || []).slice(-60), 60)}</div>`).join('')}</div>`;
  h = sec('econ', '경제지표', `Macro Insight ${esc((M.updated || '').slice(0, 16).replace('T', ' '))} 수집 · 규칙 기반 참고용 해석 · <a href="${MM_SITE}#macro" target="_blank">자세히 →</a>`, h);
  // 심리
  h += sec('sent', '시장 심리', '전일 · 1주 · 1개월 · 1년 전과 비교', `<div class="grid gcards">${(M.sentiment || []).map((s, i) => `<div class="card click mcard" onclick="mmSent(${i})">
    <div class="t"><span>${esc(s.name)}</span><span class="dim">${fd(s.date)}</span></div><div class="v">${s.now == null ? '-' : s.scale === 'vix' ? s.now.toFixed(2) : s.now} <span class="small muted">${esc(s.label || '')}</span></div>
    <div class="chg"><span>전일 ${s.prev ?? '-'}</span><span>1주 ${s.w1 ?? '-'}</span><span>1개월 ${s.m1 ?? '-'}</span><span>1년 ${s.y1 ?? '-'}</span></div>${spark((s.series || []).slice(-250), 250)}</div>`).join('')}</div>`);
  // 일정
  const C = M.calendar || {}; const ev = (C.events || []).map((e, i) => ({...e, i}));
  const mine = [];
  for (const k of ['trend', 'value', 'flow']) for (const r of ((D.strat || {})[k] || [])) if (r.earnings && ['매수', '관심', '순매수 관심'].includes(r.signal)) mine.push(r);
  const seen = new Set();
  for (const r of mine) { const key = r.market + '|' + r.code; if (seen.has(key)) continue; seen.add(key);
    if (!ev.some(e => (e.symbol === r.code || e.code === r.code) && e.date === r.earnings) && r.earnings >= (C.start || '') && r.earnings <= (C.end || '9'))
      ev.push({date: r.earnings, time: '', country: r.market === 'US' ? '미국' : '한국', title: `${r.name} 실적 (Quant Desk 신호 종목)`, kind: r.market === 'US' ? 'earn_us' : 'earn_kr', symbol: r.market === 'US' ? r.code : undefined, code: r.market === 'KR' ? r.code : undefined, imp: 2, i: -1}); }
  for (const e of earnEv(M)) if (e.date <= (C.end || '') && !ev.some(x => (x.symbol || x.code) === e.code && x.date === e.date)) ev.push(e);
  ev.sort((a, b) => (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')));
  const today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
  const up = ev.filter(e => e.date >= today && !e.dup);
  const byD = {}; up.forEach(e => (byD[e.date] ||= []).push(e));
  const KC = {macro: ['지표', '#5b7cfa'], earn_kr: ['국내 실적', '#18a37a'], earn_us: ['해외 실적', '#f0b429']};
  h += sec('cal', '향후 일정', `한국시간 · ${fd(C.start)}~${fd(C.end)} · <b style="color:var(--warn)">⚑</b> = Quant Desk 매수·관심 신호 종목 · <a href="${MM_SITE}#calendar" target="_blank">주간 캘린더 →</a>`, `<div class="card" style="max-height:520px;overflow:auto">${Object.entries(byD).map(([d, es]) => `<div style="display:grid;grid-template-columns:78px 1fr;border-top:1px solid var(--line);padding:6px 0">
      <div><b>${fd(d)}</b><div class="small dim">${'일월화수목금토'[new Date(d + 'T00:00:00Z').getUTCDay()]}요일${d === today ? ' · 오늘' : ''}</div></div><div>${es.map(e => { const mk = e.kind === 'earn_us' ? 'US' : 'KR'; const q = sig[mk + '|' + (e.symbol || e.code)];
        const fc = e.kind === 'earn_us' ? e.fc : e.kind === 'macro' ? ((e.rows || []).find(r => r[2]) || [])[2] : '';
        return `<div class="click small" style="padding:2px 0;cursor:pointer" ${e.i >= 0 ? `onclick="mmEvent(${e.i})"` : e.sv ? `onclick="stockView('${e.sv[0]}','${e.sv[1]}')"` : ''}><span class="num dim">${esc(e.time || '--:--')}</span> <span class="tag" style="color:${KC[e.kind || 'macro'][1]};border-color:${KC[e.kind || 'macro'][1]}">${KC[e.kind || 'macro'][0]}</span>
          <span style="${(e.imp || 2) >= 3 ? 'font-weight:700' : ''}">${esc(calKo(e.title))}</span>${fc ? ` <span class="dim">예상 ${esc(fc)}</span>` : ''}${q ? ` <b style="color:var(--warn)">⚑ ${esc(q.join('·'))}</b>` : ''}</div>`; }).join('')}</div></div>`).join('') || '<div class="muted">예정 일정 없음</div>'}</div>`);
  box.innerHTML = h; mtApply();
}
function lwcLines(el, series, opt = {}) {
  const ch = LightweightCharts.createChart(el, chartTheme());
  const cols = ['#7c9cff', '#8b94a7', '#20d3c2'];
  series.forEach((s, i) => { const x = opt.hist ? ch.addHistogramSeries({color: cols[i]}) : ch.addLineSeries({color: s.color || cols[i], lineWidth: 2});
    x.setData((s.points || []).filter(p => p[1] != null).map(([t, v]) => ({time: t.length === 7 ? t + '-01' : t, value: v, ...(opt.hist ? {color: v >= 0 ? '#ff4d5e' : '#3d8bff'} : {})}))); });
  ch.timeScale().fitContent(); return ch;
}
function mmMacro(i) {
  const m = D.mm.macro[i], n = m.next;
  openModal(`<h3>${esc(m.name)} <span class="muted small">${esc(m.source)} · ${esc(m.date)}</span></h3>
    <div class="plan"><div><small>최근</small><b>${mmv(m, m.value)}</b></div><div><small>이전</small><b>${mmv(m, m.prev)}</b></div><div><small>판단</small><b style="font-family:inherit;color:${(TONE[m.tone] || TONE.flat)[1]}">${esc(m.tag)}</b></div>
    ${n ? `<div><small>다음 발표</small><b>${fd(n.date)} ${esc(n.time)}</b></div><div><small>시장 예상</small><b title="${esc(n.fc_note || '')}">${esc(n.fc || '-')}</b></div>` : ''}</div>
    <div class="note">${esc(m.ref)}<br><b>시장 영향</b> ${esc(m.impact)}${n && n.fc && n.up ? `<br>예상 상회 시 ${esc(n.up)} / 하회 시 ${esc(n.dn)}` : ''}</div>
    <div class="small muted">최근 ${(m.recent || []).map(([d, v]) => `${esc(d)} <b>${mmv(m, v)}</b>`).join(' · ')}</div><div id="mc" class="chart sm"></div>`,
    () => lwcLines($('#mc'), [{points: m.series}], {hist: !!m.bar}));
}
function mmSector(mk, t) {
  const X = D.mm.sectors[mk], it = X.items.find(x => x.ticker === t), b = X.items.find(x => x.ticker === X.bench), PX = D.mm.sectors.px || {}, sig = qdSignals(), MK = mk === 'us' ? 'US' : 'KR';
  const pc = v => v == null ? '-' : `<span class="${cls(v)}">${v > 0 ? '+' : ''}${v.toFixed(1)}%</span>`;
  const reb = a => { a = (a || []).filter(p => p[1] != null); const c = a.length ? Date.parse(a[a.length - 1][0]) - 365 * 864e5 : 0; a = a.filter(p => Date.parse(p[0]) >= c); const z = a.length ? a[0][1] : 1; return a.map(p => [p[0], +(p[1] / z * 100).toFixed(2)]); };
  openModal(`<h3>${esc(it.name)} <span class="muted small">${esc(it.ticker)}${it.pname ? ' · ' + esc(it.pname) : ''}</span></h3>
    ${(it.holdings || []).length ? `<div class="tablewrap"><table><thead><tr><th class="l">구성 상위 5종목</th><th>비중</th><th>현재가</th><th>1주</th><th>1개월</th><th>3개월</th><th class="l">Quant Desk</th></tr></thead><tbody>${it.holdings.map(x => { const p = PX[x.symbol] || {}; const q = sig[MK + '|' + x.symbol];
      return `<tr><td class="l"><b>${esc(x.name)}</b> <span class="dim small">${esc(x.symbol || '')}</span></td><td>${x.weight == null ? '-' : x.weight.toFixed(1) + '%'}</td><td class="num">${p.last == null ? '-' : f2(p.last, p.last >= 1000 ? 0 : 2)}</td><td>${pc(p.w1)}</td><td>${pc(p.m1)}</td><td>${pc(p.m3)}</td><td class="l">${q ? `<b style="color:var(--warn)">⚑ ${esc(q.join('·'))}</b>` : '<span class="dim">-</span>'}</td></tr>`; }).join('')}</tbody></table></div>` : ''}
    <div class="legend" style="margin-top:10px"><span><i style="background:#7c9cff"></i>${esc(it.name)}</span>${b && b !== it ? `<span><i style="background:#8b94a7"></i>${mk === 'us' ? 'S&P 500' : 'KODEX 200'}</span>` : ''}<span class="dim">최근 1년, 시작=100</span></div><div id="mc" class="chart sm"></div>`,
    () => lwcLines($('#mc'), [{points: reb(it.s)}].concat(b && b !== it ? [{points: reb(b.s)}] : [])));
}
function mmSent(i) {
  const s = D.mm.sentiment[i];
  openModal(`<h3>${esc(s.name)} <span class="muted small">${esc(s.note || '')}</span></h3><div class="plan"><div><small>현재</small><b>${s.now}</b></div><div><small>전일</small><b>${s.prev ?? '-'}</b></div><div><small>1주 전</small><b>${s.w1 ?? '-'}</b></div><div><small>1개월 전</small><b>${s.m1 ?? '-'}</b></div><div><small>1년 전</small><b>${s.y1 ?? '-'}</b></div></div>
    ${(s.components || []).length ? `<div class="small muted">${s.components.map(c => `${esc(c.name)} <b>${c.value}</b>`).join(' · ')}</div>` : ''}<div id="mc" class="chart sm"></div>`, () => lwcLines($('#mc'), [{points: s.series}]));
}
function mmEvent(i) {
  const M = D.mm, e = M.calendar.events[i], m = e.mkey && (M.macro || []).find(x => x.key === e.mkey);
  let rows = e.rows || [];
  if (e.kind === 'macro' && !rows.length && m) rows = [[m.name, `${mmv(m, m.value)} (${m.date})`, m.next && m.next.date === e.date ? (m.next.fc || '-') : '-']];
  const hdr = e.kind === 'macro' ? ['지표', '이전', '예상', '실제'] : ['항목', '값', '비고'];
  const px = (M.calendar.px || {})[e.symbol || e.code];
  openModal(`<h3>${esc(e.title)} <span class="muted small">${e.date.replace(/-/g, '.')} ${esc(e.time || '시간 미정')} · ${esc(e.country)}</span></h3>
    ${rows.length ? `<div class="tablewrap"><table><thead><tr>${hdr.map((x, j) => `<th class="${j ? '' : 'l'}">${x}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${hdr.map((_, j) => `<td class="${j ? 'num' : 'l'}">${esc(r[j] ?? '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : ''}
    ${m ? `<div class="note"><b>${esc(m.tag)}</b> ${esc(m.ref)}<br><b>시장 영향</b> ${esc(m.impact)}</div>` : ''}${m || px ? '<div id="mc" class="chart sm"></div>' : ''}`,
    () => { if (m) lwcLines($('#mc'), [{points: m.series}], {hist: !!m.bar}); else if (px) lwcLines($('#mc'), [{points: px.s}]); });
}
