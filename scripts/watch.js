(() => {
  const watch = document.querySelector('#watch');
  const select = watch.querySelector('select');
  const url = new URL(location.href);
  select.value = url.searchParams.get('airport') || 'all';
  if (!select.value) select.value = 'all';
  function show() {
    for (const panel of watch.querySelectorAll('.edition')) {
      panel.hidden = panel.dataset.airport !== select.value;
    }
  }
  show();
  select.hidden = false;
  select.addEventListener('change', () => {
    show();
    const next = new URL(location.href);
    if (select.value === 'all') next.searchParams.delete('airport');
    else next.searchParams.set('airport', select.value);
    history.replaceState(history.state, '', next);
  });
  function reveal() {
    const target = document.getElementById(location.hash.slice(1));
    const report = target?.closest('details.report');
    if (report) {
      report.open = true;
      target.scrollIntoView();
    }
  }
  window.addEventListener('hashchange', reveal);
  reveal();
})();
