(() => {
  const root = document.getElementById('registry');
  const find = selector => root.querySelector(selector);
  const controls = find('.tools');
  const query = find('input[type=search]');
  const maker = find('[name=maker]');
  const site = find('[name=site]');
  const many = find('[name=multiple]');
  const nav = find('nav');
  const [prev, next] = nav.querySelectorAll('button');
  const params = new URL(location.href).searchParams;
  const normalize = value => value.toLowerCase().replace(/[^a-z0-9]/g, '');
  const rows = [...find('.records').children].map(el => ({
    el, text: el.dataset.search.split('·').map(normalize).join(' '), sites: el.dataset.sites.split('|')
  }));
  query.value = params.get('q') || '';
  for (const select of [maker, site]) {
    select.value = params.get(select.name) || '';
    if (!select.value) select.selectedIndex = 0;
  }
  many.checked = params.get('multiple') === '1';
  const size = 20;
  let page = parseInt(params.get('page'), 10) || 1;
  function show(save = true) {
    const terms = query.value.trim().split(/\s+/).map(normalize);
    const matches = rows.filter(({el, text, sites}) =>
      (!maker.value || maker.value === el.dataset.maker) &&
      (!site.value || sites.includes(site.value)) &&
      (!many.checked || el.dataset.many === '1') &&
      terms.every(term => text.includes(term)));
    const n = matches.length;
    const pages = Math.ceil(n / size);
    page = Math.max(1, Math.min(page, pages));
    const start = (page - 1) * size;
    const visible = new Set(matches.slice(start, start + size));
    for (const row of rows) row.el.hidden = !visible.has(row);
    find('[role=status]').textContent = n ?
      `${start + 1}–${Math.min(start + size, n)} of ${n} airframe${n === 1 ? '' : 's'}` : '0 airframes';
    find('.empty').hidden = n !== 0;
    nav.hidden = pages < 2;
    prev.disabled = page === 1;
    next.disabled = page >= pages;
    find('nav span').textContent = `Page ${page} of ${pages}`;
    if (!save) return;
    const url = new URL(location.href);
    const values = {q: query.value.trim(), maker: maker.value, site: site.value,
      multiple: many.checked && '1', page: page > 1 && page};
    for (const [key, value] of Object.entries(values)) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    history.replaceState(history.state, '', url);
  }
  controls.addEventListener('input', () => { page = 1; show(); });
  find('.reset').onclick = () => {
    query.value = maker.value = site.value = '';
    many.checked = false;
    page = 1;
    show();
    query.focus();
  };
  for (const button of [prev, next]) {
    button.onclick = () => {
      page += button === prev ? -1 : 1;
      show();
      find('.records a:not([hidden])').focus({preventScroll:true});
      controls.scrollIntoView();
    };
  }
  controls.hidden = false;
  show(false);
})();
