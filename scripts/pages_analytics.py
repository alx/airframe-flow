"""Replace the publisher's shared tag in the production Pages copy only."""
import re
import shutil
import sys
from pathlib import Path

ID = "G-JF7DRQGXV8"
SHARED = "G-7D47B90KEJ"
TAG = re.compile(
    r'<script async src="https://www\.googletagmanager\.com/gtag/js\?id='
    + SHARED + r'"></script>\s*<script>\s*window\.dataLayer\s*=[^<]*?' + SHARED
    + r'[^<]*</script>'
)
LOADER = f'<script defer src="/analytics-v1.js" data-measurement="{ID}"></script>'


def notice(html):
    updates = [
        (r"<p><strong>Analytics:</strong>.*?</p>",
         f"<p><strong>Analytics:</strong> If you accept, Google Analytics (<code>{ID}</code>) "
         "uses cookies to measure visits and page use. Google processes connection data "
         "including approximate location derived from your IP address. You can decline "
         "without losing access or withdraw using Analytics settings at the bottom of any page.</p>"),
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


def prepare(root):
    shutil.copyfile(Path(__file__).with_name("pages_analytics.js"), root / "analytics-v1.js")
    pages = list(root.rglob("*.html"))
    for path in pages:
        html = path.read_text(encoding="utf-8")
        if path.name == "index.html" and path.parent.name == "privacy":
            html = notice(html)
        html, count = TAG.subn("", html)
        if (count > 1 or SHARED in html or "googletagmanager.com" in html
                or "analytics-v1.js" in html or html.count("</body>") != 1):
            raise ValueError(f"Unexpected analytics markup in {path}")
        path.write_text(html.replace("</body>", LOADER + "</body>"), encoding="utf-8")
    print(f"Installed opt-in {ID} on {len(pages)} pages")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
