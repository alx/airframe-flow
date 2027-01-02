"""Exercise the staged public archive with Chrome before deployment."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import sys
import threading
from functools import partial
from pathlib import Path

from playwright.sync_api import sync_playwright


def check(root):
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(channel='chrome')
        origin = f'http://127.0.0.1:{server.server_port}'
        for width in (360, 1280):
            page = browser.new_page(viewport=dict(width=width, height=800),
                                    permissions=['clipboard-write', 'clipboard-read'])
            page.route('https://**', lambda route: route.abort())
            page.goto(origin + '/evidence/')
            assert page.locator('article:visible').count()
            ref = page.locator('article:visible').first.get_attribute('data-ref')
            page.locator('input[type=search]').fill(ref)
            assert page.locator('article:visible').count() == 1
            url = page.locator('article:visible a').get_attribute('href')
            assert page.evaluate('document.documentElement.scrollWidth') <= width
            page.locator('[type=datetime-local]').fill('2000-01-01T10:00')
            assert not page.locator('article:visible').count()
            page.goto(url.replace('https://airframe-flow.com', origin))
            page.locator('button[data-cite]').click()
            page.get_by_text('Copied', exact=True).wait_for(timeout=4000)
            assert page.evaluate('navigator.clipboard.readText()') == url
            assert page.evaluate('document.documentElement.scrollWidth') <= width
            page.close()
        browser.close()
        server.shutdown()


if __name__ == '__main__':
    check(Path(sys.argv[1]))
