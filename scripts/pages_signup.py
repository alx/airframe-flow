"""Install public Brevo signup links without touching sample requests."""
from html import escape
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

# Public hosted subscription link. The API key is never used in this build.
WEEKLY_FORM = "https://5e92efa2.sibforms.com/serve/MUIFABtYwVM9m8KdzWkWvOEw8mA7a8y43j9w37B6whLc7CBZOK7Kso-zQb77b2MsYvzfN1G3V0T0zM9utm0VnGtiCw2BURyyXbgDkjJoSpTylLhtVIZGDbEMc8ir5UB6dJCRaBJ54xaZzJQ4OpCvJoGtwGofvI5488SUUTwXB0j04bhImlIWnjl9dm7rLdJLXdHaIq4iHf13tnLU0A=="
RISK_FORM = "https://5e92efa2.sibforms.com/serve/MUIFAJ5O6E-56qKJOd_WYPSUFF1LtPGzFm9fiGWu9_JL4WDR1t9QBDSuYWnfWsihaZDZOtY82mKsx2um-jgnjjv701SX1vP-_t9hkeSQV_q1SSZ4lODlMXN-Uh3drP87ayYCTTIku11NWd9oyNe1d5I8HRGeHlKCNphRnvH6Sts4LxX3Nul2bsRQWbmuHP7qJsZQbh2WaU_SgAToZw=="
ANOMALY_FORM = "https://5e92efa2.sibforms.com/serve/MUIFAEpkEz2ktdcz3LicS5zeEHBB1OmZVoLf5J2xirJzkWrvKOJYP-TQYdPQy48PvOWTtbU4F6v58k09Wv5W9w3lJWMadyJpyQQ_8FzbO5OW-DAbTSa1AhnrKM9juEog5yBmO-89VWd3KToFybHPOugFZC9fhPbAkciRzuchHjIj2Zkx0s3zMKtU8cPrott-gWpTEHvEoyvEgxrP3w=="
CTA = re.compile(r'<section class=(?:"section section-cta" aria-labelledby="?cta-h"?|"detail-cta")>.*?</section>', re.S)


def prepare(root, url):
    url = url or WEEKLY_FORM
    dedicated = url == WEEKLY_FORM
    if url in (RISK_FORM, ANOMALY_FORM):
        raise ValueError("An alert link cannot replace the weekly signup")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not re.fullmatch(r"(?:[a-z0-9-]+\.)*sibforms\.com", parsed.netloc)
            or not parsed.path.startswith("/serve/") or len(parsed.path) <= 7):
        raise ValueError("Expected the public HTTPS Brevo sibforms.com/serve/ link")
    alerts = ""
    if dedicated:
        heading = "Weekly production briefing"
        lead = ("Every Monday, compare Airbus test flights, newly observed aircraft and "
                "delivery forecasts across Toulouse, Mirabel and Mobile.")
        label, scope = "Get the weekly briefing", "briefing"
        alerts = f"""<p>Get alerts only when activity changes, at most once a day per topic.</p>
<div style="display:flex;flex-wrap:wrap;gap:.5rem 1.25rem">
<a data-brevo="risk" href="{RISK_FORM}">Delivery risk alerts</a>
<a data-brevo="anomaly" href="{ANOMALY_FORM}">Production anomalies</a>
</div>"""
    else:
        heading = "Follow Airframe Flow by email"
        lead = ("Choose the Monday briefing, delivery risk alerts or unusual activity alerts. "
                "Alerts arrive at most once daily per topic.")
        label, scope = "Choose email updates", "topics"
    replacement = f"""<section class="section section-cta" aria-labelledby="cta-h">
<div class="wrap"><div class="cta"><div class="cta-body">
<h2 id="cta-h" class="cta-h">{heading}</h2>
<p class="cta-lead">{lead}</p>
{alerts}
<p>Sign up through Brevo. Unsubscribe at any time.</p>
</div><div><a class="cta-submit" style="display:inline-block;text-align:center" data-brevo="{scope}" href="{escape(url)}">{label}</a>
<p><a href="/privacy/">Privacy notice</a></p></div></div></div></section>"""
    count = 0
    for page in root.rglob("index.html"):
        html = page.read_text()
        if 'id=cta-email' in html or 'id="cta-email"' in html:
            html, changed = CTA.subn(lambda m: replacement if "cta-email" in m[0] else m[0], html)
            if changed != 1 or "cta-email" in html:
                raise ValueError(f"Check signup markup in {page}")
            count += 1
        elif page == root / "index.html":
            raise ValueError("Missing portal CTA")
        if page.parent.name == "privacy":
            for pattern, copy in [
                (r"If you subscribe to the briefing:.*?</p>",
                 "If you subscribe:</strong> Brevo processes your address, subscription preferences, "
                 "consent and email delivery and engagement data for Airframe Flow.</p>"),
                (r"Briefing subscription</strong>.*?</li>",
                 "Email updates</strong> — consent (Art. 6(1)(a)). You sign up "
                 "on the linked Brevo form to receive updates.</li>"),
                (r"The email address is sent to Formspree.*?Analytics data",
                 "Brevo manages newsletter registrations, confirmation emails, campaigns and "
                 "unsubscriptions. Formspree handles separate sample requests. Analytics data"),
            ]:
                html, changed = re.subn(pattern, copy, html, flags=re.S)
                if changed != 1:
                    raise ValueError(f"Review privacy copy in {page}")
        page.write_text(html)
    install_routes(root)
    print(f"Installed hosted signup on {count} pages")


def install_routes(root):
    """Provide stable Brevo URLs after the canonical pages have been validated."""
    # Serve the updated notice directly, keeping the original canonical URL.
    notice = root / "toulouse/privacy/index.html"
    public = root / "privacy/index.html"
    if not public.exists():
        public.parent.mkdir(exist_ok=True)
        public.write_bytes(notice.read_bytes())

    for slug, section, label in [
        ("briefing", "briefing", "Weekly production briefing"),
        ("delivery-risk", "pipeline", "Industrial pipeline"),
        ("production-anomalies", "activity", "Production activity"),
    ]:
        page = root / slug / "index.html"
        if page.exists():
            continue
        target = f"/toulouse/{section}/"
        if not (root / target.lstrip("/") / "index.html").is_file():
            raise ValueError(f"Missing destination for /{slug}/: {target}")
        page.parent.mkdir(exist_ok=True)
        page.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{label} | Airframe Flow</title>
<link rel="canonical" href="https://airframe-flow.com{target}">
<meta http-equiv="refresh" content="0;url={target}"></head>
<body><a href="{target}">{label}</a></body></html>""")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), os.getenv("BREVO_FORM_URL", "").strip())
