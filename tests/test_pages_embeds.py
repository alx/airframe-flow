"""Check rendered frame widths without contacting Brevo or submitting data."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.brevo_embed import embed

CHROME = shutil.which("google-chrome")


class FormLayout(unittest.TestCase):
    @unittest.skipUnless(CHROME, "Uses preinstalled Google Chrome on GitHub runners")
    def test_mobile_and_desktop(self):
        forms = "".join(embed("https://example.sibforms.com/serve/test", sample=sample)
                        for sample in (False, True))
        # Isolate each viewport and replace third-party frame sources before loading.
        forms = forms.replace("https://example.sibforms.com/v2/serve/test", "about:blank")
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "layout.html"
            page.write_text("""<!doctype html><body style="margin:0 20px">""" + forms + """
<script>
const frames = [...document.querySelectorAll("iframe")];
const width = Number(location.hash.slice(1));
document.body.style.width = (width - 40) + "px";
if (frames.length === 2 && frames.every(f =>
    f.offsetWidth === Math.min(width - 40, 568) && f.offsetHeight >= 960 &&
    f.getBoundingClientRect().right <= width)) document.body.dataset.layout = "fits";
</script>""")
            for width in (375, 1440):
                with self.subTest(width=width):
                    output = subprocess.check_output([
                        CHROME, "--headless", "--disable-gpu", "--no-first-run",
                        "--disable-background-networking", "--hide-scrollbars",
                        f"--user-data-dir={tmp}/profile", f"--window-size={width},850",
                        "--dump-dom", page.as_uri() + f"#{width}"
                    ], timeout=30, text=True, stderr=subprocess.PIPE)
                    self.assertIn('data-layout="fits"', output)
