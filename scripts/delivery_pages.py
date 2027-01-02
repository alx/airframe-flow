"""Publish estimates only from the same edition as the visible MSN profiles."""
from collections import defaultdict
from datetime import date, timedelta
from html import escape, unescape
import json
from xml.etree import ElementTree as ET

if __package__:
    from .processing import aircraft_probability as model
    from .airframe_detail import ARTICLE
    from .customer_pages import ALERTS
else:
    from processing import aircraft_probability as model
    from airframe_detail import ARTICLE
    from customer_pages import ALERTS

SITES = dict(toulouse='LFBO', hamburg='EDHI', mobile='KBFM', mirabel='CYMX')
ROUTE = 'delivery-probability'


def repair_legacy(root, doc, end):
    """Repair the old single-row Toulouse page before indexing the rolling bundle."""
    old = root / 'airframes/airbus/13085/index.html'
    target = root / 'airframes/airbus/2136/index.html'
    if not old.exists():
        return
    html = old.read_text()
    rows = ARTICLE.findall(html)
    if not any(r[:2] == ('2026-10-15', 'F-WWYZ') for r in rows):
        return
    reviewed = model.airframes.reviewed_feed(doc, str(end + timedelta(days=1)))
    if (not any(r.get('original_msn') == '13085' for r in reviewed['first_flights'])
            or target.exists() or not all(r[:2] == ('2026-10-15', 'F-WWYZ')
            and r[3:5] == ('Toulouse', '382AFA') for r in rows)):
        raise ValueError('Ambiguous legacy MSN 13085. Rebuild the publisher with corrected identities.')
    def move(s):
        return s.replace('airbus/13085/', 'airbus/2136/').replace('Airbus MSN 13085', 'Airbus MSN 2136')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(move(html))
    old.unlink()
    for path in (root/'airframes/index.html', root/'sitemap.xml',
                 root/'toulouse/aircraft/382afa/index.html'):
        if path.exists():
            path.write_text(move(path.read_text()))


def publishable(report):
    """Only show a horizon when it beats the same-sample fixed rate."""
    passing = {r['days'] for r in report['backtest']['results']
               if r['aircraft'] >= 30 and r['brier'] < r['baseline']}
    report['withheld'] = sorted(set(model.HORIZONS) - passing)
    rows = []
    for r in report['aircraft']:
        if r['maker'] != 'Airbus' or not r['hex']:
            continue
        for h in report['withheld']:
            r[f'probability_{h}d'] = None
        if any(r[f'probability_{h}d'] is not None for h in passing):
            rows.append(r)
    report['aircraft'] = rows


def generate(root):
    source = root / 'toulouse/data/reference/phils/deliveries.json'
    if not source.exists():
        return {}
    doc = json.loads(source.read_text())
    end = date.fromisoformat(doc['coverage']['to'])
    cutoffs = [doc.get('cutoff')]
    for slug in SITES:
        path = root / slug / 'data/aircraft.json'
        if path.exists():
            meta = json.loads(path.read_text()).get('meta', {})
            if meta.get('tier') == 'public' and not meta.get('cutoff'):
                raise ValueError('Missing public cutoff')
            cutoffs.append(meta.get('cutoff'))
    for cutoff in filter(None, cutoffs):
        end = min(end, date.fromisoformat(cutoff) - timedelta(days=1))
    repair_legacy(root, doc, end)
    matches = defaultdict(set)
    for page in root.glob('airframes/airbus/*/index.html'):
        for day, reg, link, site, addr, _, _ in ARTICLE.findall(page.read_text()):
            if link and day <= str(end):
                code = SITES.get(link.split('/')[3])
                matches[code, day, unescape(reg)].add((page.parent.name, addr))
    def evidence(code, day, family, reg, msn):
        found = matches[code, day, reg]
        if reg and len(found) == 1:
            serial, address = next(iter(found))
            if serial == msn:
                return address
    report = model.score(doc, end, SITES, evidence)
    publishable(report)
    report['aircraft'].sort(key=lambda r: (-(r['probability_7d'] or 0), r['msn']))
    folder = root / ROUTE
    folder.mkdir(exist_ok=True)
    (folder / 'model.json').write_text(json.dumps(report, indent=2))
    print(f"Delivery probabilities: {len(report['aircraft'])} observed aircraft, {report['cohort']} training and evaluation records")
    pages = {ROUTE: ('Delivery probability', f'Airbus · {end:%d %b %Y} · Experimental estimates for {len(report["aircraft"])} observed aircraft.', cards(report))}


    # Keep old bookmarks useful without inventing a Hamburg observation.
    if (not (root/'airframes/airbus/13085/index.html').exists()
            and (root/'airframes/airbus/2136/index.html').exists()
            and any(r.get('msn') == '13085' and r.get('registration') == 'OD-XLR'
                    and r.get('site') == 'hamburg' and r.get('date') == '2026-11-17'
                    and r['date'] <= str(end) for r in doc['deliveries'])):
        pages['airframes/airbus/13085'] = ('Airbus MSN 13085', 'Hamburg · A321XLR · OD-XLR',
            '<section><h2>Reported identity</h2><p>The Hamburg delivery report identifies OD-XLR as MSN 13085. '
            'This edition has no matched Hamburg observation.</p>'
            '<a href="https://philsairlinefleetnews.co.uk/2026/11/17/airline-fleet-news-17th-november-2026">'
            'Check the source →</a></section><section><h2>Looking for F-WWYZ?</h2>'
            '<p>The Toulouse A330 observation previously shown here belongs to OD-MEH.</p>'
            '<a href="/airframes/airbus/2136/">View corrected MSN 2136 →</a></section>')
    return pages


