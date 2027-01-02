"""Read dated aircraft metadata. Never retain FAA owner/contact fields."""
import csv
import hashlib
import io
import json
import re
import tempfile
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

if __package__:
    from .airframes import key
else:
    from airframes import key

FAA = "https://registry.faa.gov/database/ReleasableAircraft.zip"
SKY = "https://s3.opensky-network.org/data-samples/metadata/aircraft-database-complete-2025-08.csv"
MAKES = {
    "airbus": "airbus", "boeing": "boeing", "the boeing company": "boeing",
    "embraer": "embraer", "atr": "atr", "comac": "comac", "uac": "uac",
    "airbus canada": "airbus", "airbus industrie": "airbus",
    "avions de transport regional": "atr",
}


# The FAA registry CDN (Akamai/IIS) rejects urllib's default User-Agent with
# HTTP 403. These are public-dataset downloads (FAA ReleasableAircraft, OpenSky
# metadata samples), so send a browser-like UA the CDN accepts. This changes
# only the transport, never identity matching or the evidence cutoff.
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def fetch(url, target):
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=90) as response, target.open("wb") as out:
        while chunk := response.read(1024 * 1024):
            if out.tell() + len(chunk) > 512 * 1024**2:
                raise ValueError("Oversized metadata download")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def records(stream, required):
    header = stream.readline().lstrip("\ufeff")
    quote = "'" if header.startswith("'") else '"'
    names = [name.strip().lower() for name in next(csv.reader([header], quotechar=quote))]
    if not set(required) <= set(names):
        raise ValueError(f"Missing columns: {sorted(set(required) - set(names))}")
    for fields in csv.reader(stream, quotechar=quote, skipinitialspace=True):
        if fields:
            yield {k: v.strip() for k, v in zip(names, fields) if k}


def identity(make, serial, addr, reg):
    make = " ".join(make.lower().replace(",", " ").split())
    manufacturer = next((v for k, v in MAKES.items()
                         if make == k or make.startswith(k + " ")), None)
    if not manufacturer or "helicopter" in make:
        return
    pair = key(dict(manufacturer=manufacturer, msn=serial))
    addr, reg = addr.lower(), reg.upper()
    if (pair and any(c.isdigit() for c in pair[1])
            and re.fullmatch("[a-f0-9]{6}", addr) and addr not in ("000000", "ffffff")
            and re.fullmatch("[A-Z0-9]+(?:-[A-Z0-9]+)*", reg)):
        return dict(manufacturer=pair[0], msn=pair[1], icao=addr,
                    registration=reg, requires_pair=True)


def faa(path, asof):
    with zipfile.ZipFile(path) as archive:
        members = {Path(n).name.upper(): n for n in archive.namelist()}

        def read(name):
            info = archive.getinfo(members[name])
            if info.file_size > 512 * 1024**2:
                raise ValueError("Oversized FAA member")
            # FAA ships UTF-8 with a BOM (older releases were cp1252, which left
            # the BOM as stray bytes and broke the first column name). Decode
            # UTF-8 and strip the BOM; replaced errors keep an unexpected byte
            # from aborting the run. Identity fields are ASCII regardless.
            return io.TextIOWrapper(archive.open(info), encoding="utf-8-sig",
                                    errors="replace")

        with read("ACFTREF.TXT") as stream:
            models = {r["code"]: (r["mfr"], r.get("model", ""))
                      for r in records(stream, ["code", "mfr"])}
        for filename in ("MASTER.TXT", "DEREG.TXT"):
            historical = filename == "DEREG.TXT"
            if historical and filename not in members:
                continue
            fields = (["n-number", "serial-number", "mfr-mdl-code", "cert-issue-date",
                       "mode s code hex", "status-code", "cancel-date"] if historical else
                      ["n-number", "serial number", "mfr mdl code", "cert issue date",
                       "mode s code hex", "status code"])
            with read(filename) as stream:
                for r in records(stream, fields):
                    if r.get(fields[5]) not in ("V", "M") or not r.get("n-number"):
                        continue
                    make, model = models.get(r.get(fields[2]), ("", ""))
                    if historical and not make.lower().startswith("airbus"):
                        continue
                    try:
                        start = date.fromisoformat(r[fields[3]].replace("/", "")).isoformat()
                        end = asof
                        if historical:
                            cancelled = date.fromisoformat(r["cancel-date"].replace("/", ""))
                            if cancelled.isoformat() > asof or cancelled.isoformat() <= start:
                                continue
                            # No time of day is available for reassignment.
                            end = (cancelled - timedelta(days=1)).isoformat()
                    except (KeyError, ValueError):
                        continue
                    item = identity(make, r.get(fields[1], ""), r.get(fields[4], ""), "N" + r["n-number"])
                    if item and start <= end:
                        source = "FAA deregistration " if historical else "FAA registry "
                        yield dict(item, valid_from=start, valid_to=end, known_on=asof,
                                   source=source + asof, confidence="registry", model=model,
                                   certificate_date=start, cancelled_on=cancelled.isoformat() if historical else None)


def opensky(path):
    with path.open(encoding="utf-8-sig") as stream:
        for r in records(stream, ["icao24", "registration", "serialnumber"]):
            item = identity(r.get("manufacturername") or r.get("manufacturericao") or "",
                            r["serialnumber"], r["icao24"], r["registration"])
            if item:
                yield item


def supplied(path, today):
    """Explicit, dated exports from authorized providers. Never infer validity."""
    with path.open(encoding="utf-8-sig") as stream:
        cols = ["manufacturer", "msn", "icao24", "registration",
                "valid_from", "valid_to", "known_on", "source"]
        for n, r in enumerate(records(stream, cols), 2):
            item = identity(r["manufacturer"], r["msn"], r["icao24"], r["registration"])
            start, end, known = [date.fromisoformat(r[k]).isoformat() for k in cols[4:7]]
            if not item or start > end or known > today or not r["source"]:
                raise ValueError(f"Invalid authorized evidence at row {n}")
            yield dict(item, valid_from=start, valid_to=end, known_on=known,
                       source=r["source"], confidence="supplied")


def cache(path, loader, url, local=None):
    """Keep only projected columns. Never replace a good cache with an empty file."""
    if path.exists() and not local:
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        raw = Path(temp) / "download"
        if local:
            raw = local
            with raw.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            digest = fetch(url, raw)
        result = Path(temp) / "records"
        with result.open("w") as out:
            out.write(json.dumps(dict(sha256=digest, origin="local" if local else url)) + "\n")
            count = 0
            for item in loader(raw):
                out.write(json.dumps(item, separators=(",", ":")) + "\n")
                count += 1
        if not count:
            raise ValueError(f"No usable records from {path.name}")
        result.replace(path)
