"""Exercise opt-in on a synthetic page. Intercept measurements before transmission."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright
from pages_analytics import ASSET, LOADER, CONTAINER, ID

requests = []
views = []
events = []
here = Path(__file__).parent
board = (here / "personal.html").read_text()
fixture = """<script type="application/json" id="catalogue">
{"site/demo":{"kind":"Airports","title":"PrivateExample","extra":"CODE","available":true,
"flags":[],"url":"/demo/","day":"2026-01-01","snapshot":{"tests":1,"active":1},"trend":[1]}}
</script><script defer src="/personal.js"></script>"""
origin = "https://airframe-flow.com/"


def intercept(route):
    req = route.request
    url = urlsplit(req.url)
    if req.url == origin:
        return route.fulfill(content_type="text/html", body=f"""<meta name="viewport" content="width=device-width">
                             <style>body{{padding-bottom:350px}}[hidden]{{display:none!important}}</style>
                             <body>{board}{fixture}{LOADER}</body>""")
    if req.url == origin + "personal.js":
        return route.fulfill(path=here / "personal.js", content_type="application/javascript")
    if req.url == origin + ASSET:
        return route.fulfill(path=Path(__file__).with_name("pages_analytics.js"),
                             content_type="application/javascript")
    if url.hostname == "www.googletagmanager.com" and url.path in ("/gtm.js", "/gtag/js"):
        if req.resource_type == "script":
            requests.append(req.url)
            return route.continue_()
    # Do not let the probe send any analytics hits, pixels or beacons.
    if url.path.endswith("/collect"):
        # GA4 can batch several events into one newline-delimited payload.
        for line in (req.post_data or "").splitlines() or [""]:
            query = parse_qs(url.query + "&" + line)
            if ID not in query.get("tid", []):
                continue
            name = query.get("en", [""])[0]
            if name == "page_view":
                views.append(ID)
            if name.startswith("dashboard_"):
                events.append((name, query))
        return route.fulfill(status=204)
    return route.abort()


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    page = browser.new_page(service_workers="block", viewport={"width": 320, "height": 700})
    page.route("**/*", intercept)
    page.on("response", lambda r: print(urlsplit(r.url).path, r.status)
            if r.url in requests else None)
    page.goto(origin)
    follow = page.locator('[data-key="site/demo"]')
    follow.press("Enter")
    page.wait_for_timeout(500)
    if requests or views:
        raise RuntimeError("Tag fired before user choice")
    panel = page.get_by_role("region", name="Optional analytics")
    decline = panel.get_by_role("button", name="Decline")
    accept = panel.get_by_role("button", name="Accept")
    left, right = decline.bounding_box(), accept.bounding_box()
    if left["y"] != right["y"] or left["x"] + left["width"] > right["x"]:
        raise RuntimeError("Consent buttons should share a row without overlapping")
    decline.click()
    panel.wait_for(state="hidden", timeout=1000)
    page.reload()
    follow.click()
    if requests or views or events or panel.is_visible():
        raise RuntimeError("Decline must persist without loading the tag")
    page.evaluate("localStorage.clear()")
    page.reload()
    accept.click()
    panel.wait_for(state="hidden", timeout=1000)
    follow.click()
    page.fill("#picker input", "PrivateExample")
    page.wait_for_timeout(8000)
    names = [name for name, _ in events]
    for action in ("dashboard_view", "dashboard_follow", "dashboard_search"):
        if names.count(action) != 1:
            raise RuntimeError(f"Expected one {action}, got {names}")
    if "PrivateExample" in str(events) or "site/demo" in str(events):
        raise RuntimeError("Search or watchlist data in GA4 payload")
    if not any(row.get("ep.record_type") == ["airport"] for _, row in events):
        raise RuntimeError("Missing dashboard record category")
    print(f"{CONTAINER} loads: {sum(CONTAINER in url for url in requests)}")
    print(f"Intercepted {len(views)} page views for {ID}")
    if sum(CONTAINER in url for url in requests) != 1 or len(views) != 1:
        raise RuntimeError("Expected one container request and one GA4 page view")
    browser.close()
