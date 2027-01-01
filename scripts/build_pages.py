"""Publish the rolling multi-site bundle as the GitHub Pages site.

The rolling release asset (``toulouse-airbus-monitoring.tar.gz``) is a
pre-built multi-site bundle produced by ``make tier-public``: the portal at its
root plus one subfolder per site (``toulouse/``, ``mirabel/``, ``mobile/``).
Keep the original project paths by default. For airframe-flow.com rebase only
the extracted Pages copy, leaving the publisher and mirror unchanged.

Usage: python scripts/build_pages.py <bundle.tar.gz> [--domain airframe-flow.com]
"""
import argparse
import re
import shutil
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "dist/pages"
DOMAIN = "airframe-flow.com"
# Match complete local URL prefixes, including unquoted minified HTML attributes.
# Do not rewrite links to other origins (including GitHub repository URLs).
PREFIX = re.compile(
    rb"""(^|[\s"'\x60=(:>,])"""
    rb"((?:https?:)?//(?:(?:www\.)?girard-davila\.net|alx\.github\.io))?"
    rb"""/airframe-flow(?:/|(?=[?#\s"'\x60<>)]|$))"""
)
WEB_FILES = {".html", ".xml", ".css", ".js", ".webmanifest", ".txt"}


def rebase(match):
    origin = f"https://{DOMAIN}".encode() if match[2] else b""
    return match[1] + origin + b"/"


def place_sample(html):
    """Support rolling bundles built before the portal CTA moved."""
    monitor = re.search(rb"""<section\b[^>]*\sid=["']?monitor(?=["'\s>])""", html)
    if not monitor:
        return html
    # The old sample is a standalone section after the portal wrapper.
    sample = re.compile(rb"""<section\b[^>]*\sid=["']?sample(?=["'\s>])[^>]*>.*?</section>""", re.S)
    match = sample.search(html, monitor.end())
    if not match:
        return html
    return (html[:monitor.start()] + match[0] + html[monitor.start():match.start()]
            + html[match.end():])


def main(archive, domain=""):
    """Unpack the bundle into dist/pages/, refusing unsafe member paths."""
    if domain not in ("", DOMAIN):
        raise ValueError(f"Unexpected Pages domain: {domain}")
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)

    with tarfile.open(archive, "r|gz") as src:
        for member in src:
            # Normalise away the leading "./" tar members carry; reject
            # absolute paths and any ".." traversal out of the destination.
            path = PurePosixPath(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts:
                continue
            target = DEST.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            stream = src.extractfile(member)
            if stream is None:
                continue
            with stream, target.open("wb") as out:
                if domain and target.suffix.lower() in WEB_FILES:
                    out.write(PREFIX.sub(rebase, stream.read()))
                else:
                    shutil.copyfileobj(stream, out)

    # The portal must be at the root; a bundle without it is not publishable.
    if not (DEST / "index.html").is_file():
        raise ValueError("bundle has no portal index.html at its root")
    portal = DEST / "index.html"
    html = portal.read_bytes()
    updated = place_sample(html)
    if updated != html:
        portal.write_bytes(updated)
    if domain and (DEST / "sitemap.xml").exists():
        if __package__:
            from .airframe_pages import build
        else:
            from airframe_pages import build
        build(DEST)
    pages = sum(1 for _ in DEST.rglob("*.html"))
    sites = sorted(p.name for p in DEST.iterdir() if p.is_dir())
    print(f"published bundle to {DEST}: {pages} html pages, dirs: {sites}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--domain", default="")
    args = parser.parse_args()
    main(args.archive, args.domain)
