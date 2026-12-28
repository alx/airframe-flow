"""Measure the public form in Chrome without filling or submitting it."""
from playwright.sync_api import sync_playwright
from brevo_embed import embed
from pages_signup import TOPICS_FORM

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    page = browser.new_page()
    for width in (375, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        page.set_content('<!doctype html><body style="margin:0 20px">' + embed(TOPICS_FORM))
        form = page.frame_locator("iframe").locator("form")
        form.wait_for(timeout=20000)
        size = form.evaluate("""async el => {
            await document.fonts.ready;
            return [document.documentElement.scrollHeight, window.innerHeight];
        }""")
        print(f"Brevo at {width}px: content {size[0]}, viewport {size[1]}")
        if size[0] > size[1] or (width == 375 and size[1] < 1400):
            raise RuntimeError("The subscription form requires internal scrolling")
    browser.close()
