"""Airbus conditional delivery probabilities from dated fleet reports."""
from collections import defaultdict, Counter
from datetime import date, timedelta
import json
import re

if __package__:
    from . import assembly, airframes
else:
    import assembly, airframes

HORIZON = 30
HORIZONS = (7, 14, 30)
AGES = (0, 7, 14, 21, 28)
MIN_PEERS = 10
VERSION = "airbus-km-v1"


def identity(row, aliases):
    code = aliases.get(row["site"], row["site"])
    serial = str(row.get("msn") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9-]*\d[A-Z0-9-]*", serial) or code not in assembly.AIRPORTS:
        return None
    family = row.get("programme") or airframes.reported_type(row)
    if not family:
        m = re.search(r"\bATR\s*(42|72)\b", row.get("text", ""))
        if not m:
            return None
        family = "ATR " + m[1]
    if family in ("A318", "A319", "A320", "A321"):
        family = "A320 family"
    for maker, lines in assembly.AIRPORTS[code]["lines"].items():
        if family in lines and (row.get("manufacturer") or maker).lower() == maker.lower():
            return code, maker, family, serial.lstrip("0") or "0"


def published(row):
    """Approximate availability from the post URL, falling back to event date."""
    match = re.search(r"/(20[0-9]{2}/[0-9]{2}/[0-9]{2})/", row.get("source_url") or "")
    day = date.fromisoformat(row["date"])
    return max(day, date.fromisoformat(match[1].replace("/", "-"))) if match else day


def cohort(doc, end, aliases):
    """One aircraft per manufacturer/serial. Event dates are distinct from report dates."""
    start = date.fromisoformat(doc["coverage"]["from"])
    feed = airframes.reviewed_feed(doc, str(end + timedelta(days=1)))
    first, outcomes = defaultdict(dict), defaultdict(set)
    for group in ("first_flights", "deliveries"):
        for row in feed[group]:
            day = date.fromisoformat(row["date"])
            ident = identity(row, aliases)
            if not ident or day < start:
                continue
            code, maker, family, msn = ident
            key = maker, msn
            if group == "first_flights":
                token = day, code, family, row.get("test_registration"), row.get("registration")
                first[key][token] = row
            else:
                outcomes[key].add((day, family, row.get("registration")))
    records = []
    for (maker, msn), choices in first.items():
        events = outcomes[maker, msn]
        if len(choices) != 1 or len(events) > 1:
            continue
        (day, code, family, test, reg), row = next(iter(choices.items()))
        event = None
        if events:
            event, kind, _ = next(iter(events))
            if kind != family or event < day:
                continue
        registration = test or reg
        records.append(dict(airport=code, maker=maker, programme=family, msn=msn,
                            first=day, event=event, known=published(row), registration=registration
                            if registration and "*" not in registration else None))
    return records, feed["conflicting_msns"]


def km(peers, age):
    """Conditional Kaplan–Meier. A censoring at t is still at risk on day t."""
    counts = Counter(t for t, _ in peers if t > age)
    events = Counter(t for t, event in peers if event and t > age)
    risk = sum(counts.values())
    result = dict(peers=risk)
    survival = 1.0
    for offset in range(1, max(HORIZONS) + 1):
        day = age + offset
        if risk:
            survival *= 1 - events[day] / risk
        if offset in HORIZONS:
            result[f"risk_{offset}d"] = risk
            result[f"probability_{offset}d"] = (round(1 - survival, 4)
                if result["peers"] >= MIN_PEERS and risk >= 5 else None)
        risk -= counts[day]
    return result


def durations(records, through):
    groups = defaultdict(list)
    for r in records:
        if r["first"] > through:
            continue
        observed = r["event"] is not None and r["event"] <= through
        length = ((r["event"] if observed else through) - r["first"]).days
        groups[r["maker"], r["programme"]].append((length, observed))
    return groups


def backtest(records, start, end, frozen):
    """Freeze the curve after 60 days. Score later aircraft at fixed weekly ages."""
    split = start + timedelta(days=60)
    training = durations(frozen, split - timedelta(days=1))
    result = []
    for h in HORIZONS:
        predictions = []
        eligible = sum(1 for r in records if r["first"] >= split for a in AGES
                       if r["known"] <= r["first"] + timedelta(days=a)
                       and r["first"] + timedelta(days=a+h) <= end
                       and (not r["event"] or (r["event"]-r["first"]).days > a))
        for key, peers in training.items():
            if key[0] != "Airbus":
                continue
            # Constant benchmark per programme, same training window and landmarks.
            labels = []
            for r in frozen:
                if (r["maker"], r["programme"]) != key:
                    continue
                for a in AGES:
                    origin = r["first"] + timedelta(days=a)
                    limit = origin + timedelta(days=h)
                    if limit < split and (not r["event"] or r["event"] > origin):
                        labels.append(int(r["event"] is not None and r["event"] <= limit))
            flat = sum(labels)/len(labels) if labels else None
            curves = {a: km(peers, a)[f"probability_{h}d"] for a in AGES}
            for r in records:
                if r["first"] < split or (r["maker"], r["programme"]) != key:
                    continue
                for a in AGES:
                    origin = r["first"] + timedelta(days=a)
                    limit = origin + timedelta(days=h)
                    if origin < r["known"] or limit > end or (r["event"] and r["event"] <= origin):
                        continue
                    if flat is not None and curves[a] is not None:
                        y = int(r["event"] is not None and r["event"] <= limit)
                        predictions.append((r["msn"], curves[a], flat, y))
        n = len(predictions)
        if n:
            def mean(fn):
                return round(sum(fn(p, b, y) for _, p, b, y in predictions)/n, 4)
            result.append(dict(days=h, forecasts=n, eligible=eligible,
                               aircraft=len({x[0] for x in predictions}),
                               brier=mean(lambda p,b,y: (p-y)**2),
                               baseline=mean(lambda p,b,y: (b-y)**2),
                               predicted=mean(lambda p,b,y: p), observed=mean(lambda p,b,y: y)))
    return dict(test_from=str(split), results=result)


