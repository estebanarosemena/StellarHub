/* StellarHub · component pop-up card, with real data (SH.PC + telemetry + engine).
   It grows out of the clicked tile (FLIP) and shrinks back into it on close. SH.openComponent(id, optionalOrigin) */
'use strict';
(() => {
const { $, $$, anim, EASE, ic, esc, fmt1, fmtInt, tickers, state } = SH;
const T = SH.tele, v = () => T.v, dash = '—';
const f = (k, fn = x => Math.round(x), suf = '') => T.has(k) ? fn(T.v[k]) + suf : dash;
const PCT = SH.PCT_SP + '%';  /* a value's % spaced as the language does (SH.fmtPct) */
const comp = id => SH.PC.components.find(x => x.id === id) || { name: id, title: '', rows: [] };
/* the same "8 days 11 h" / "2 h 5 min" as Home and Live Monitor, in the interface language (it was always English here) */
const upt = s => SH.fmtUptime(s);
const t = SH.t;
const CFG = {
  cpu: { big: () => [f('cpu'), t('% usage')], chart: { key: 'cpu', max: 100, label: t('Usage over the last minute') },
    stats: () => [[t('Frequency'), f('cpuFreq', fmt1, ' GHz')], [t('Temperature'), T.has('cpuTemp') ? f('cpuTemp', undefined, ' °C') : t('not reported'),
      T.has('cpuTemp') ? (T.v.cpuTempSrc && T.v.cpuTempSrc !== 'acpi' ? t('from {app}', { app: T.v.cpuTempSrc }) : '') : SH.caps.os !== 'windows' ? SH.noCpuTempWhy() : ryzenNoIgpu() ? t('Your Ryzen has no built-in graphics, so AMD’s graphics driver can’t report its temperature, and Windows doesn’t either. Reading it needs a kernel driver, which StellarHub doesn’t install because antivirus software flags them. Open HWiNFO (with Shared Memory Support on), Core Temp or LibreHardwareMonitor and StellarHub reads the temperature from it.') : t('Windows does not report the processor temperature on this PC. Open LibreHardwareMonitor, HWiNFO (with shared memory on) or Core Temp and StellarHub will read it from there.')],
      [t('Power draw'), f('cpuPower', fmt1, ' W')], [t('Busy threads'), t('{n} of {total}', { n: (v().threads || []).filter(x => x > .5).length, total: (v().threads || []).length })]],
    actions: [[t('View in Live Monitor'), 'monitor', 'cpu', 'monitor'], [t('What is using it'), 'monitor', 'processes', 'list']] },
  /* the card the sheet shows (gsel: Home's choice when it opens) and every other dedicated card, each with its own live
     values; tapping one shows it here and on Home (issue #10: an RX 7900 XTX and an RX 6900 XT) */
  gpu: { title: () => (gsel() && !gsel().main ? gsel().name : null), big: () => [fg('gpu'), t('% usage')],
    chart: { key: 'gpu', data: () => { const c = gsel(); return (c && !c.main && SH.gpuSel.hist(c.id)) || T.hist.gpu; }, max: 100, label: t('Usage over the last minute') },
    stats: () => [[t('Temperature'), fg('gpuTemp', undefined, ' °C')], [t('Power draw'), fg('gpuPower', undefined, ' W')], [t('Video memory'), has(gv().vram) ? t('{used} of {total} GB', { used: fmt1(gv().vram), total: gv().vramTotal || '–' }) : dash], [t('Clock'), fg('gpuClock', fmt1, ' GHz')]],
    list: () => otherGpus().map(o => ['gpu', o.name, gpuLine(o), o.id]), listLive: true,
    actions: [[t('Check for a new driver'), 'drivers', 'updates', 'drivers'], [t('View in Live Monitor'), 'monitor', 'gpu', 'monitor']] },
  ram: { big: () => [f('ram', fmt1), t('of {n} GB in use', { n: Math.round(v().ramTotal || 0) })], chart: { key: 'ram', max: () => v().ramTotal || 16, label: t('Usage over the last minute') },
    stats: () => [[t('In use'), T.has('ram') ? SH.fmtPct(v().ram / (v().ramTotal || 1) * 100) : dash], [t('Committed'), f('ramCommit', fmt1, ' GB')], [t('Cached'), f('ramCache', fmt1, ' GB')],
      [t('Slots'), comp('ram').slots ? t('{n} of {total} used', { n: comp('ram').modules, total: comp('ram').slots }) : dash]],
    actions: [[t('What is using the memory'), 'monitor', 'processes', 'list'], [t('View in Live Monitor'), 'monitor', 'memory', 'monitor']] },
  ssd: { big: () => [T.has('diskTotal') ? Math.round(v().diskTotal - v().diskUsed) : dash, SH.caps.os === 'windows' ? t('GB free of {n} on C:', { n: v().diskTotal || '–' }) : t('GB free of {n}', { n: v().diskTotal || '–' })], chart: { key: 'diskRead', label: t('Reads over the last minute (MB/s)') },
    stats: () => [[t('Used'), T.has('diskUsed') ? SH.fmtPct(v().diskUsed / v().diskTotal * 100) : dash], [t('Read'), f('diskRead', fmtInt, ' MB/s')], [t('Write'), f('diskWrite', fmtInt, ' MB/s')], [t('Activity'), T.has('diskRead') ? (v().diskRead + v().diskWrite > 50 ? t('high') : t('low')) : dash]],
    actions: [[t('See what takes up space'), 'storage', 'map', 'storage'], [t('Free up space'), 'optimizer', 'clean', 'broom']] },
  display: { wide: true, actions: [[t('Test the screen'), 'tester', 'screen', 'display'], [t('View graphics'), 'monitor', 'gpu', 'monitor']] },
  /* the battery changes all the time: title and status come from live telemetry, not from the cached PC info */
  battery: { title: () => T.has('battery') ? (v().charging ? t('{pct}%, charging', { pct: Math.round(v().battery) }) : SH.fmtPct(v().battery)) : null,
    liveRows: () => [['Status', v().charging ? SH.tc('battery', 'Plugged in') : SH.tc('battery', 'On battery')]],
    big: () => [f('battery'), v().charging ? t('% and charging') : t('% charge')],
    stats: () => [[t('Health'), f('batteryHealth', undefined, PCT)], [t('Power'), T.has('batteryPower') ? (v().batteryPower > 0 ? '+' : '') + fmt1(v().batteryPower) + ' W' : dash],
      [t('Time left'), T.has('batterySecs') ? upt(v().batterySecs) : (v().charging ? t('plugged in') : dash)], [t('Status'), v().charging ? SH.tc('battery', 'Plugged in') : SH.tc('battery', 'On battery')]],
    meter: () => ({ label: t('Capacity it keeps'), v: (v().batteryHealth || 0) / 100 }),
    actions: [[t('View the battery'), 'monitor', 'battery', 'battery']] },
  wifi: { big: () => [f('down', fmt1), t('Mb/s down')], chart: { key: 'down', label: t('Download over the last minute') },
    stats: () => [[t('Upload'), f('up', fmt1, ' Mb/s')], [t('Latency'), f('ping', undefined, ' ms')], [t('Wi-Fi signal'), f('wifiSignal', undefined, PCT)], [t('Link'), (comp('wifi').rows.find(r => r[0] === 'Link') || [, dash])[1]]],
    actions: [[t('View the network'), 'monitor', 'network', 'monitor']] },
  audio: { big: () => [String(1 + ((comp('audio').rows[0] || [, ''])[1].split(',').filter(x => x.trim() && x.trim() !== '–').length)), t('audio devices')],
    list: () => [comp('audio').title, ...((comp('audio').rows[0] || [, ''])[1].split(',').map(s => s.trim()).filter(s => s && s !== '–'))].map(n => ['speaker', n, '']),
    actions: [[t('Test the speakers'), 'tester', 'speakers', 'speaker'], [t('Test the microphone'), 'tester', 'mic', 'mic']] },
  sys: { big: () => [(SH.PC.os || '').replace(/^Windows \d+ \w+ ?/, '') || SH.PC.os, SH.PC.os],
    stats: () => [[t('Build'), (comp('sys').rows.find(r => r[0] === 'Build') || [, dash])[1]], ['BIOS', SH.PC.bios || dash], [t('Uptime'), T.has('uptime') ? upt(v().uptime) : dash], [t('Type'), SH.PC.typeName || dash]],
    actions: [[t('Check for updates'), 'updater', 'windows', 'windows'], [t('Repair Windows'), 'optimizer', 'repair', 'wrench']] },
};
/* macOS / Linux (4.0.0): an action shows where its module and that tab exist (shell.js SH.tabExists: TAB_CAP and a
   tab's own condition). The Program Updater's "windows" tab is the system's own updates there (named System), so
   Check for updates leads to it, with the system's icon instead of Windows' logo. Windows: every action, as before. */
const actionThere = (m, tab) => (SH.tabExists ? SH.tabExists(m, tab) : SH.has(m));
const actIcon = i => i === 'windows' && SH.caps.os !== 'windows' ? (SH.icons.has('os') ? 'os' : 'updater') : i;
/* 4.3.0: the Repair tab exists on macOS / Linux too, with the system's own checks (not Windows') */
const actLabel = (label, m, tab) => m === 'optimizer' && tab === 'repair' && SH.caps.os !== 'windows' ? t('Check and repair the system') : label;
/* a Ryzen without graphics of its own (5900X, 5800X3D...): no AMD graphics driver reports its temperature (issue #10) */
function ryzenNoIgpu() { const g = comp('gpu'), igpu = ((g.rows || []).find(r => r[0] === 'Integrated') || [, ''])[1];
  return /\b(ryzen|threadripper)\b/i.test(comp('cpu').title || '') && !/amd|radeon/i.test(igpu || '') && !/amd radeon(\(tm\))? graphics|radeon \d{3}m/i.test(g.title || ''); }
/* the graphics cards (js/gpusel.js: pc_info's gpu and its other dedicated cards, matched to telemetry's gpus by PCI
   place), the one the sheet shows and its live values */
let gcard = null;
const has = x => x !== null && x !== undefined && !Number.isNaN(x);
const gcards = () => (SH.gpuSel ? SH.gpuSel.list() : []);
function gsel() { const l = gcards(); return l.find(c => c.id === gcard) || l[0] || null; }
const gv = () => (SH.gpuSel && gsel() ? SH.gpuSel.live(gsel()) : T.v);
const fg = (k, fn = x => Math.round(x), suf = '') => { const x = gv()[k]; return has(x) ? fn(x) + suf : dash; };
function otherGpus() { const on = (gsel() || {}).id; return gcards().filter(c => c.id !== on); }
function gpuLine(o) {
  const c = SH.gpuSel ? SH.gpuSel.live(o) : {}, tot = c.vramTotal || o.vram;
  return [has(c.gpu) ? SH.fmtPct(c.gpu) : dash, has(c.gpuTemp) ? Math.round(c.gpuTemp) + ' °C' : dash, has(c.gpuPower) ? Math.round(c.gpuPower) + ' W' : dash,
    tot ? t('{used} of {total} GB', { used: has(c.vram) ? fmt1(c.vram) : dash, total: tot }) : dash].join(' · ');
}
/* the specs of a card that is not the main one: what pc_info knows of it */
const otherSpecs = o => [...(o.vram ? [['Memory', `${o.vram} GB`]] : []), ['Driver', o.driver || '–']];
const ICON = { sys: 'windows', wifi: 'wifi', ssd: 'ssd' };

const root = document.createElement('div'); root.className = 'cs-o'; root.innerHTML = '<div class="cs-scrim"></div><div class="cs" role="dialog" aria-modal="true"></div>';
document.body.appendChild(root);
const sheet = $('.cs', root), scrim = $('.cs-scrim', root);
let open = null, origin = null, chart = null, lastTick = performance.now(), thumbTimer = null, thumbGen = 0;
let lastPointer = null; addEventListener('pointerdown', e => { lastPointer = e.target; }, true);

/* ---------- displays: a drawing of each one showing what it displays right now ---------- */
async function displaysHTML() {
  const mons = (comp('display').monitors || []);
  let disp = []; try { disp = await SH.engine('system', 'displays') || []; } catch { disp = []; }
  /* no layout from the system (4.0.0: Linux without xrandr or X): in the app the monitors without a made-up resolution */
  if (!disp.length) disp = mons.map((m, i) => SH.inApp ? { w: 1600, h: 900, hz: 0, primary: !i, noRes: true } : { w: i ? 1920 : 2560, h: i ? 1080 : 1600, hz: 0, primary: !i });
  /* each picture gets the monitor Windows shows on it: the engine names the monitors on every display by their PnP
     instance id (EnumDisplayDevices), the same id WmiMonitorID gives the names. The two lists come in different
     orders (issue #29: two external monitors had their names swapped), so the order is only a fallback, for a saved
     PC sheet from before the ids: the internal one is usually the 16:10 one, the rest in order */
  const byInst = new Map(mons.filter(m => m.inst).map(m => [String(m.inst).toUpperCase(), m]));
  const own = d => (d.mons || []).map(x => byInst.get(String(x).toUpperCase())).find(Boolean);
  const internalIdx = disp.findIndex(d => Math.abs(d.w / d.h - 1.6) < .02);
  const guess = i => (i === internalIdx ? mons.find(x => x.internal) : mons.filter(x => !x.internal)[i > internalIdx && internalIdx >= 0 ? i - 1 : i]) || mons[i] || {};
  const ided = disp.some(own);
  /* a display whose monitor has no id (WmiMonitorID sometimes leaves out the laptop panel's) takes one of the monitors
     no other display claimed: the internal one if it is the 16:10 one, the others in order */
  const left = mons.filter(m => !disp.some(d => own(d) === m));
  const rest = i => (i === internalIdx && left.find(x => x.internal)) || left.filter(x => !x.internal).shift() || left[0] || {};
  const named = disp.map((d, i) => { let m = ided ? own(d) : guess(i); if (!m) { m = rest(i); left.splice(left.indexOf(m), left.indexOf(m) < 0 ? 0 : 1); } return { ...d, ...m, idx: i }; });
  const maxW = Math.max(...named.map(d => d.w));
  return `<div class="cs-screens">${named.map(d => {
    const scale = .55 + .45 * d.w / maxW; const name = [d.vendor, d.name || d.code].filter(Boolean).join(' ') || (d.internal ? t('Laptop screen') : t('Monitor'));
    return `<figure class="cs-scr${d.internal ? ' internal' : ''}" style="--s:${scale};--ar:${d.w}/${d.h}" data-idx="${d.idx}">
      <div class="frame"><img alt="" data-thumb="${d.idx}"><span class="live">${t('live')}</span></div>${d.internal ? '<div class="base"></div>' : '<div class="stand"></div>'}
      <figcaption><b>${esc(d.internal ? t('Laptop screen') : t('External monitor'))}</b><span>${esc(name)}${d.inches ? `, ${d.inches}"` : ''}</span>
      <span>${[d.noRes ? '' : `${d.w} × ${d.h}`, d.hz ? `${d.hz} Hz` : '', d.primary ? t('primary') : ''].filter(Boolean).join(', ')}</span></figcaption></figure>`;
  }).join('')}</div>`;
}
/* one loop per opening: closing and opening the displays again while a capture was still on its way left the old loop
   running next to the new one (two screen captures at a time, one more for every reopening) */
async function refreshThumbs(gen = ++thumbGen) {
  const live = () => open === 'display' && gen === thumbGen;
  if (!live()) return;
  const imgs = $$('img[data-thumb]', sheet);
  for (const img of imgs) { const u = await SH.call('screen_thumb', +img.dataset.thumb, 520); if (!live()) return; if (u) { img.src = u; img.classList.add('on'); } }
  /* 4.0.0: macOS / Linux capture once per opening: there each capture starts the system's screenshot tool (macOS asks
     for Screen Recording, Wayland may flash), not a cheap in-process copy as on Windows */
  if (live() && SH.caps.os === 'windows') thumbTimer = setTimeout(() => refreshThumbs(gen), 700);
}

async function html(id) {
  const c = comp(id), k = CFG[id] || {};
  const [bv, bl] = k.big ? k.big() : ['', ''];
  const g = id === 'gpu' ? gsel() : null, rows = g && !g.main ? otherSpecs(g) : c.rows || [];
  const left = k.wide ? await displaysHTML() : `
        <div class="cs-big"><b id="csBig">${bv}</b><span>${esc(bl)}</span></div>
        ${k.stats ? `<div class="cs-stats">${k.stats().map(([a, b, hint]) => `<div><span>${a}</span><b${hint ? ` title="${esc(hint)}"` : ''}>${b}</b></div>`).join('')}</div>` : ''}
        ${id === 'cpu' ? '<div data-ct-slot hidden></div>' /* "Turn on CPU temperature" (js/cputemp.js) when none arrives */ : ''}
        ${k.chart ? `<div class="cs-chart"><span>${k.chart.label}</span><canvas></canvas></div>` : ''}
        ${k.meter ? `<div class="cs-meter"><div><span>${k.meter().label}</span><b>${T.has('batteryHealth') ? SH.fmtPct(k.meter().v * 100) : dash}</b></div><div class="bar ok"><span style="transform:scaleX(0)"></span></div></div>` : ''}
        ${k.list ? `<div class="cs-list">${k.list().map(([i, a, b, card]) => { const inner = `<span class="ri">${ic(i)}</span><span><b>${esc(a)}</b>${b ? `<small>${esc(b)}</small>` : ''}</span>`;
          return card ? `<button class="cs-pick" data-card="${esc(card)}" title="${esc(t('Show this card'))}">${inner}${ic('chev')}</button>` : `<div>${inner}</div>`; }).join('')}</div>` : ''}`;
  return `<header class="cs-h"><span class="cs-ic">${ic(id === 'sys' && SH.caps.os !== 'windows' ? (SH.icons.has('os') ? 'os' : 'cpu') : ICON[id] || id)}</span><div class="cs-t"><span>${esc(c.name)}</span><h2 id="csTitle">${esc((k.title && k.title()) || c.title)}</h2></div>
      <button class="iconbtn cs-x" aria-label="${t('Close')}">${ic('x')}</button></header>
    <div class="cs-b${k.wide ? ' wide' : ''}">
      <div class="cs-l">${left}</div>
      <div class="cs-r"><h4>${t('Specs')}</h4><dl>${rows.map(([a, b]) => { const live = k.liveRows && k.liveRows().find(r => r[0] === a); return `<dt data-k="${esc(a)}">${esc(t(a))}</dt><dd>${esc(live ? live[1] : b)}</dd>`; }).join('')}</dl>
        <div class="cs-acts">${(k.actions || []).filter(([, m, tab]) => SH.caps.os === 'windows' || actionThere(m, tab)).map(([label, m, tab, i], n) => `<button class="btn ${n ? 'sec' : 'pri'}" data-m="${m}" data-tab="${tab}">${ic(actIcon(i))}${esc(actLabel(label, m, tab))}</button>`).join('')}</div></div>
    </div>`;
}
function update() {
  if (!open) return; const k = CFG[open];
  if (k.big) { const [bv] = k.big(); const b = $('#csBig'); if (b && b.textContent !== String(bv)) b.textContent = bv; }
  if (k.title) { const tt = k.title(), h = $('#csTitle'); if (tt && h && h.textContent !== tt) h.textContent = tt; }
  if (k.liveRows) { const dds = $$('.cs-r dl dd', sheet), dts = $$('.cs-r dl dt', sheet);
    k.liveRows().forEach(([lab, val]) => { const i = dts.findIndex(d => d.dataset.k === lab); if (i >= 0 && dds[i].textContent !== val) dds[i].textContent = val; }); }
  if (k.listLive) { const L = k.list(); $$('.cs-list small', sheet).forEach((x, i) => { const s = L[i] && L[i][2]; if (s && x.textContent !== s) x.textContent = s; }); }
  if (k.stats) { const st = k.stats(); $$('.cs-stats b', sheet).forEach((b, i) => { const s = st[i]; if (s && b.textContent !== s[1]) b.textContent = s[1]; if (s && (s[2] || '') !== b.title) b.title = s[2] || ''; }); }
  lastTick = performance.now();
}
SH.tele.on(update);
function drawChart(t) {
  if (!open || !chart) return; const k = CFG[open].chart; const c = chart, r = c.getBoundingClientRect(); if (!r.width) return;
  const d = Math.min(2, devicePixelRatio || 1); if (c.width !== Math.round(r.width * d)) { c.width = Math.round(r.width * d); c.height = Math.round(r.height * d); }
  const ctx = c.getContext('2d'); ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, r.width, r.height);
  const data = (k.data ? k.data() : T.hist[k.key]).slice(-86); const mx = typeof k.max === 'function' ? k.max() : k.max; const max = mx || Math.max(1, ...data) * 1.15;
  const frac = state.settings.intensity === 'min' ? 0 : Math.min(1, (t - lastTick) / ((+state.settings.teleRate || 1000))); const step = r.width / (data.length - 3);
  const col = getComputedStyle(document.documentElement).getPropertyValue('--accent2').trim() || '#9ED6FF';
  ctx.strokeStyle = document.documentElement.dataset.mode === 'light' ? getComputedStyle(document.documentElement).getPropertyValue('--line').trim() : 'rgba(170,200,245,.07)'; for (let i = 1; i < 4; i++) { const y = Math.round(r.height * i / 4) + .5; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(r.width, y); ctx.stroke(); }
  ctx.beginPath(); data.forEach((val, i) => { const px = (i - 1 - frac) * step, py = r.height - 3 - Math.min(1, val / max) * (r.height - 10); i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); });
  ctx.strokeStyle = col; ctx.lineWidth = 1.8; ctx.lineJoin = 'round'; ctx.stroke();
  ctx.lineTo(r.width + step, r.height); ctx.lineTo(-step, r.height); ctx.closePath();
  const g = ctx.createLinearGradient(0, 0, 0, r.height); g.addColorStop(0, col + '44'); g.addColorStop(1, col + '00'); ctx.fillStyle = g; ctx.fill();
}
tickers.add((dt, t) => drawChart(t));

