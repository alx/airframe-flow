"""Render Brevo-hosted forms in the static Pages bundle."""
from html import escape
import re
from urllib.parse import urlsplit


def embed(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not re.fullmatch(r"(?:[a-z0-9-]+\.)*sibforms\.com", parsed.netloc)
            or not re.fullmatch(r"/(?:v2/)?serve/[A-Za-z0-9_-]+={0,2}", parsed.path)
            or parsed.query or parsed.fragment):
        raise ValueError("Expected a hosted HTTPS Brevo form")
    token = parsed.path.rsplit("/", 1)[1]
    src = escape(f"https://{parsed.netloc}/v2/serve/{token}")
    title = "Airbus production briefings and alerts"
    height = 1180
    # Brevo owns the document. Reserve more room for wrapped copy on phones
    # and keep native scrolling available for validation errors and zoom.
    return f"""<section id="cta-h" class="section section-cta" aria-label="{title}">
<p style="max-width:540px;margin:0 auto 1rem">Delivery risk alerts include revised and late delivery reports. Production anomaly alerts include corrections to first-flight identities.</p>
<iframe title="{title}" data-brevo="topics" src="{src}" width="568" height="{height}"
 loading="lazy" referrerpolicy="no-referrer"
 style="display:block;border:0;margin:0 auto;width:100%;max-width:568px;height:clamp({height}px,calc({height+700}px - 100vw),{height+410}px)"></iframe>
</section>"""
