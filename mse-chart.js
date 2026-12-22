/* Chart engine for mse.html. Data: data/charts.json (see scripts/build_charts.py). */
(function () {
  const RANGES = [['6M', 6], ['1Y', 12], ['2Y', 24], ['3Y', 36], ['5Y', 60], ['10Y', 120], ['All', 0]];
  const $ = id => document.getElementById(id);
  const st = { t: null, months: 0, type: 'area', ma: false, log: false, compare: '' };
  let data = {}, chart = null;
  const ready = fetch('data/charts.json', { cache: 'no-cache' }).then(r => r.json()).then(j => data = j.tickers);
  const no = d => +d.slice(0, 4) * 12 + +d.slice(5, 7);
  const money = v => 'K' + v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  const pct = v => (v > 0 ? '+' : '') + v.toFixed(1) + '%';
  const all = t => (data[t] ? data[t].points : []).map(([time, value]) => ({ time, value }));
  const slice = (p, m) => m && p.length ? p.filter(x => no(x.time) >= no(p[p.length - 1].time) - m) : p;
  // one slot per month, so distance on screen equals elapsed time
  function slots(p) {
    const by = new Map(p.map(x => [no(x.time), x])), out = [];
    for (let n = no(p[0].time); n <= no(p[p.length - 1].time); n++) {
      const y = Math.floor((n - 1) / 12), m = n - y * 12;
      out.push(by.get(n) || { time: y + '-' + String(m).padStart(2, '0') + '-01' });
    }
    return out;
  }
  function controls(full) {
    const span = full.length ? no(full[full.length - 1].time) - no(full[0].time) : 0;
    if (st.months > span) st.months = 0;
    const btn = (attr, label, on, off) => `<button class="range-btn${on ? ' active' : ''}" ${attr}${off ? ' disabled' : ''}>${label}</button>`;
    $('chartRanges').innerHTML = RANGES.map(([l, m]) => btn(`data-m="${m}"`, l, m === st.months, m > span || !full.length)).join('');
    $('chartTools').innerHTML = [['area', 'Area'], ['line', 'Line'], ['base', 'Baseline']].map(([k, l]) => btn(`data-type="${k}"`, l, st.type === k)).join('')
      + btn('data-tog="ma"', '12M average', st.ma) + btn('data-tog="log"', 'Log', st.log)
      + `<select class="range-btn" id="cmp"><option value="">Compare…</option>${Object.keys(data).filter(t => t !== st.t).map(t => `<option${t === st.compare ? ' selected' : ''}>${t}</option>`).join('')}</select>`;
    $('cmp').onchange = e => { st.compare = e.target.value; draw(); };
  }
  function draw() {
    const box = $('chartContainer'), full = all(st.t);
    if (chart) { chart.remove(); chart = null; }
    controls(full);
    $('chartStats').innerHTML = $('chartLegend').innerHTML = '';
    let p = slice(full, st.months);
    if (p.length < 2) { box.innerHTML = '<div class="loading" style="height:100%">No checked price history for this stock yet</div>'; $('chartNote').textContent = ''; return; }
    box.innerHTML = '';
    const css = getComputedStyle(document.documentElement), c = n => css.getPropertyValue(n).trim();
    chart = LightweightCharts.createChart(box, {
      autoSize: true,
      layout: { background: { color: c('--surface') }, textColor: c('--muted') },
      grid: { vertLines: { visible: false }, horzLines: { color: c('--border') } },
      rightPriceScale: { borderVisible: false, mode: st.compare ? 2 : st.log ? 1 : 0 },
      timeScale: { borderVisible: false, minBarSpacing: 0.5 },
      crosshair: { mode: 1 },
      handleScroll: { vertTouchDrag: false }
    });
    let other = st.compare ? all(st.compare) : [];
    if (st.compare) {  // both lines start at the first shared month
      const from = Math.max(no(p[0].time), no(other[0].time));
      p = p.filter(x => no(x.time) >= from);
      other = other.filter(x => no(x.time) >= from && no(x.time) <= no(p[p.length - 1].time));
    }
    const up = p[p.length - 1].value >= p[0].value, col = up ? c('--green') : c('--red');
    const fmt = { priceFormat: { type: 'price', precision: 2, minMove: 0.01 } };
    let main;
    if (st.compare || st.type === 'line') main = chart.addLineSeries({ ...fmt, color: col, lineWidth: 2 });
    else if (st.type === 'base') main = chart.addBaselineSeries({ ...fmt, baseValue: { type: 'price', price: p[0].value } });
    else main = chart.addAreaSeries({ ...fmt, lineColor: col, topColor: col + '55', bottomColor: col + '05', lineWidth: 2 });
    main.setData(slots(p));
    if (other.length > 1) chart.addLineSeries({ color: c('--amber'), lineWidth: 2 }).setData(slots(other));
    if (st.ma && !st.compare) {
      const avg = full.map(x => { const w = full.filter(y => no(y.time) <= no(x.time) && no(y.time) > no(x.time) - 12); return { time: x.time, value: w.reduce((s, y) => s + y.value, 0) / w.length, n: w.length }; })
        .filter(x => x.n >= 9 && no(x.time) >= no(p[0].time));
      if (avg.length > 1) chart.addLineSeries({ color: c('--purple'), lineWidth: 1, priceLineVisible: false }).setData(slots(avg));
    }
    chart.timeScale().fitContent();
    const legend = x => $('chartLegend').innerHTML = `<b>${money(x.value)}</b> <span style="color:${x.value >= p[0].value ? c('--green') : c('--red')}">${pct((x.value / p[0].value - 1) * 100)}</span> <small>${x.time.slice(0, 7)}${st.compare ? ' · amber: ' + st.compare : ''}</small>`;
    legend(p[p.length - 1]);
    chart.subscribeCrosshairMove(e => { const v = e.time && e.seriesData.get(main); legend(v && v.value != null ? { time: String(e.time.year ? e.time.year + '-' + String(e.time.month).padStart(2, '0') : e.time), value: v.value } : p[p.length - 1]); });
    let peak = 0, dd = 0;
    p.forEach(x => { peak = Math.max(peak, x.value); dd = Math.min(dd, x.value / peak - 1); });
    const ret = p[p.length - 1].value / p[0].value - 1, yrs = (no(p[p.length - 1].time) - no(p[0].time)) / 12;
    const vals = p.map(x => x.value);
    $('chartStats').innerHTML = [['Return', pct(ret * 100)], ['Per year', yrs >= 1 ? pct((Math.pow(1 + ret, 1 / yrs) - 1) * 100) : '—'],
      ['High', money(Math.max(...vals))], ['Low', money(Math.min(...vals))], ['Worst fall', pct(dd * 100)]]
      .map(([k, v]) => `<div class="stat"><div class="stat-label">${k}</div><b>${v}</b></div>`).join('');
    const d = data[st.t];
    $('chartNote').textContent = `Month-level nominal prices to ${p[p.length - 1].time.slice(0, 7)}, not split or dividend adjusted.`
      + (d.latest ? ` Latest checked quote: ${money(d.latest[1])} (${d.latest[0]}).` : '') + (d.flag ? ` Newer data held for review (${d.flag}).` : '');
  }
  document.addEventListener('click', e => {
    const b = e.target.closest('#chartRanges button, #chartTools button');
    if (!b || !st.t) return;
    if (b.dataset.m !== undefined) st.months = +b.dataset.m;
    if (b.dataset.type) st.type = b.dataset.type;
    if (b.dataset.tog) st[b.dataset.tog] = !st[b.dataset.tog];
    draw();
  });
  $('themeBtn').addEventListener('click', () => setTimeout(() => st.t && draw()));
  window.MSEChart = { show(t) { st.t = t; st.compare = ''; ready.then(draw).catch(() => $('chartNote').textContent = 'Chart data failed to load.'); } };
})();
