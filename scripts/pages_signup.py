"""Switch only the public newsletter CTA when a hosted DOI form is configured."""
from html import escape
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

# Public hosted subscription link. The API key is never used in this build.
WEEKLY_FORM = "https://5e92efa2.sibforms.com/serve/MUIFABtYwVM9m8KdzWkWvOEw8mA7a8y43j9w37B6whLc7CBZOK7Kso-zQb77b2MsYvzfN1G3V0T0zM9utm0VnGtiCw2BURyyXbgDkjJoSpTylLhtVIZGDbEMc8ir5UB6dJCRaBJ54xaZzJQ4OpCvJoGtwGofvI5488SUUTwXB0j04bhImlIWnjl9dm7rLdJLXdHaIq4iHf13tnLU0A=="
CTA = re.compile(r'<section class=(?:"section section-cta" aria-labelledby="?cta-h"?|"detail-cta")>.*?</section>', re.S)


def prepare(root, url):
    url = url or WEEKLY_FORM
    weekly = url == WEEKLY_FORM
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not re.fullmatch(r"(?:[a-z0-9-]+\.)*sibforms\.com", parsed.netloc)
            or not parsed.path.startswith("/serve/") or len(parsed.path) <= 7):
        raise ValueError("Expected the public HTTPS Brevo sibforms.com/serve/ link")
    if weekly:
        heading = "Weekly production briefing"
        lead = ("Every Monday, compare Airbus test flights, newly observed aircraft and "
                "delivery forecasts across Toulouse, Mirabel and Mobile.")
        label, scope = "Get the weekly briefing", "briefing"
    else:
        heading = "Follow Airframe Flow by email"
        lead = ("Choose the Monday briefing, delivery risk alerts or unusual activity alerts. "
                "Alerts arrive at most once daily per topic.")
        label, scope = "Choose email updates", "topics"
    replacement = f"""<section class="section section-cta" aria-labelledby="cta-h">
<div class="wrap"><div class="cta"><div class="cta-body">
<h2 id="cta-h" class="cta-h">{heading}</h2>
<p class="cta-lead">{lead}</p>
<p>Sign up through Brevo. Unsubscribe at any time.</p>
</div><div><a class="cta-submit" style="display:inline-block;text-align:center" data-brevo="{scope}" href="{escape(url)}">{label}</a>
<p><a href="/toulouse/privacy/">Privacy notice</a></p></div></div></div></section>"""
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
    print(f"Installed {count} hosted signup links")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), os.getenv("BREVO_FORM_URL", "").strip())