def score(doc, asof, aliases, evidence):
    start = date.fromisoformat(doc["coverage"]["from"])
    end = min(asof, date.fromisoformat(doc["coverage"]["to"]))
    records, conflicts = cohort(doc, end, aliases)
    freeze = min(start + timedelta(days=59), end)
    vintage = dict(doc)
    for group in ("first_flights", "deliveries"):
        vintage[group] = [r for r in doc.get(group, []) if r.get("date") and published(r) <= freeze]
    frozen, _ = cohort(vintage, freeze, aliases)
    groups = durations(records, end)
    rows = []
    for item in records:
        if item["event"] is not None or item["known"] > end:
            continue
        code, maker, family, msn = (item[k] for k in ("airport", "maker", "programme", "msn"))
        age = (end - item["first"]).days
        match = evidence(code, str(item["first"]), family, item["registration"], msn)
        result = km(groups[maker, family], age)
        if maker != "Airbus":
            mature = [(r["event"]-r["first"]).days if r["event"] else None for r in records
                      if (r["airport"], r["maker"], r["programme"]) == (code, maker, family)
                      and (end-r["first"]).days >= age + HORIZON]
            result = estimate(age, mature)
        if not match:
            for h in HORIZONS:
                result[f"probability_{h}d"] = None
        rows.append(dict(airport=code, maker=maker, programme=family, msn=msn,
                         first=str(item["first"]), age=age, hex=match, **result))
    airbus = [r for r in records if r["maker"] == "Airbus"]
    return dict(model=VERSION, through=str(end), start=str(start), horizon_end=str(end+timedelta(days=30)),
                source=doc.get("source"), data_vintage=doc.get("generated_at"), aircraft=rows,
                cohort=len(airbus), delivered=sum(r["event"] is not None for r in airbus),
                conflicts=conflicts, backtest=backtest(airbus, start, end, frozen))


def estimate(age, durations):
    """Only mature peers still awaiting delivery at the subject's age."""
    eligible = [d for d in durations if d is None or d > age]
    n = len(eligible)
    hits = sum(d is not None and d <= age + HORIZON for d in eligible)
    return dict(peers=n, hits=hits,
                probability_30d=round((hits + 1) / (n + 2), 4) if n >= MIN_PEERS else None)


def _config():
    if __package__:
        from . import siteconfig
    else:
        import siteconfig
    return siteconfig


def _daily_folder(code, data, store):
    """The site's daily tier folder, rooted under ``data`` (tests pass a temp root)."""
    siteconfig = _config()
    for sid in siteconfig.site_ids():
        site = siteconfig.load_site(sid)
        if site.icao == code:
            rel = site.daily.relative_to(siteconfig.ROOT / "data")
            return data / rel
    return store / code / "daily"


def evidence(data, store, code, ds, family, registration, msn=None):
    """One unique ADS-B address for the first-flight day, or None.

    Sources, strongest first:
      1. the fleet audit's type_matches for that day (programme + registration);
      2. the daily tier: a row carrying the test/delivery registration (the
         transponder's type code can be wrong or missing, the registration is
         the airframe identity);
      3. the daily tier: a callsign that embeds the serial number (e.g.
         ``13440R3A`` for MSN 13440), used when registration and type are null.
    Any ambiguity (more than one address) returns None.
    """
    import polars as pl
    path = store / "checks" / code / f"{ds}.json"
    if path.exists() and registration:
        check = json.loads(path.read_text())
        if not check.get("anomaly") and check["pod"] == "prod":
            addresses = {m["hex"] for m in check["type_matches"]
                         if m["programme"] == family and m["registration"] == registration}
            if addresses:
                return next(iter(addresses)) if len(addresses) == 1 else None
    daily = _daily_folder(code, data, store) / f"{ds}.parquet"
    if not daily.exists():
        return None
    try:
        frame = pl.read_parquet(daily)
    except (OSError, pl.exceptions.PolarsError):
        return None
    addresses: set[str] = set()
    if registration and "registration" in frame.columns:
        addresses |= set(frame.filter(pl.col("registration") == registration)["icao"].to_list())
    if msn and "callsign" in frame.columns:
        pattern = rf"(?:^|[^0-9]){re.escape(str(msn))}(?:[^0-9]|$)"
        addresses |= set(
            frame.filter(pl.col("callsign").cast(pl.Utf8).str.contains(pattern))["icao"].to_list())
    return next(iter(addresses)) if len(addresses) == 1 else None


def refresh(data, store, today):
    siteconfig = _config()
    aliases = {sid: siteconfig.load_site(sid).icao for sid in siteconfig.site_ids()}

    def find(code, ds, family, registration, msn=None):
        return evidence(data, store, code, ds, family, registration, msn)

    reports = []
    for path in [data / "reference/phils/deliveries.json",
                 *sorted((store / "labels").glob("*.json"))]:
        if path.exists():
            doc = json.loads(path.read_text())
            if doc["generated_at"][:10] <= str(today):
                reports.append(score(doc, today - timedelta(days=1), aliases, find))
    output = store / "probabilities.json"
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(model=VERSION, run=str(today), reports=reports), indent=2))
    tmp.replace(output)


if __name__ == "__main__":
    from datetime import datetime, timezone
    import fcntl

    siteconfig = _config()
    data = siteconfig.ROOT / "data"
    with (data / "manifests/backfill.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        refresh(data, data / "assembly", datetime.now(timezone.utc).date())
