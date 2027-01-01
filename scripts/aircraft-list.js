(() => {
  const host = document.querySelector('[data-dashboard="aircraft"]');
  if (!host) return;
  function enhance(row) {
    if (row.tagName !== 'TR' || row.cells.length !== 9 || row.dataset.ready) return;
    const table = row.closest('table');
    if (!table || table.classList.contains('compare-table') || !table.tHead) return;
    const headers = table.tHead.rows[0].cells;
    if (headers[3]?.textContent.trim() !== 'Callsign') return;
    Array.from(row.cells).forEach((cell, i) => { cell.dataset.label = headers[i].textContent; });
    const cell = row.cells[3];
    const calls = cell.textContent.split('|').filter(Boolean);
    if (calls.length > 1) {
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = calls.length + ' callsigns';
      details.append(summary, calls.join(' · '));
      cell.replaceChildren(details);
    }
    row.dataset.ready = 'true';
  }
  // The publisher builds the table asynchronously and replaces its rows on search.
  function scan(node) {
    if (node.nodeType !== 1) return;
    if (node.tagName === 'TR') enhance(node);
    else node.querySelectorAll('tbody tr').forEach(enhance);
  }
  scan(host);
  new MutationObserver(changes => {
    for (const change of changes) change.addedNodes.forEach(scan);
  }).observe(host, {childList:true, subtree:true});
})();
