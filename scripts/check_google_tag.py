"""Exercise opt-in on a synthetic page. Intercept measurements before transmission."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright
from pages_analytics import LOADER, CONTAINER, ID

requests = []
views = []
origin = "https://airframe-flow.com/"


def intercept(route):
    req = route.request
    url = urlsplit(req.url)
    if req.url == origin:
        return route.fulfill(content_type="text/html", body=f"<body>{LOADER}</body>")
    if req.url == origin + "analytics-v2.js":
        return route.fulfill(path=Path(__file__).with_name("pages_analytics.js"),
                             content_type="application/javascript")
    if url.hostname == "www.googletagmanager.com" and url.path in ("/gtm.js", "/gtag/js"):
        if req.resource_type == "script":
            requests.append(req.url)
            return route.continue_()
    # Do not let the probe send any analytics hits, pixels or beacons.
    if url.path.endswith("/collect"):
        query = parse_qs(url.query + "&" + (req.post_data or ""))
        if ID in query.get("tid", []) and "page_view" in query.get("en", []):
            views.append(ID)
        return route.fulfill(status=204)
    return route.abort()


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    page = browser.new_page(service_workers="block")
    page.route("**/*", intercept)
    page.on("response", lambda r: print(urlsplit(r.url).path, r.status)
            if r.url in requests else None)
    page.goto(origin)
    page.wait_for_timeout(500)
    if requests or views:
        raise RuntimeError("Tag fired before user choice")
    page.get_by_text("Decline", exact=True).click()
    page.reload()
    if requests or views:
        raise RuntimeError("Unexpected tag before consent")
    page.evaluate("localStorage.clear()")
    page.reload()
    page.get_by_text("Accept", exact=True).click()
    page.wait_for_timeout(8000)
    print(f"{CONTAINER} loads: {sum(CONTAINER in url for url in requests)}")
    print(f"Intercepted {len(views)} page views for {ID}")
    if sum(CONTAINER in url for url in requests) != 1 or len(views) != 1:
        raise RuntimeError("Expected one container request and one GA4 page view")
    browser.close()
