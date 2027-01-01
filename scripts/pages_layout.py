"""Condense the published reports without changing their data or chart markup."""
import re
import hashlib
from pathlib import Path


def fold(match):
    return '<details class="reading"><summary>Data sources and limitations</summary>' + match[0] + '</details>'


CSS = Path(__file__).with_name('reports.css').read_bytes()
REPORTS = 'reports-' + hashlib.sha256(CSS).hexdigest()[:12] + '.css'


def layout(source, portal=False):
    if 'site-footer' not in source or 'is-detail' in source:
        return source
    source = source.replace('</head>', f'<link rel="stylesheet" href="/{REPORTS}"></head>')
    source = re.sub(r'<div class="?footer-grid"?>.*?</div>\s*</div>(?=\s*<p class="?footer-meta)',
                    fold, source, flags=re.S)
    source = re.sub(r'(<div class="?page-content"?>)\s*(<p>.*?</p>)(?=\s*</div>\s*</div>\s*</article>)',
                    lambda m: m[1] + fold(m) if '<h' not in m[2] and m[2].count('<p>') == 1 else m[0],
                    source, flags=re.S)
    source = re.sub(r'<p class="?prediction-note"?>Estimates sum delivery probabilities.*?</p>',
                    lambda m: '<p class="prediction-note">Windows overlap. Coverage varies by horizon.</p>'
                    '<details><summary>How estimates are calculated</summary>' + m[0] + '</details>',
                    source, flags=re.S)
    if 'compare-two-aircraft' in source:
        source = re.sub(
            r'(<p class="?page-desc"?>)Searchable directory of industrial airframes, with classification and evidence\.',
            r'\1'
            'Select a registration for activity and routes. '
            '<a href="#compare-two-aircraft">Compare two aircraft ↓</a>', source)
        source = re.sub(r'<p>Each aircraft record shows.*?</p>', '', source, flags=re.S)
    if not portal:
        return source
    source = re.sub(r'<p class="?hero-sub"?>We’ll add other manufacturers.*?</p>', '', source)
    if 'prediction-title' in source:
        source = re.sub(r'(<a href="?#monitor"?>)', r'<a href="#predictions">Risk radar</a> \1', source, count=1)
    source = re.sub(r'(<nav class="?paths"?[^>]*>)(?=<a href="?/([\w-]+)/briefing/)',
                    r'\1<a href="/\2/aircraft/">Aircraft</a> ', source)
    source = re.sub(r'(<h2 id="?assembly-heading"?>.*?</h2>)(.*?)(</section>)',
                    r'\1<p>Additional manufacturers will follow once coverage is verified.</p>'
                    r'<details><summary>View airport coverage and reception samples</summary>\2</details>\3',
                    source, flags=re.S)
    source = re.sub(r'<p class="?note"?>Worldwide estimates use .*?</p>',
                    lambda m: '<p class="note">Year-end surges can distort this unadjusted estimate.</p>'
                    '<details><summary>Worldwide calculation</summary>' + m[0] + '</details>',
                    source, flags=re.S)
    return source


def source_assets(root):
    """The rolling archive may predate the Hugo link hook and its assets."""
    assets = Path(__file__).resolve().parents[1] / "site/assets"
    tags = {}
    for ext, marker, template in (
        ("css", "data-source-styles", '<link rel="stylesheet" data-source-styles href="/{}">'),
        ("js", "data-source-script", '<script defer data-source-script src="/{}"></script>'),
    ):
        data = (assets / ext / f"source-links.{ext}").read_bytes()
        name = f"source-links-{hashlib.sha256(data).hexdigest()[:12]}.{ext}"
        (root / name).write_bytes(data)
        tags[marker] = template.format(name)
    return tags


def install(root):
    if __package__:
        from . import personal
        from .pages_watch import render
    else:
        import personal
        from pages_watch import render
    tags = source_assets(root)
    (root / REPORTS).write_bytes(CSS)
    for page in root.rglob('index.html'):
        if page.parent.parent.name == 'aircraft':
            continue
        source = page.read_text()
        updated = layout(source, page == root / 'index.html')
        if page == root / "index.html":
            updated = render(root, updated)
        for marker, tag in tags.items():
            if marker not in updated:
                updated = updated.replace('</head>', tag + '</head>', 1)
        if updated != source:
            page.write_text(updated)
    if __package__:
        from .airframe_directory import install as directory
        from .airframe_detail import install as profiles
        from .airport_layout import install as airports
    else:
        from airframe_directory import install as directory
        from airframe_detail import install as profiles
        from airport_layout import install as airports
    dashboard = personal.install(root)
    directory(root)
    profiles(root)
    airports(root)
    personal.shortcuts(root, dashboard)