function findOrigin(id, given) {
  const ok = el => el && el.isConnected && el.getBoundingClientRect().width > 0;
  if (ok(given)) return given;
  const fromPointer = lastPointer && lastPointer.closest && lastPointer.closest(`[data-comp="${id}"]`);
  if (ok(fromPointer)) return fromPointer;
  return [...document.querySelectorAll(`#v-home [data-comp="${id}"]`)].find(ok) || null;
}
async function openComponent(id, given, opt) {
  if (!CFG[id]) { SH.go('monitor'); return; }
  if (open) close(true);
  if (id === 'gpu') gcard = (opt && opt.card) || ((SH.gpuSel && SH.gpuSel.chosen()) || {}).id || null;
  open = id; origin = findOrigin(id, given);
  sheet.innerHTML = await html(id); if (open !== id) return;
  chart = $('.cs-chart canvas', sheet); root.classList.add('on'); sheet.classList.toggle('wide', !!CFG[id].wide);
  if (id === 'cpu' && SH.cpuTemp) SH.cpuTemp.paint(true);
  const to = sheet.getBoundingClientRect();
  anim(scrim, [{ opacity: 0 }, { opacity: 1 }], { d: 260 });
  if (origin) {
    const from = origin.getBoundingClientRect();
    const dx = (from.left + from.width / 2) - (to.left + to.width / 2), dy = (from.top + from.height / 2) - (to.top + to.height / 2);
    anim(sheet, [{ transform: `translate3d(${dx}px,${dy}px,0) scale(${from.width / to.width},${from.height / to.height})`, opacity: .4, borderRadius: '30px' },
      { transform: 'none', opacity: 1, borderRadius: '24px' }], { d: 560, e: EASE.spring });
  } else anim(sheet, [{ transform: 'scale(.9)', opacity: 0, filter: 'blur(8px)' }, { transform: 'none', opacity: 1, filter: 'blur(0px)' }], { d: 420, e: EASE.spring });
  $$('.cs-h > *, .cs-l > *, .cs-r > *, .cs-scr', sheet).forEach((el, i) => anim(el, [{ opacity: 0, transform: 'translate3d(0,10px,0)' }, { opacity: 1, transform: 'none' }], { d: 440, delay: 150 + i * 35, e: EASE.spring }));
  const m = $('.cs-meter .bar>span', sheet); if (m) anim(m, [{ transform: 'scaleX(0)' }, { transform: `scaleX(${CFG[id].meter().v})` }], { d: 900, delay: 300 });
  if (origin) origin.style.visibility = 'hidden';
  if (id === 'display') refreshThumbs();
  setTimeout(() => { const x = $('.cs-x', sheet); x && x.focus({ preventScroll: true }); }, 50);
}
function close(instant) {
  if (!open) return; const was = origin; open = null; chart = null; clearTimeout(thumbTimer); thumbGen++;
  if (instant) { root.classList.remove('on'); if (was) was.style.visibility = ''; return; }
  anim(scrim, [{ opacity: 1 }, { opacity: 0 }], { d: 220 });
  $$('.cs-h, .cs-b', sheet).forEach(el => anim(el, [{ opacity: 1 }, { opacity: 0 }], { d: 120 }));
  let a;
  if (was && was.isConnected) {
    const to = sheet.getBoundingClientRect(), from = was.getBoundingClientRect();
    const dx = (from.left + from.width / 2) - (to.left + to.width / 2), dy = (from.top + from.height / 2) - (to.top + to.height / 2);
    a = anim(sheet, [{ transform: 'none', opacity: 1, borderRadius: '24px' }, { transform: `translate3d(${dx}px,${dy}px,0) scale(${from.width / to.width},${from.height / to.height})`, opacity: .3, borderRadius: '30px' }], { d: 380, e: EASE.out });
  } else a = anim(sheet, [{ transform: 'none', opacity: 1 }, { transform: 'scale(.94)', opacity: 0 }], { d: 220 });
  a.finished.then(() => { if (!open) { root.classList.remove('on'); $$('.cs-h, .cs-b', sheet).forEach(el => el.getAnimations().forEach(x => x.cancel())); } if (was) was.style.visibility = ''; }).catch(() => { if (was) was.style.visibility = ''; });
}
/* another card in the Graphics sheet: shown in its place, and on Home too (the setting homeGpu) */
async function showCard(id) {
  if (open !== 'gpu' || id === (gsel() || {}).id) return;
  gcard = id; if (SH.gpuSel) SH.gpuSel.pick(id);
  const body = await html('gpu'); if (open !== 'gpu') return;
  sheet.innerHTML = body; chart = $('.cs-chart canvas', sheet);
  $$('.cs-h > *, .cs-l > *, .cs-r > *', sheet).forEach((el, i) => anim(el, [{ opacity: 0, transform: 'translate3d(0,6px,0)' }, { opacity: 1, transform: 'none' }], { d: 320, delay: i * 25, e: EASE.spring }));
  SH.sound('tab_switch');
  const next = $('.cs-pick', sheet) || $('.cs-x', sheet); if (next) next.focus({ preventScroll: true });
}
root.addEventListener('click', e => {
  if (e.target === scrim || e.target.closest('.cs-x')) { close(); return; }
  const pk = e.target.closest('.cs-pick[data-card]'); if (pk) { showCard(pk.dataset.card); return; }
  /* the module it opens makes the sound (navigate), not the sheet closing on the way */
  const b = e.target.closest('[data-m]'); if (b) { SH.sound.claim(); close(); setTimeout(() => SH.go(b.dataset.m, { tab: b.dataset.tab }), 160 * SH.motion()); }
});
addEventListener('keydown', e => { if (open && e.key === 'Escape') { e.stopImmediatePropagation(); close(); } }, true);
SH.on('view', () => { if (open) close(true); });
SH.openComponent = openComponent;
SH.closeComponent = close;
})();
