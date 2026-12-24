import { register, derive } from '../engine.js';

register({
  mount: '#whatif',
  init(el, config) {
    el.innerHTML = `<h3>What if borrowing changed?</h3>
      <label>Change in yearly borrowing: <b></b><br><input type="range" min="-50" max="50" step="5" value="0" style="width:100%"></label>
      <p></p>`;
    const input = el.querySelector('input');
    const show = () => {
      const now = derive(config);
      const year = now.perSecondRaw * 31536000 * (1 + input.value / 100);
      el.querySelector('b').textContent = input.value + '%';
      el.querySelector('p').textContent = `In one year the debt would be about K${((now.total + year) / 1e12).toFixed(2)}tn. This is a simple illustration, not a forecast.`;
    };
    input.addEventListener('input', show);
    show();
  }
});
