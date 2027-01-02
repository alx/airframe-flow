"""Replace the publisher's shared tag in the production Pages copy only."""
import re
import hashlib
import sys
from pathlib import Path

CONTAINER = "GTM-N7Z9NVFD"
ID = "G-JF7DRQGXV8"
SHARED = "G-7D47B90KEJ"
TAG = re.compile(
    r'<script async src="https://www\.googletagmanager\.com/gtag/js\?id='
    + SHARED + r'"></script>\s*<script>\s*window\.dataLayer\s*=[^<]*?' + SHARED
    + r'[^<]*</script>'
)
SCRIPT = Path(__file__).with_name("pages_analytics.js").read_bytes()
ASSET = f"analytics-{hashlib.sha256(SCRIPT).hexdigest()[:12]}.js"
LOADER = f'<script defer src="/{ASSET}" data-measurement="{ID}" data-container="{CONTAINER}"></script>'


def notice(html):
    updates = [
        (r"<p><strong>Analytics:</strong>.*?</p>",
         f"<p><strong>Analytics:</strong> If you accept, Google Analytics (<code>{ID}</code>) via Google Tag Manager (<code>{CONTAINER}</code>) "
         "uses cookies to measure visits, page use and dashboard actions such as following an aircraft, "
         "searching or reviewing changes. Dashboard events include record categories and count ranges. "
         "They omit search terms and saved identifiers. Page views can include the page URL. Google processes connection data "
         "including approximate location derived from your IP address. You can decline "
         "without losing access or change your choice here. <button type=\"button\" id=\"analytics-choice\">Change analytics choice</button></p>"),
        (r"<li><strong>Analytics</strong>.*?</li>",
         "<li><strong>Analytics</strong> — consent (Art. 6(1)(a)).</li>"),
        (r"<p>The site sets no cookie of its own.*?</p>",
         "<p>Your browser remembers either choice in local storage for 180 days. "
         "We set a maximum lifetime of 180 days for analytics cookies. Withdrawing "
         "consent clears these cookies and stops future collection in this browser.</p>"),
    ]
    for pattern, replacement in updates:
        html, count = re.subn(pattern, replacement, html, flags=re.S)
        if count != 1:
            raise ValueError(f"Review privacy notice for {pattern}")
    return html


STYLE = """<style>
.site-footer{margin-top:0}
.site-nav a.sample-primary{background:var(--accent,#2044ad);color:#fff;font-weight:700;
padding:9px 16px;border-radius:6px;text-align:center;text-decoration:none}
.site-nav a.sample-primary:hover,.site-nav a.sample-primary:focus-visible{background:#163488;color:white}
</style>"""


def prepare(root):
    (root / ASSET).write_bytes(SCRIPT)
    # Older cached HTML still references this path.
    (root / "analytics-v2.js").write_bytes(SCRIPT)
    pages = list(root.rglob("*.html"))
    for path in pages:
        html = path.read_text(encoding="utf-8")
        if path.name == "index.html" and path.parent.name == "privacy":
            html = notice(html)
        html, count = TAG.subn("", html)
        if (count > 1 or SHARED in html or "googletagmanager.com" in html
                or ASSET in html or "analytics-v2.js" in html or html.count("</body>") != 1):
            raise ValueError(f"Unexpected analytics markup in {path}")
        html = html.replace("</head>", STYLE + "</head>")
        path.write_text(html.replace("</body>", LOADER + "</body>"), encoding="utf-8")
    for path in pages:
        if path.read_text(encoding="utf-8").count(LOADER) != 1:
            raise ValueError(f"Expected exactly one analytics loader on {path}")
    print(f"Verified one opt-in loader for {CONTAINER} on all {len(pages)} HTML pages")


if __name__ == "__main__":
    from pages_layout import install
    from evidence import install as publish_evidence
    install(Path(sys.argv[1]))
    publish_evidence(Path(sys.argv[1]))
    prepare(Path(sys.argv[1]))
