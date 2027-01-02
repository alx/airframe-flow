(() => {
  const storageKey = 'airframe-flow:watchlist:v1';
  const labels = {
    p7: '7-day delivery estimate', p14: '14-day delivery estimate', p30: '30-day delivery estimate',
    reg: 'Registration', address: 'ICAO24', calls: 'Callsigns', site: 'Site',
    active: 'Open cases', aged: 'Over 30 days', tests: 'Candidate flights',
    entrants: 'Cumulative entries', exits: 'Cumulative departures'
  };
  const date = stamp => new Date(stamp + 'T00:00:00Z').toLocaleDateString('en-GB',
    {day:'numeric', month:'short', year:'numeric', timeZone:'UTC'});
  const byId = id => document.getElementById(id);
  const recordButton = byId('follow-record');
  const board = byId('personal');
  const home = byId('my-watch');
  const kinds = {Aircraft:'aircraft', Airports:'airport', Programmes:'programme'};
  let updateCount;
  function track(action, source, kind, updates, results) {
    window.afDashboardEvent?.(action, source, kind, saved.size, updates, results);
  }
  let viewed = false;
  function impression() {
    if (viewed || !window.afDashboardEvent) return;
    if (board) track('view', 'dashboard', null, updateCount);
    else if (home && updateCount > 0) track('badge_view', 'home', null, updateCount);
    else return;
    viewed = true;
  }
  window.addEventListener('af:analytics-ready', impression);
  let feed;
  async function badge() {
    updateCount = 0;
    home.textContent = 'My dashboard';
    if (!saved.size) return;
    try {
      feed ||= fetch(home.dataset.feed).then(response => response.json());
      const records = new Map(Object.entries(await feed));
      const count = [...saved].filter(([key, old]) => changes(records.get(key),old).length).length;
      updateCount = count;
      impression();
      if (count) home.textContent += ' · ' + count + (count === 1 ? ' update' : ' updates');
    } catch { feed = null; }
  }
  let saved = new Map();
  let temporary = false;
  function warn() {
    temporary = true;
    if (board) byId('save-warning').hidden = false;
    if (recordButton) recordButton.parentElement.querySelector('small').textContent =
      'Storage unavailable. This selection cannot be saved.';
  }
  function load() {
    try {
      const pairs = JSON.parse(localStorage.getItem(storageKey) || '[]');
      const valid = Array.isArray(pairs) && pairs.every(pair =>
        Array.isArray(pair) && typeof pair[0] === 'string' && pair[1]?.title &&
        pair[1].snapshot && /^\d{4}-\d{2}-\d{2}$/.test(pair[1].day));
      if (valid) saved = new Map(pairs);
    } catch { warn(); }
  }
  function persist() {
    try {
      if (saved.size) localStorage.setItem(storageKey, JSON.stringify([...saved]));
      else localStorage.removeItem(storageKey);
    } catch { warn(); }
  }
  function baseline(item) {
    return {title:item.title, day:item.day, snapshot:item.snapshot, available:item.available};
  }
  function toggle(key, item, source) {
    if (!temporary) load();
    const removing = saved.has(key);
    if (removing) saved.delete(key);
    else saved.set(key, baseline(item));
    persist();
    if (!temporary) {
      const kind = {site:'airport', family:'programme', airframes:'aircraft'}[key.split('/')[0]];
      track(removing ? 'unfollow' : 'follow', source, kind);
    }
    refresh();
  }
  function refresh() {
    if (recordButton) {
      const following = saved.has(recordButton.dataset.key);
      recordButton.textContent = following ? '✓ Following' : '+ Follow';
      recordButton.setAttribute('aria-pressed', String(following));
    }
    if (board) render();
    if (home) badge();
  }
  function sync() {
    if (!temporary) load();
    refresh();
  }
  window.addEventListener('storage', event => {
    if (event.key === storageKey || event.key === null) sync();
  });
  window.addEventListener('pageshow', event => { if (event.persisted) sync(); });
  if (recordButton) {
    recordButton.hidden = false;
    recordButton.onclick = () => toggle(recordButton.dataset.key, JSON.parse(recordButton.dataset.record),
      recordButton.dataset.key.startsWith('site/') ? 'airport' : 'profile');
    sync();
  }
  if (home) {
    sync();
    home.addEventListener('click', () => track('open', 'home', null, updateCount));
  }
  if (!board) return;
  const items = new Map(Object.entries(JSON.parse(byId('catalogue').textContent)));
  const query = board.querySelector('input');
  const categories = [...board.querySelectorAll('.filters button')];
  let category = 'Airports';
  let limit = 12;
  function element(parent, tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  }
  function link(parent, item) {
    const a = element(parent, 'a', item.title);
    a.href = item.url;
    const source = parent.closest('#news') ? 'updates' : parent.closest('#tiles') ? 'following' : 'catalogue';
    a.addEventListener('click', () => track('item_open', source, kinds[item.kind]));
    return a;
  }
  function changes(item, prior) {
    if (!item || item.day < prior.day) return [];
    if (!item.available) return prior.available ? ['Coverage is limited. Comparisons paused.'] : [];
    if (!prior.available) return ['Observation coverage restored'];
    const notes = [];
    for (const [key, value] of Object.entries(item.snapshot)) {
      const old = prior.snapshot[key];
      if (value != null && old != null && value !== old)
        notes.push(labels[key] + ': ' + old + ' → ' + value);
    }
    if (item.history) {
      const recent = Object.entries(item.history).filter(([stamp]) => stamp > prior.day);
      const gap = (Date.parse(item.day) - Date.parse(prior.day)) / 86400000;
      const totals = [0,0,0,0];
      let partial = recent.length < gap;
      for (const [,row] of recent) {
        if (!row || row.includes(null)) partial = true;
        if (row) row.forEach((v,i) => { totals[i] += v || 0; });
      }
      const flows = ['entries','returns','outbound flights'].map((name,i) =>
        totals[i+1] ? name + ': ' + totals[i+1] : '').filter(Boolean);
      if (totals[0] && (recent.length > 1 || item.snapshot.tests === prior.snapshot.tests))
        notes.push('Candidate flights since review: ' + totals[0]);
      if (flows.length) notes.push('Observed ' + flows.join(' · '));
      if (partial) notes.push('Partial interval — some dates or measures unavailable');
    }
    if (item.day > prior.day && !notes.length && item.kind === 'Aircraft')
      notes.push('New dated observation');
    return notes;
  }
  function describe(item) {
    if (!item.available) return 'Figures unavailable';
    const s = item.snapshot;
    if (item.kind === 'Aircraft') return s.reg + ' · ' + s.address +
      [7,14,30].map(h => s['p'+h] ? ' · ' + h + 'd ' + s['p'+h] : '').join('');
    if (item.kind === 'Airports') return (s.tests ?? '—') + ' candidate flights · ' + (s.active ?? '—') + ' open';
    return (s.active ?? '—') + ' open · ' + (s.aged ?? '—') + ' over 30 days';
  }
  function tile(key, item, prior) {
    const box = element(byId('tiles'), 'div', null, 'tile');
    element(box, 'small', item ? item.extra + ' · ' + date(item.day) : 'Unavailable in this edition');
    if (item) {
      link(box, item);
      element(box, 'p', describe(item));
      if (item.trend) {
        const trend = element(box, 'div', null, 'trend');
        const peak = Math.max(1, ...item.trend);
        const text = 'Last 7 days: ' + item.trend.map(n => n ?? 'unavailable').join(', ');
        trend.setAttribute('role','img');
        trend.setAttribute('aria-label', text);
        trend.title = text;
        for (const value of item.trend) {
          const line = element(trend, 'span', null, value == null ? 'gap' : '');
          line.style.height = (value == null ? 100 : Math.max(5, 100*value/peak)) + '%';
        }
        element(box,'small','Candidate flights · 7 days');
      }
      if (item.flags.length) element(box, 'small', item.flags.join(' · '), 'flags');
      if (item.day < prior.day) element(box, 'small', 'Older edition · comparison paused');
    } else element(box, 'strong', prior.title);
    const remove = element(box, 'button', 'Remove');
    remove.setAttribute('aria-label', 'Remove ' + prior.title);
    remove.onclick = () => toggle(key, item || prior, 'following');
  }
  function render() {
    const news = byId('news');
    news.replaceChildren();
    byId('tiles').replaceChildren();
    const seen = [];
    for (const [key, prior] of saved) {
      const item = items.get(key);
      tile(key, item, prior);
      const notes = changes(item, prior);
      if (!notes.length) continue;
      seen.push(key);
      const entry = element(news, 'div', null, 'event');
      link(entry, item);
      element(entry, 'small', prior.day === item.day ? 'Revised · ' + date(item.day) :
        date(prior.day) + ' – ' + date(item.day));
      for (const note of notes) element(entry, 'p', note);
      if (item.flags.length) element(entry, 'small', item.flags.join(' · '), 'flags');
    }
    updateCount = seen.length;
    const empty = !saved.size;
    byId('following').hidden = byId('updates').hidden = empty;
    byId('review').hidden = !seen.length;
    byId('summary').textContent = empty ? '' : saved.size + ' followed · ' + seen.length + ' with updates';
    if (!seen.length) element(news, 'p', 'No new changes to review. Check back after the next data release.');
    byId('review').onclick = () => {
      if (!temporary) load();
      for (const key of seen) {
        const old = saved.get(key), item = items.get(key);
        if (old && old.day <= item.day) saved.set(key, baseline(item));
      }
      persist();
      if (!temporary) track('review', 'updates', null, seen.length);
      render();
    };
    results();
  }
  function results() {
    const norm = text => text.toLowerCase().replace(/[^a-z0-9]/g, '');
    const terms = query.value.trim().split(/\s+/).map(norm);
    const list = [...items].filter(([,item]) => item.kind === category &&
      terms.every(term => [item.title,item.extra,...(item.aliases || [])].some(v => norm(v).includes(term))));
    const parent = byId('results');
    parent.replaceChildren();
    byId('matches').textContent = list.length ? list.length + ' results' : 'No matches. Try another identifier or category.';
    byId('more').hidden = list.length <= limit;
    for (const [key, item] of list.slice(0,limit)) {
      const box = element(parent,'div',null,'choice');
      const content = element(box,'div');
      link(content,item);
      element(content,'small',[item.extra,describe(item),date(item.day),...item.flags].join(' · '));
      const button = element(box,'button',saved.has(key) ? '✓ Following' : '+ Follow');
      button.dataset.key = key;
      button.setAttribute('aria-pressed',String(saved.has(key)));
      button.setAttribute('aria-label','Follow ' + item.title);
      button.onclick = () => {
        const top = button.getBoundingClientRect().top;
        toggle(key,item,'catalogue');
        const next = [...parent.querySelectorAll('button')].find(b => b.dataset.key === key);
        if (next) {
          window.scrollBy(0, next.getBoundingClientRect().top - top);
          next.focus({preventScroll:true});
        }
      };
    }
    return list.length;
  }
  let searchTimer;
  categories.forEach((button,i) => button.onclick = () => {
    clearTimeout(searchTimer);
    if (category !== button.textContent) track('category', 'catalogue', kinds[button.textContent]);
    category = button.textContent;
    for (const b of categories) b.setAttribute('aria-pressed',String(b === button));
    query.value = '';
    query.placeholder = ['Search airport or code','Search programme or site','MSN, registration, ICAO24 or callsign'][i];
    limit = 12;
    results();
  });
  query.oninput = () => {
    clearTimeout(searchTimer);
    limit = 12;
    const count = results();
    if (query.value.trim() && window.afDashboardEvent)
      searchTimer = setTimeout(() => track('search', 'catalogue', kinds[category], null, count), 600);
  };
  byId('more').onclick = () => { limit += 12; results(); track('show_more', 'catalogue', kinds[category]); };
  byId('add-items').onclick = () => { track('add', 'following'); byId('picker').scrollIntoView(); query.focus({preventScroll:true}); };
  board.hidden = false;
  sync();
  impression();
})();
