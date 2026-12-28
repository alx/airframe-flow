(() => {
  const id = document.currentScript.dataset.measurement;
  const container = document.currentScript.dataset.container;
  const key = "airframe-flow:analytics:v1";
  const lifetime = 180 * 86400;
  let active = false;

  function choice() {
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (saved && saved.until > Date.now() && typeof saved.allow === "boolean") {
        return saved.allow;
      }
    } catch { /* No persistent storage. Ask again on the next page. */ }
    return null;
  }

  function start() {
    if (active) return;
    active = true;
    window.dataLayer = window.dataLayer || [];
    const gtag = window.gtag = function () { window.dataLayer.push(arguments); };
    gtag("consent", "default", {
      analytics_storage: "granted", ad_storage: "denied",
      ad_user_data: "denied", ad_personalization: "denied"
    });
    gtag("js", new Date());
    gtag("set", {
      allow_google_signals: false,
      allow_ad_personalization_signals: false,
      cookie_expires: lifetime,
      cookie_update: false
    });
    window.dataLayer.push({"gtm.start": Date.now(), event: "gtm.js"});
    const tag = document.createElement("script");
    tag.async = true;
    tag.src = "https://www.googletagmanager.com/gtm.js?id=" + container;
    document.head.append(tag);
  }

  function stop() {
    window["ga-disable-" + id] = true;
    for (const cookie of document.cookie.split(";")) {
      const name = cookie.trim().split("=")[0];
      if (!/^_ga(_[a-zA-Z0-9]+)?$/.test(name)) continue;
      for (const domain of ["", "; Domain=airframe-flow.com"]) {
        document.cookie = name + "=; Max-Age=0; Path=/" + domain;
      }
    }
    if (active) location.reload();
  }

  const settings = document.getElementById("analytics-choice");
  const panel = document.createElement("section");
  panel.setAttribute("aria-label", "Optional analytics");
  panel.style.cssText = "position:fixed;bottom:12px;right:12px;z-index:10000;box-sizing:border-box;width:min(380px,calc(100% - 24px));max-height:70vh;overflow:auto;background:white;color:#16304a;padding:16px;border:1px solid #90a5ba;border-radius:8px;box-shadow:0 3px 20px #0002;font:15px/1.45 system-ui";
  panel.innerHTML = '<strong>Optional analytics</strong><p style="margin:6px 0 12px;color:inherit">May we use Google Analytics cookies to measure visits and page use? You can change your choice in the privacy notice. <a style="color:inherit;text-decoration:underline" href="/toulouse/privacy/">Privacy notice</a></p>';
  for (const allow of [false, true]) {
    const button = document.createElement("button");
    button.textContent = allow ? "Accept" : "Decline";
    button.style.cssText = "width:48%;margin:1%;padding:10px 0;background:#16304a;color:white;border:0;border-radius:4px;cursor:pointer;font:inherit";
    button.onclick = () => {
      try {
        localStorage.setItem(key, JSON.stringify({allow, until: Date.now() + lifetime * 1000}));
      } catch { /* Apply the choice for this page only. */ }
      panel.hidden = true;
      if (allow) start();
      else stop();
    };
    panel.append(button);
  }
  if (settings) settings.onclick = () => {
    panel.hidden = false;
    panel.querySelector("button").focus();
  };
  document.body.append(panel);
  const saved = choice();
  panel.hidden = saved !== null;
  if (saved) start();
  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) location.reload();
  });
})();
