"""Render the production homepage from the same staged series as daily RSS."""
from datetime import timedelta
import re
from pathlib import Path

if __package__:
    from .pages_rss import AIRPORTS, observations, usable
else:
    from pages_rss import AIRPORTS, observations, usable


def total(sites, day, field="tests"):
    rows = [series.get(day) for series in sites.values()]
    if all(usable(row) and row.get(field) is not None for row in rows):
        return sum(row[field] for row in rows)


def panel(root, sites, end, key):
    week = timedelta(days=7)
    days = [end - timedelta(days=i) for i in reversed(range(7))]
    pairs = [(total(sites, d - week), total(sites, d)) for d in days]
    peak = max([1] + [n for pair in pairs for n in pair if n is not None])
    bars = []
    for day, (old, now) in zip(days, pairs):
        label = f'{day:%d %b} · {now if now is not None else "limited coverage"}'
        label += f' vs {old if old is not None else "unknown"} a week earlier'
        lines = "".join('<span class="gap"></span>' if n is None else
                        f'<span style="height:{max(2, round(n / peak * 100))}%"></span>'
                        for n in (old, now))
        href = f'/daily/{day}/'
        attr = f' href="{href}"' if (root / href.strip("/") / "index.html").exists() else ""
        tag = "a" if attr else "div"
        bars.append(f'<{tag}{attr} title="{label}" aria-label="{label}">'
                    f'<b>{now if now is not None else "–"}</b><div>{lines}</div>'
                    f'{day:%a}<small>{day:%d}</small></{tag}>')
    old, now = pairs[-1]
    delta = "Comparison unavailable"
    if None not in (old, now):
        delta = (f'{abs(now-old)} {"more" if now > old else "fewer"}' if now != old
                 else 'Unchanged') + f' vs {end-week:%d %b}'
    changes = []
    for name, rows in sites.items():
        row, prev = rows.get(end), rows.get(end-week)
        if not usable(row) or row.get("tests") is None:
            message = 'Limited coverage'
        else:
            count = row['tests']
            message = f'{count} candidate flight{"s" if count != 1 else ""}'
            if usable(prev) and prev.get("tests") is not None:
                message += f' · {prev["tests"]} on {end-week:%d %b}'
            for field, noun in [('entrants', 'entered testing'), ('returns', 'returned to pipeline')]:
                if row.get(field):
                    message += f' · {row[field]} {noun}'
        changes.append(f'<a href="/{name}/pipeline/"><strong>{name.title()}</strong>'
                       f'<span>{message}</span><b aria-hidden="true">↗</b></a>')
    # Keep the whole week's comparison out of partial windows.
    summary = 'Incomplete week'
    if all(None not in pair for pair in pairs):
        previous, current = map(sum, zip(*pairs))
        summary = (f'<span>{previous} prior 7 days</span><span>{current} latest 7 days</span>')
        if previous:
            change = (current - previous) / previous
            summary += f'<b>{change:+.0%}</b>' if change else '<b>Unchanged</b>'
    hidden = '' if key == 'all' else 'hidden'
    return f'''<div class="edition" data-airport="{key}" {hidden}>
      <div class="watch-grid">
        <div class="headline"><strong>{now if now is not None else "–"}</strong>
          <div>Candidate test flights<br><span>{delta if now is not None else "Limited coverage"}</span></div>
        </div>
        <div class="plot"><div class="bars">{"".join(bars)}</div>
          <div class="legend">{summary}</div></div>
      </div>
      <div class="changes">{"".join(changes)}</div>
    </div>'''


def watch(root, sites, end):
    panels = panel(root, sites, end, "all")
    options = '<option value="all">All Airbus sites</option>'
    for name, rows in sites.items():
        options += f'<option value="{name}">{name.title()}</option>'
        panels += panel(root, {name: rows}, end, name)
    delayed = ' · Delayed' if any(r[end].get('delayed') for r in sites.values()) else ''
    return f'''<section id="watch" aria-label="Daily flight activity">
      <div class="watch-heading"><h2>Airbus flight testing</h2>
      <select hidden aria-label="Filter Airbus sites">{options}</select>
      <time datetime="{end}">{end:%d %b %Y} UTC{delayed}</time></div>
      {panels}
      <div class="watch-foot"><span>ADS-B estimates · Local round trips of 5+ minutes</span>
      <a href="/daily/{end}/">Daily report →</a><a href="/feeds/daily.xml">Daily RSS</a></div>
    </section>'''


def render(root, source):
    if 'id="watch"' in source or not all((root / k / "data/industrial.json").exists()
                                         for k in AIRPORTS):
        return source
    sites = observations(root)
    common = set.intersection(*(set(rows) for rows in sites.values()))
    if not common:
        return source
    end = max(common)
    hero = re.search(r'<header class="?hero"?>.*?</header>\s*<nav class="?report-nav"?.*?</nav>', source, re.S)
    if not hero:
        return source
    plan = re.search(r'<svg\b.*?</svg>', hero[0], re.S)
    serial = '<a href="/airframes/">Airframe history →</a>' if (root / 'airframes/index.html').exists() else ''
    if (root / "delivery-probability/index.html").exists():
        serial += '<a href="/delivery-probability/">Delivery probability →</a>'
    banner = f'''<header class="hero"><div>
      <p class="hero-kicker">Airbus &amp; Boeing</p>
      <h1>Aircraft production monitor</h1>
      <div class="watch-links"><a href="/dashboard/">My dashboard</a><a href="#cta-h">Get email alerts</a>{serial}
      </div></div>{plan[0] if plan else ""}</header>'''
    source = source[:hero.start()] + banner + watch(root, sites, end) + source[hero.end():]
    # Keep original IDs and report content, including native fragment navigation.
    for anchor, label in [('outlook', '30-day delivery outlook'), ('predictions', 'Delivery risk radar'),
                          ('monitor', 'Reported deliveries'), ('assembly', 'Airport coverage')]:
        pattern = rf'<section\b[^>]*\sid="?{anchor}"?[ >].*?</section>'
        source = re.sub(pattern, lambda m: f'<details class="report"><summary>{label}</summary>'
                        + m[0] + '</details>', source, count=1, flags=re.S)
    source = re.sub(r'<h2 id="?testing"?>.*?(?=<details class="report"><summary>Airport coverage)',
                    lambda m: '<details class="report"><summary>Flight activity by airport · Airbus &amp; Boeing</summary>'
                    + m[0] + '</details>', source, count=1, flags=re.S)
    source = source.replace('Delivery risk radar</summary>', 'Delivery risk radar</summary>'
                            '<a href="/radar-demo/">Explore the risk demo →</a>', 1)
    assets = Path(__file__).parent
    css = (assets / 'watch.css').read_text()
    js = (assets / 'watch.js').read_text()
    return source.replace('</head>', f'<style>{css}</style></head>', 1).replace(
        '</body>', f'<script>{js}</script></body>', 1)
