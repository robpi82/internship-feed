#!/usr/bin/env python3
"""Sammelt täglich Praktikumsstellen im Raum München und schreibt feed.json.

Quellen:
- Jobsuche der Bundesagentur für Arbeit (Angebotsart 34 = Praktikum/Trainee)
- Greenhouse-Stellenbörsen ausgewählter Firmen
- Personio-XML-Feeds ausgewählter Firmen

Jede Stelle bekommt 0 bis 5 Punkte, einen je erfülltem Kriterium (gleiche Kriterien wie in der App).
Nur Standardbibliothek, damit der Lauf in GitHub Actions ohne Installation auskommt.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent
CRITERIA = ["fach", "profil", "praktikum", "umschulung", "muenchen"]
USER_AGENT = "internship-feed/1.0 (+https://github.com/robpi82/internship-feed)"


# ---------- Netzwerk ----------

def fetch(url: str, headers: dict | None = None, attempts: int = 3) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == attempts - 1:
                raise
        except urllib.error.URLError:
            if attempt == attempts - 1:
                raise
        time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


# ---------- Quellen: Rohdaten in einheitliche Einträge übersetzen ----------

def _first(data: dict, *keys, default=""):
    for key in keys:
        value = data.get(key)
        if value:
            return value
    return default


def _job_lists(value):
    """Findet in einer Antwort alle Listen mit Stellen (Feldnamen unterscheiden sich je API-Version)."""
    if isinstance(value, list):
        if value and isinstance(value[0], dict) and ("refnr" in value[0] or "referenznummer" in value[0]):
            yield value
        for item in value:
            yield from _job_lists(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _job_lists(item)


def parse_arbeitsagentur(payload: dict) -> list[dict]:
    """Versteht die Antworten der Schnittstellenversionen v6 (ergebnisliste) und v4 (stellenangebote)."""
    items = []
    for jobs in _job_lists(payload):
        for job in jobs:
            refnr = _first(job, "referenznummer", "refnr")
            employer = job.get("firma") or job.get("arbeitgeber")
            if isinstance(employer, dict):
                employer = _first(employer, "name", "arbeitgeberName")
            places = job.get("stellenlokationen") or job.get("arbeitsorte") or [job.get("arbeitsort") or {}]
            place = places[0] if places else {}
            place = place.get("adresse", place) if isinstance(place, dict) else {}
            start = job.get("eintrittszeitraum") or {}
            # nur der Hauptberuf zählt; „alleBerufe“ ist oft sehr breit und bringt Fehltreffer
            jobs_text = str(job.get("hauptberuf") or job.get("beruf") or "")
            items.append({
                "id": f"ba-{refnr}",
                "source": "Arbeitsagentur",
                "company": employer or "Unbekannt",
                "title": _first(job, "stellenangebotsTitel", "titel", "hauptberuf", "beruf"),
                "location": _first(place, "ort", "region"),
                "url": _first(job, "externeURL", "externeUrl", default=f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"),
                "published": str(_first(job, "datumErsteVeroeffentlichung", "aktuelleVeroeffentlichungsdatum", "veroeffentlichungsdatum"))[:10],
                "start": str((start.get("von") if isinstance(start, dict) else "") or job.get("eintrittsdatum") or "")[:10],
                "text": jobs_text,
                "isInternshipSource": True,
            })
    return items


def parse_greenhouse(payload: dict, company: str) -> list[dict]:
    return [{
        "id": f"gh-{company.lower().replace(' ', '')}-{job['id']}",
        "source": f"Karriereseite {company}",
        "company": company,
        "title": job.get("title", ""),
        "location": (job.get("location") or {}).get("name", ""),
        "url": job.get("absolute_url", ""),
        "published": str(job.get("first_published") or job.get("updated_at") or "")[:10],
        "start": "",
        "text": job.get("title", ""),
        "isInternshipSource": False,
    } for job in payload.get("jobs", [])]


def parse_personio(xml_bytes: bytes, company: str, slug: str) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for position in root.iter("position"):
        get = lambda tag: (position.findtext(tag) or "").strip()
        offices = [get("office")] + [o.text.strip() for o in position.iter("additionalOffice") if o.text]
        descriptions = " ".join((d.findtext("name") or "") + " " + (d.findtext("value") or "") for d in position.iter("jobDescription"))
        items.append({
            "id": f"personio-{slug}-{get('id')}",
            "source": f"Karriereseite {company}",
            "company": company,
            "title": get("name"),
            "location": ", ".join(o for o in offices if o),
            "url": f"https://{slug}.jobs.personio.de/job/{get('id')}",
            "published": get("createdAt")[:10],
            "start": "",
            "text": " ".join([get("name"), get("department"), get("employmentType"), descriptions]),
            "isInternshipSource": False,
        })
    return items


def collect(config: dict, fetcher=fetch) -> tuple[list[dict], list[dict]]:
    """Fragt alle Quellen ab. Gibt Einträge und Quellenstatus zurück; Fehler einer Quelle stoppen die anderen nicht."""
    found, sources = [], []

    def run(name, job):
        try:
            items = job()
            for item in items:
                item["sourceKey"] = name
            found.extend(items)
            sources.append({"name": name, "ok": True, "count": len(items)})
        except Exception as error:  # eine Quelle darf ausfallen
            sources.append({"name": name, "ok": False, "count": 0, "error": f"{type(error).__name__}: {error}"[:200]})

    ba_endpoint = {}

    def ba_get(query):
        """Probiert die bekannten Varianten der Schnittstelle und merkt sich die erste, die antwortet."""
        variants = [ba_endpoint["v"]] if ba_endpoint else [(v, h) for v in ("v6", "v4") for h in ("X-API-Key", "X-API-KEY")]
        last = None
        for version, header in variants:
            try:
                payload = json.loads(fetcher(f"https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/{version}/jobs?{query}", {header: "jobboerse-jobsuche"}))
                ba_endpoint["v"] = (version, header)
                return payload
            except urllib.error.HTTPError as error:
                last = error
        raise last

    def arbeitsagentur():
        items = {}
        for term in config["arbeitsagentur"]["suchbegriffe"]:
            for page in (1, 2):
                query = urllib.parse.urlencode({"angebotsart": 34, "was": term, "wo": config["ort"], "umkreis": config["umkreisKm"], "page": page, "size": 100, "pav": "false"})
                payload = ba_get(query)
                batch = parse_arbeitsagentur(payload)
                items.update({item["id"]: item for item in batch})
                if len(batch) < 100:
                    break
                time.sleep(0.5)
        return list(items.values())

    run("Arbeitsagentur", arbeitsagentur)
    for board in config["greenhouse"]:
        def greenhouse(board=board):
            for host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
                try:
                    return parse_greenhouse(json.loads(fetcher(f"https://{host}/v1/boards/{board['token']}/jobs")), board["firma"])
                except urllib.error.HTTPError as error:
                    if error.code != 404 or host.startswith("boards-api.eu"):
                        raise
            return []
        run(f"Greenhouse {board['firma']}", greenhouse)
    for board in config["personio"]:
        def personio(board=board):
            for domain in ("jobs.personio.de", "jobs.personio.com"):
                try:
                    return parse_personio(fetcher(f"https://{board['slug']}.{domain}/xml?language=de"), board["firma"], board["slug"])
                except urllib.error.HTTPError as error:
                    if error.code != 404 or domain.endswith(".com"):
                        raise
            return []
        run(f"Personio {board['firma']}", personio)
    return found, sources


# ---------- Auswahl und Punkte ----------

def _has(text: str, words) -> bool:
    """Stichwörter sind reguläre Ausdrücke, z. B. „intern\\b“ trifft „Intern“, aber nicht „interne“."""
    padded = f" {text.lower()} "
    return any(re.search(word, padded) for word in words)


def relevant(item: dict, config: dict) -> bool:
    title = item["title"]
    if _has(title, config["ausschliessen"]):
        return False
    internship = _has(title, config["praktikumWoerter"])
    if _has(title, config["nurMitPraktikumWort"]) and not internship:
        return False
    if not item["isInternshipSource"]:
        # Karriereseiten: nur Praktika im Raum München
        if not internship or not _has(item["location"], config["orteRaumMuenchen"]):
            return False
    return _has(item["text"] + " " + title, config["kriterien"]["fach"] + config["kriterien"]["profil"])


def score(item: dict, config: dict) -> list[str]:
    words = config["kriterien"]
    text = item["text"] + " " + item["title"]
    met = {
        "fach": _has(text, words["fach"]),
        "profil": _has(text, words["profil"]),
        "praktikum": item["isInternshipSource"] or _has(item["title"], config["praktikumWoerter"]),
        "umschulung": _has(text, words["umschulung"]),
        "muenchen": _has(item["location"], words["muenchen"]),
    }
    return [key for key in CRITERIA if met[key]]


# ---------- Zusammenführen mit dem bisherigen Feed ----------

PUBLIC_FIELDS = ("id", "source", "sourceKey", "company", "title", "location", "url", "published", "start")


def merge(previous: dict, found: list[dict], sources: list[dict], config: dict, today: dt.date) -> dict:
    old = {item["id"]: item for item in previous.get("items", [])}
    failed = {s["name"] for s in sources if not s["ok"]}
    day = today.isoformat()
    items = {}
    for raw in found:
        if not relevant(raw, config):
            continue
        before = old.get(raw["id"], {})
        item = {key: raw[key] for key in PUBLIC_FIELDS}
        item.update(match=score(raw, config), firstSeen=before.get("firstSeen", day), lastSeen=day, active=True)
        items[item["id"]] = item
    cutoff = (today - dt.timedelta(days=config["aufbewahrenTage"])).isoformat()
    for item_id, item in old.items():
        if item_id in items or item["lastSeen"] < cutoff:
            continue
        # Fiel die Quelle heute aus, bleibt der alte Stand; sonst ist die Stelle nicht mehr ausgeschrieben.
        items[item_id] = {**item, "active": item["active"] if item.get("sourceKey") in failed else False}
    # aktive zuerst, dann nach Punkten, innerhalb gleicher Punkte die neuesten zuerst
    ordered = sorted(items.values(), key=lambda i: (i["firstSeen"], i["id"]), reverse=True)
    ordered.sort(key=lambda i: (not i["active"], -len(i["match"])))
    return {
        "version": 1,
        "generated": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "sources": sources,
        "items": ordered,
    }


def main() -> int:
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    target = ROOT / "feed.json"
    previous = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    found, sources = collect(config)
    feed = merge(previous, found, sources, config, dt.date.today())
    target.write_text(json.dumps(feed, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for source in sources:
        print(("OK    " if source["ok"] else "FEHLER"), source["name"], source.get("count", 0), source.get("error", ""))
    print(f"{sum(i['active'] for i in feed['items'])} aktive Stellen im Feed")
    return 0 if any(s["ok"] for s in sources) else 2


if __name__ == "__main__":
    sys.exit(main())
