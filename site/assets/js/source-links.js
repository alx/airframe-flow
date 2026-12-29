// Cover prebuilt releases, raw HTML and links created by the dashboards.
(() => {
  const clean = host => host.toLowerCase().replace(/^www\./, "");
  const internal = new Set([clean(location.hostname), "airframe-flow.com"]);
  function decorate(link) {
    if (!(link instanceof HTMLAnchorElement) || link.hasAttribute("data-source-link") ||
        link.matches(".site-nav a.sample-primary") ||
        !["http:", "https:"].includes(link.protocol) || !link.hostname ||
        !link.textContent.trim()) return;
    const host = clean(link.hostname);
    if (internal.has(host)) return;
    const domain = document.createElement("span");
    domain.className = "source-domain";
    domain.textContent = "[" + host + "]";
    link.setAttribute("data-source-link", "true");
    link.append(" ", domain);
  }
  function scan(node) {
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.matches("a[href]")) decorate(node);
    else if (node.childElementCount) node.querySelectorAll("a[href]").forEach(decorate);
  }
  scan(document.body);
  const dashboard = document.querySelector("#dashboard, .briefing, #landing, #detail");
  if (dashboard) {
    new MutationObserver(records => {
      for (const record of records) record.addedNodes.forEach(scan);
    }).observe(dashboard, { childList: true, subtree: true });
  }
})();