def pct(p):
    return '—' if p is None else f'{p:.0%}'


def cards(report):
    results = report['backtest']['results']
    held = ', '.join(f'{h}-day' for h in report['withheld'])
    status = (f'<p class="calibration">Withheld · {held} estimates. Each window must beat the fixed rate on at least 30 test aircraft.</p>' if held else '')
    tests = ''
    for r in results:
        tests += f"""<tr><th>{r['days']} days</th><td>{r['aircraft']}</td><td>{r['forecasts']} / {r['eligible']}</td>
        <td>{pct(r['predicted'])}</td><td>{pct(r['observed'])}</td>
        <td>{r['brier']:.3f}</td><td>{r['baseline']:.3f}</td></tr>"""
    summary = ''
    if results:
        r = results[0]
        gap = (r['observed'] - r['predicted']) * 100
        if abs(gap) >= 1:
            direction = 'underestimated' if gap > 0 else 'overestimated'
            summary = (f'<p class="calibration">The {r["days"]}-day model {direction} the delivery rate '
                       f'by {abs(gap):.1f} percentage points on average in this test.</p>')
    rows = ''
    for r in report['aircraft']:
        probs = ''.join(f'<td>{pct(r[f"probability_{h}d"])}</td>' for h in model.HORIZONS)
        rows += f"""<tr><th><a href="/airframes/airbus/{r['msn']}/">{r['msn']}</a></th>
          {probs}<td>{r['age']}d</td><td>{r['airport']}</td><td>{escape(r['programme'])}</td><td>{r['peers']}</td></tr>"""
    alerts = ''.join(f'<section><h2>{team.title()}</h2><p>{text}</p>'
                     f'<a href="/contact/">Ask about {team} alerts →</a></section>'
                     for team, text in ALERTS.items())
    start = report['backtest']['test_from']
    return f"""<section class="wide"><h2>Aircraft awaiting a delivery report</h2>
    <p>Next 7, 14 and 30 days · Based on aircraft at the same stage after first flight. A dash means insufficient evidence.</p>{status}
    <div tabindex="0" role="region" aria-label="Aircraft estimates"><table>
    <thead><tr><th>MSN</th><th>7d</th><th>14d</th><th>30d</th><th>Age</th><th>Site</th><th>Programme</th><th>Peers</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="8">No observed aircraft meet the evidence threshold.</td></tr>'}</tbody></table></div>
    <p>These are estimates of reported deliveries. Confirm acceptance, title transfer and funding separately.</p></section>
    <section class="wide" id="backtest"><h2>How well did it predict?</h2>
    <p>We fitted the model on the first 60 days from {report['start']} and tested later first flights from {start}. Lower Brier scores mean smaller probability errors. Compare the model with the fixed programme rate.</p>
    <div tabindex="0" role="region" aria-label="Historical performance"><table>
    <thead><tr><th>Window</th><th>Aircraft</th><th>Scored / eligible</th><th>Predicted</th><th>Observed</th><th>Model</th><th>Fixed rate</th></tr></thead>
    <tbody>{tests or '<tr><td colspan="7">Insufficient follow-up for evaluation.</td></tr>'}</tbody></table></div>
    {summary}<p>Predicted and observed percentages are averages. Each aircraft can contribute several forecasts. Training uses only reports dated before the split. Test forecasts start once a first-flight report is available. Outcomes use event dates in this edition, so late reports and corrections can change the results.</p>
    <details><summary>Method, sample sizes and limitations</summary>
    <p>Phil’s Airline Fleet News · {report['cohort']} eligible Airbus first flights, {report['delivered']} matched deliveries. We match by manufacturer, programme and serial, allowing a change of site or registration. Ambiguous events are excluded. Individual forecasts also require an observed profile matching the first-flight day, site and registration. The backtest covers the broader report cohort.</p>
    <p>For each programme we fit a Kaplan–Meier curve across sites. An aircraft without a delivery report contributes through the last covered day. At age a, the probability for h more days is 1 − S(a + h) / S(a). We require 10 peers with follow-up beyond a and 5 still at risk at the horizon. Missing reports may bias results.</p>
    <p>Report availability uses the date in the source URL, falling back to the event date. Test ages are 0, 7, 14, 21 and 28 days, while awaiting delivery and with a full observation window. The benchmark is the historical delivery fraction for the same programme and horizon pooled across training ages. Brier score averages squared probability errors. We publish only windows with at least 30 test aircraft and a better Brier score than the fixed rate. This test guides window selection, so independent prospective validation is still needed. Live estimates refit through the displayed date.</p>
    <a href="/delivery-probability/model.json">Download estimates and test metrics (JSON)</a> · <a href="/toulouse/data/reference/phils/deliveries.json">Source data</a></details></section>
    <section class="wide" id="alerts"><h2>Proposed probability change alerts</h2><p>Tell us which aircraft, thresholds and notification frequency would help your team. These alerts are available for discussion only.</p></section>{alerts}"""
