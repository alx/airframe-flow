(() => {
  // Days are relative to 1 March. Day 32 is 1 April.
  const aircraft = [
    { type: 'A321neo', due: 6, baseline: 4, millions: 52, rent: 12800 },
    { type: 'A220-300', due: 14, baseline: 18, millions: 34, rent: 8900 },
    { type: 'A350-900', due: 22, baseline: 15, millions: 118, rent: 31200 },
    { type: 'A320neo', due: 29, baseline: 31, millions: 46, rent: 11300 }
  ];
  const el = id => document.getElementById(id);
  const money = n => '$' + n.toLocaleString('en-US');
  const date = day => day <= 31 ? day + ' Mar' : day <= 61 ? (day - 31) + ' Apr' : (day - 61) + ' May';
  const lines = aircraft.map((a, i) => {
    const row = document.createElement('details');
    row.innerHTML = `<summary><b>AF-0${i + 1} · ${a.type}</b><span>Due ${date(a.due)}</span>
      <span></span><strong></strong></summary>
      <p>Baseline ${date(a.baseline)} · ${money(a.millions)}m financed · ${money(a.rent)} daily rent</p><p></p>`;
    el('rows').append(row);
    return row;
  });
  function render() {
    const days = Number(el('slip').value);
    let late = 0, capital = 0, deferred = 0;
    el('days').value = days;
    aircraft.forEach((a, i) => {
      const row = lines[i];
      const arrival = a.baseline + days;
      const delay = Math.max(0, arrival - a.due);
      const missed = Math.max(0, Math.min(32, arrival) - a.due);
      if (delay) { late++; capital += a.millions; }
      deferred += missed * a.rent;
      row.querySelector('span:last-of-type').textContent = 'Arrival ' + date(arrival);
      row.querySelector('strong').textContent = delay ? delay + (delay === 1 ? ' day late' : ' days late') : 'On time';
      row.classList.toggle('late', delay > 0);
      row.lastElementChild.textContent = missed + ' missed March days · ' + money(missed * a.rent) + ' deferred';
    });
    el('late').textContent = late + ' / ' + aircraft.length;
    el('capital').textContent = money(capital) + 'm';
    el('rent').textContent = money(deferred);
  }
  el('slip').addEventListener('input', render);
  document.querySelectorAll('.demo [data-days]').forEach(button => {
    button.addEventListener('click', () => { el('slip').value = button.dataset.days; render(); });
  });
  render();
})();
