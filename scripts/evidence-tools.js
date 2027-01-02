(() => {
  document.querySelectorAll('[data-cite]').forEach(button => {
    button.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.cite);
        button.textContent = 'Copied';
        setTimeout(() => { button.textContent = 'Copy reference'; }, 1800);
      } catch {
        window.prompt('Copy this version URL', button.dataset.cite);
      }
    });
  });
  const form = document.querySelector('.ledger form');
  if (!form) return;
  const [query, at] = form.querySelectorAll('input');
  const rows = [...document.querySelectorAll('article[data-ref]')];
  const params = new URLSearchParams(location.search);
  query.value = params.get('q') || '';
  at.value = params.get('at') || '';
  function filter() {
    const seen = new Set();
    const cutoff = at.value ? Date.parse(at.value + 'Z') : Infinity;
    const search = query.value.trim().toLowerCase();
    let count = 0;
    for (const row of rows) {
      const {ref, time} = row.dataset;
      row.hidden = seen.has(ref) || Date.parse(time) > cutoff;
      if (row.hidden) continue;
      seen.add(ref);
      row.hidden = !row.textContent.toLowerCase().includes(search);
      if (!row.hidden) count++;
    }
    document.querySelector('.ledger [aria-live]').textContent = count
      ? count + ' matching reports · Last recorded version per report'
      : 'No report matched at this time. Earlier coverage may be unavailable.';
    const state = new URLSearchParams();
    if (at.value) state.set('at', at.value);
    if (query.value) state.set('q', query.value);
    history.replaceState(null, '', location.pathname + (state.size ? '?' + state : ''));
  }
  form.addEventListener('input', filter);
  form.addEventListener('submit', event => { event.preventDefault(); filter(); });
  form.addEventListener('reset', () => setTimeout(filter, 0));
  filter();
})();
