"""Cross-check published Airbus histories without upgrading provisional evidence."""
from collections import defaultdict
from datetime import date
from html import escape
import json
import re



def registry_index(rows):
    index = defaultdict(list)
    for row in rows:
        if row.get('manufacturer') == 'airbus':
            index[row['registration'], row['icao'].upper()].append(row)
    return index


def checks(root, index, pages, article):
    # Collect even empty callsigns for ambiguity checks. The events index is
    # already limited to rows with callsigns for the actual candidate lookup.
    import csv
    addresses, registrations, assigned = defaultdict(set), defaultdict(set), set()
    for path in root.glob('*/data/downloads/events.csv'):
        with path.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                day, reg, addr = (str(row.get(k) or '').upper() for k in ('date','registration','icao'))
                if addr and reg:
                    addresses[day, reg].add(addr)
                    registrations[day, addr].add(reg)
    for path in pages:
        for day, reg, _, _, addr, _, _ in article.findall(path.read_text()):
            assigned.add((day, addr.upper()))
    flights = defaultdict(set)
    for (site, day, addr, reg, call), signals in index.items():
        if (re.fullmatch(r'AIB[0-9]{3}[A-Z]', call)
                and any(kind == 'test_flight_candidate' for _, kind in signals)
                and addresses[day, reg] == {addr} and registrations[day, addr] == {reg}
                and (day, addr) not in assigned):
            flights[site, reg, addr].add((day, call))

    windows, deliveries = defaultdict(list), set()
    for path in root.glob('*/data/reference/phils/deliveries.json'):
        site = path.parents[3].name
        if site not in ('mobile', 'toulouse', 'hamburg', 'mirabel'):
            continue
        feed = json.loads(path.read_text())
        for row in feed.get('deliveries', []):
            if (row.get('site') == site and (row.get('manufacturer') or 'Airbus').lower() == 'airbus'
                    and (row.get('source_url') or '').startswith('https://philsairlinefleetnews.co.uk/')):
                deliveries.add((site, str(row.get('msn')), row.get('registration'), row.get('date'),
                                escape(row['source_url'])))
        for row in feed.get('first_flights', []):
            if (row.get('site') == site and row.get('test_registration') and row.get('date')
                    and (row.get('manufacturer') or 'Airbus').lower() == 'airbus'):
                windows[site, row['test_registration']].append(row)
    return flights, windows, deliveries


def provisional(msn, matches, context):
    """Require both published endpoints and the exact first-flight callsign stem."""
    flights, windows, deliveries = context
    results = set()
    for start, reg, link, _, addr, calls, source in matches:
        if not link or not re.fullmatch(r'F-W[A-Z]{3}|D-A[A-Z]{3}', reg):
            continue
        site = link.split('/')[3]
        prefix = 'AIB' + msn[-3:]
        if prefix + 'A' not in calls.split(', '):
            continue
        for first in windows.get((site, reg), ()):
            url = first.get('source_url') or ''
            if (first['date'] != start or str(first.get('msn')) != msn
                    or not url.startswith('https://philsairlinefleetnews.co.uk/')
                    or escape(url) not in source):
                continue
            ends = {day for day, customer, route, _, _, _, citation in matches
                    if route and route.split('/')[3] == site and customer == first.get('registration')
                    and customer != reg and day > start
                    and any((site, msn, customer, day) == delivery[:4] and delivery[4] in citation
                            for delivery in deliveries)}
            if len(ends) != 1:
                continue
            end = next(iter(ends))
            if (date.fromisoformat(end) - date.fromisoformat(start)).days > 60:
                continue
            if any(start <= other['date'] <= end and str(other.get('msn')) != msn
                   for other in windows[site, reg]):
                continue
            for day, call in flights.get((site, reg, addr.upper()), ()):
                if start < day < end and call.startswith(prefix) and call[-1] != 'A':
                    results.add(f'<a href="../../../{site}/data/downloads/events.csv">{day} · {reg} · {call}</a>')
    if not results:
        return ''
    return ('<details><summary>Provisional test activity · ' + str(len(results)) +
            '</summary><p>' + '<br>'.join(sorted(results)) +
            '</p><p>Same site, test registration, address and callsign sequence between reports. '
            'Excluded from identity totals.</p></details>')


def bridges(msn, matches, reports):
    observed = {(link.split('/')[3], reg, day) for day, reg, link, *_ in matches if link}
    for report in reports:
        if report['msn'] != msn:
            continue
        site, test, reg = report['site'], report['test_registration'], report['registration']
        if ((site, test, report['first']) in observed and
                (site, reg, report['delivery_report']) in observed):
            links = ' · '.join(f'<a href="{escape(url)}">{escape(name)}</a>'
                               for name, url in report['sources'].items() if url.startswith('https://'))
            yield (f'<details><summary>Reported link · {escape(test)} → {escape(reg)}</summary>'
                   f'<p>{links}</p><p>These reports may share sources.</p></details>')


def crosscheck(title, matches, context, registry, reports=()):
    if not re.fullmatch(r'Airbus MSN [0-9]+', title):
        return ''
    msn = title.split()[-1]
    details = set(bridges(msn, matches, reports))
    for day, reg, link, _, addr, _, _ in matches:
        if not link:
            continue
        active = [r for r in registry.get((reg, addr.upper()), ())
                  if r['valid_from'] <= day <= r['valid_to']]
        if not active:
            continue
        if {r['msn'] for r in active} != {msn}:
            details.add(f'<div class="discrepancy">FAA serial conflict · {reg} · {day}</div>')
            continue
        for row in active:
            model = escape(row.get('model') or 'Airbus')
            issued = escape(row['certificate_date'])
            cancel = ' · cancelled ' + escape(row['cancelled_on']) if row.get('cancelled_on') else ''
            details.add(f'<details><summary>FAA · {reg} · {model}</summary>'
                        f'<p>MSN {msn} · Mode S {addr} · certificate issued {issued}{cancel}. '
                        f'<a href="https://registry.faa.gov/database/ReleasableAircraft.zip">'
                        f'FAA archive</a> checked {escape(row["known_on"])}.</p></details>')
    return ''.join(sorted(details)) + provisional(msn, matches, context)


def load_registry():
    """Only invoked for production builds. Keep the ZIP outside the web root."""
    import os
    from pathlib import Path
    import tempfile
    import zipfile
    from datetime import datetime, timezone
    if not os.environ.get('AIRFRAME_CHECK_FAA'):
        return {}
    if __package__:
        from .processing import msn_sources as sources
    else:
        from processing import msn_sources as sources
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'registry.zip'
            sources.fetch(sources.FAA, path)
            today = datetime.now(timezone.utc).date().isoformat()
            result = registry_index(sources.faa(path, today))
            print(f'FAA cross-check loaded {len(result)} Airbus registration/address pairs')
            return result
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, StopIteration) as error:
        print(f'::warning::Supplementary FAA lookup unavailable: {type(error).__name__}')
        return {}
