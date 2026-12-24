// One store: loads config.json, derives numbers, fills [data-bind], runs widgets.
const widgets = [];
export const register = w => widgets.push(w);

export function derive(c, now = Date.now()) {
  const perSecond = c.debt.annual_borrowing_kwacha / 31536000;
  const total = c.debt.base_kwacha + (now - Date.parse(c.debt.base_date)) / 1000 * perSecond;
  return {
    debtClock: (total / 1e12).toFixed(6),
    baseTn: 'K' + (c.debt.base_kwacha / 1e12).toFixed(2) + 'tn',
    perSecond: 'K' + Math.round(perSecond).toLocaleString('en'),
    perDay: 'K' + (perSecond * 86400 / 1e9).toFixed(1) + 'bn',
    perPerson: 'K' + (total / c.population / 1e6).toFixed(3) + 'm',
    population: c.population / 1e6 + 'm',
    debtGdp: c.debt_gdp_pct + '%',
    interestShare: c.interest_share_pct + '%',
    borrowingTn: 'K' + (c.debt.annual_borrowing_kwacha / 1e12).toFixed(2) + 'tn',
    total, perSecondRaw: perSecond
  };
}

function render(values) {
  document.querySelectorAll('[data-bind]').forEach(el => {
    const v = values[el.dataset.bind];
    if (v !== undefined && el.textContent !== v) el.textContent = v;
  });
}

export async function start() {
  const res = await fetch('config.json', { cache: 'no-cache' });
  if (!res.ok) return; // the baked-in HTML values stay on screen
  const config = await res.json();
  for (const w of widgets) {
    const el = document.querySelector(w.mount);
    if (el) w.init(el, config);
  }
  const tick = () => render(derive(config));
  tick();
  setInterval(tick, 100);
}
