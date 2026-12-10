#!/usr/bin/env python3
"""Stellenimport für das IHK-Pflichtpraktikum (Fachinformatiker für Daten- und Prozessanalyse).

Läuft in GitHub Actions (täglich und manuell) oder lokal mit `python feed.py`.
Jede Quelle hat einen kleinen Adapter, der Treffer in dasselbe Format überführt.
Ergebnis: feed.json mit Treffern und Quellenstatus, gelesen von der Bewerbungs-App.

Zugangsdaten kommen nur aus Umgebungsvariablen (lokal optional aus .env, siehe .env.example).
Nur Standardbibliothek, damit der Lauf ohne Installation auskommt.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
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
USER_AGENT = "internship-feed/2.0 (+https://github.com/robpi82/internship-feed)"
# Reihenfolge bei Dubletten: Firmenboards vor Suchmaschinen
SOURCE_ORDER = {"personio": 0, "greenhouse": 1, "ashby": 2, "adzuna": 3, "arbeitsagentur": 4, "manuell": 5}
FIELDS = ("company", "role", "location", "url", "deadline", "start", "duration", "published")


# ---------- Hilfen ----------

def load_env_file(path: pathlib.Path = ROOT / ".env") -> None:
    """Liest eine lokale .env (KEY=VALUE), ohne bereits gesetzte Variablen zu überschreiben."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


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


def strip_html(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(value or "")))).strip()


def friendly_error(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        if error.code == 404:
            return "Kein öffentlicher Feed gefunden (404)."
        if error.code in (401, 403):
            return f"Zugriff verweigert ({error.code}). Zugangsdaten oder Freigabe prüfen."
        if error.code == 429:
            return "Zu viele Anfragen (429). Der nächste Lauf versucht es erneut."
        return f"Die Quelle meldet einen Fehler ({error.code})."
    if isinstance(error, urllib.error.URLError):
        return "Quelle nicht erreichbar. Der nächste Lauf versucht es erneut."
    if isinstance(error, (ValueError, ET.ParseError)):
        return "Antwort der Quelle konnte nicht gelesen werden."
    return f"Unerwarteter Fehler: {type(error).__name__}."


def raw_item(kind: str, source_id: str, source_name: str, **values) -> dict:
    item = {"kind": kind, "sourceId": str(source_id), "source": source_name, "text": values.pop("text", "")}
    for field in FIELDS:
        item[field] = (values.get(field) or "").strip() if isinstance(values.get(field), str) else values.get(field) or ""
    return item


# ---------- Adapter: Rohdaten einer Quelle → einheitliche Rohtreffer ----------

def parse_adzuna(payload: dict) -> list[dict]:
    items = []
    for job in payload.get("results", []):
        items.append(raw_item(
            "adzuna", job.get("id", ""), "Adzuna",
            company=(job.get("company") or {}).get("display_name", ""),
            role=strip_html(job.get("title", "")),
            location=(job.get("location") or {}).get("display_name", ""),
            url=job.get("redirect_url", ""),
            published=str(job.get("created") or "")[:10],
            text=strip_html(job.get("description", "")),
        ))
    return items


def _job_lists(value):
    if isinstance(value, list):
        if value and isinstance(value[0], dict) and ("refnr" in value[0] or "referenznummer" in value[0]):
            yield value
        for item in value:
            yield from _job_lists(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _job_lists(item)


def parse_arbeitsagentur(payload: dict) -> list[dict]:
    items = []
    for jobs in _job_lists(payload):
        for job in jobs:
            refnr = job.get("referenznummer") or job.get("refnr")
            employer = job.get("firma") or job.get("arbeitgeber") or ""
            if isinstance(employer, dict):
                employer = employer.get("name", "")
            places = job.get("stellenlokationen") or job.get("arbeitsorte") or [job.get("arbeitsort") or {}]
            place = places[0] if places else {}
            place = place.get("adresse", place) if isinstance(place, dict) else {}
            start = job.get("eintrittszeitraum") or {}
            items.append(raw_item(
                "arbeitsagentur", refnr, "Arbeitsagentur",
                company=employer, role=job.get("stellenangebotsTitel") or job.get("titel") or "",
                location=place.get("ort", ""),
                url=job.get("externeURL") or job.get("externeUrl") or f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}",
                published=str(job.get("datumErsteVeroeffentlichung") or job.get("aktuelleVeroeffentlichungsdatum") or "")[:10],
                start=str((start.get("von") if isinstance(start, dict) else "") or job.get("eintrittsdatum") or "")[:10],
                text=str(job.get("hauptberuf") or job.get("beruf") or ""),
            ))
    return items


def parse_greenhouse(payload: dict, company: str) -> list[dict]:
    return [raw_item(
        "greenhouse", job["id"], f"Greenhouse {company}",
        company=company, role=job.get("title", ""), location=(job.get("location") or {}).get("name", ""),
        url=job.get("absolute_url", ""), published=str(job.get("first_published") or job.get("updated_at") or "")[:10],
        text=strip_html(job.get("content", "")),
    ) for job in payload.get("jobs", [])]


def parse_ashby(payload: dict, company: str) -> list[dict]:
    items = []
    for job in payload.get("jobs", []):
        if job.get("isListed") is False:
            continue
        address = ((job.get("address") or {}).get("postalAddress") or {}).get("addressLocality", "")
        items.append(raw_item(
            "ashby", job.get("id") or job.get("jobUrl", ""), f"Ashby {company}",
            company=company, role=job.get("title", ""), location=job.get("location") or address,
            url=job.get("jobUrl", ""), published=str(job.get("publishedAt") or "")[:10],
            text=" ".join([job.get("employmentType") or "", job.get("descriptionPlain") or strip_html(job.get("descriptionHtml") or "")]),
        ))
    return items


def parse_personio(xml_bytes: bytes, company: str, slug: str) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for position in root.iter("position"):
        get = lambda tag: (position.findtext(tag) or "").strip()
        offices = [get("office")] + [o.text.strip() for o in position.iter("additionalOffice") if o.text]
        descriptions = " ".join(strip_html((d.findtext("name") or "") + " " + (d.findtext("value") or "")) for d in position.iter("jobDescription"))
        items.append(raw_item(
            "personio", f"{slug}-{get('id')}", f"Personio {company}",
            company=company, role=get("name"), location=", ".join(o for o in offices if o),
            url=f"https://{slug}.jobs.personio.de/job/{get('id')}", published=get("createdAt")[:10],
            text=" ".join([get("department"), get("employmentType"), get("schedule"), descriptions]),
        ))
    return items


# ---------- Abruf aller Quellen ----------

def collect(config: dict, fetcher=fetch, env=os.environ) -> tuple[list[dict], list[dict]]:
    """Fragt alle Quellen ab. Fehlende Zugangsdaten oder Fehler betreffen nur die jeweilige Quelle."""
    found, sources = [], []
    sources_config = config["quellen"]

    def status(name, kind, **extra):
        entry = {"name": name, "kind": kind, "configured": True, "ok": False, "count": 0, **extra}
        sources.append(entry)
        return entry

    def run(name, kind, job):
        entry = status(name, kind)
        try:
            items = job()
            for item in items:
                item["sourceName"] = name
            found.extend(items)
            entry.update(ok=True, count=len(items))
        except Exception as error:  # eine Quelle darf ausfallen
            entry.update(error=friendly_error(error), detail=f"{type(error).__name__}: {error}"[:200])

    terms = config["suchbegriffe"]

    # Adzuna: allgemeine Suche, Zugangsdaten nur aus Umgebungsvariablen
    adz = sources_config.get("adzuna", {})
    if adz.get("aktiv"):
        app_id, app_key = env.get("ADZUNA_APP_ID", ""), env.get("ADZUNA_APP_KEY", "")
        if not (app_id and app_key):
            status("Adzuna", "adzuna", configured=False, error="Nicht eingerichtet: ADZUNA_APP_ID und ADZUNA_APP_KEY fehlen.")
        else:
            def adzuna():
                items = {}
                for term in terms:
                    query = urllib.parse.urlencode({"app_id": app_id, "app_key": app_key, "what": term, "where": config["ort"],
                                                    "distance": config["umkreisKm"], "results_per_page": 50,
                                                    "max_days_old": adz.get("maxTageAlt", 60), "content-type": "application/json"})
                    for item in parse_adzuna(json.loads(fetcher(f"https://api.adzuna.com/v1/api/jobs/{adz.get('land', 'de')}/search/1?{query}"))):
                        items[item["sourceId"]] = item
                    time.sleep(1)
                return list(items.values())
            run("Adzuna", "adzuna", adzuna)

    # Arbeitsagentur: nur mit offiziell freigegebenem Zugang
    ba = sources_config.get("arbeitsagentur", {})
    if not ba.get("aktiv"):
        status("Arbeitsagentur", "arbeitsagentur", configured=False, disabled=True,
               error="Deaktiviert: Nur mit offiziell freigegebenem Zugang und geklärter Nutzung einschalten.")
    else:
        key = env.get("BA_API_KEY", "")
        if not key:
            status("Arbeitsagentur", "arbeitsagentur", configured=False, error="Nicht eingerichtet: BA_API_KEY fehlt.")
        else:
            def arbeitsagentur():
                items = {}
                for term in terms:
                    query = urllib.parse.urlencode({"angebotsart": 34, "was": term, "wo": config["ort"], "umkreis": config["umkreisKm"], "page": 1, "size": 100})
                    for item in parse_arbeitsagentur(json.loads(fetcher(f"{ba['endpunkt']}?{query}", {"X-API-Key": key}))):
                        items[item["sourceId"]] = item
                return list(items.values())
            run("Arbeitsagentur", "arbeitsagentur", arbeitsagentur)

    for board in sources_config.get("greenhouse", []):
        def greenhouse(board=board):
            host = board.get("host", "boards-api.greenhouse.io")
            return parse_greenhouse(json.loads(fetcher(f"https://{host}/v1/boards/{board['token']}/jobs?content=true")), board["firma"])
        run(f"Greenhouse {board['firma']}", "greenhouse", greenhouse)

    for board in sources_config.get("ashby", []):
        run(f"Ashby {board['firma']}", "ashby",
            lambda board=board: parse_ashby(json.loads(fetcher(f"https://api.ashbyhq.com/posting-api/job-board/{board['token']}")), board["firma"]))

    for board in sources_config.get("personio", []):
        def personio(board=board):
            last = None
            for domain in ("jobs.personio.de", "jobs.personio.com"):
                try:
                    return parse_personio(fetcher(f"https://{board['slug']}.{domain}/xml?language=de"), board["firma"], board["slug"])
                except urllib.error.HTTPError as error:
                    last = error
                    if error.code != 404:
                        raise
            raise last
        run(f"Personio {board['firma']}", "personio", personio)
    return found, sources


# ---------- Felder aus dem Anzeigentext ----------

MONTHS = {"januar": 1, "jänner": 1, "january": 1, "jan": 1, "februar": 2, "february": 2, "feb": 2, "märz": 3, "maerz": 3, "march": 3,
          "april": 4, "apr": 4, "mai": 5, "may": 5, "juni": 6, "june": 6, "jun": 6, "juli": 7, "july": 7, "jul": 7, "august": 8, "aug": 8,
          "september": 9, "sep": 9, "sept": 9, "oktober": 10, "october": 10, "okt": 10, "oct": 10, "november": 11, "nov": 11,
          "dezember": 12, "december": 12, "dez": 12, "dec": 12}
DATE = r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{2,4})"


def _iso(day, month, year) -> str:
    year = int(year) + (2000 if int(year) < 100 else 0)
    try:
        return dt.date(year, int(month), int(day)).isoformat()
    except ValueError:
        return ""


def extract_deadline(text: str) -> str:
    match = re.search(r"(bewerbungs(?:frist|schluss)|bewirb dich bis|bewerbung bis|bewerbungen bis|apply by|application deadline)\D{0,25}" + DATE, text, re.I)
    return _iso(*match.groups()[1:]) if match else ""


def extract_start(text: str) -> str:
    lower = text.lower()
    match = re.search(r"(?:ab|ab dem|ab sofort zum|beginn|start(?:termin|datum)?|eintritt|starting|from|as of)\s*:?\s*(?:dem\s)?" + DATE, lower)
    if match:
        return _iso(*match.groups())
    match = re.search(r"(?:ab|beginn|start(?:termin)?|starting(?: in| from)?|from)\s*:?\s*(" + "|".join(MONTHS) + r")\.?\s*(20\d{2})", lower)
    if match:
        return dt.date(int(match.group(2)), MONTHS[match.group(1)], 1).isoformat()
    return ""


def extract_duration(text: str) -> str:
    match = re.search(r"(\d{1,2})\s*(?:-|–|bis|to)?\s*(\d{1,2})?\s*(?:monate|monaten|months|month)\b", text, re.I)
    if match:
        low, high = match.group(1), match.group(2)
        return f"{low}–{high} Monate" if high else f"{low} Monate"
    match = re.search(r"(\d{1,2})\s*(?:wochen|weeks)\b", text, re.I)
    return f"{match.group(1)} Wochen" if match else ""


def duration_months(value: str) -> float:
    numbers = [int(n) for n in re.findall(r"\d+", value)]
    if not numbers:
        return 0
    return max(numbers) / (4.3 if "Wochen" in value else 1)


def add_months(day: dt.date, months: float) -> dt.date:
    return day + dt.timedelta(days=round(months * 30.44))


# ---------- Einordnung: Thema, Passung, Zulassung, Zeitraum ----------

def _has(text: str, words) -> bool:
    padded = f" {text.lower()} "
    return any(re.search(word, padded) for word in words)


def _matches(text: str, groups: dict) -> list[str]:
    return [name for name, words in groups.items() if _has(text, words)]


def is_internship(item: dict, config: dict) -> bool:
    title = item["role"]
    if _has(title, config["ausschliessen"]):
        return False
    internship = _has(title, config["praktikumWoerter"])
    if _has(title, config["nurMitPraktikumWort"]) and not internship:
        return False
    return internship or item["kind"] == "arbeitsagentur" and not _has(title, ["trainee"])


def relevant(item: dict, config: dict) -> bool:
    if not is_internship(item, config):
        return False
    if item["kind"] in ("greenhouse", "ashby", "personio") and not _has(item["location"], config["orteRaumMuenchen"]):
        return False
    text = item["role"] + " " + item["text"]
    return bool(_matches(text, config["themen"]) or _matches(item["role"], config["kenntnisse"]))


def classify_admission(text: str, config: dict) -> str:
    if _has(text, config["zulassung"]["umschulung"]):
        return "umschulung"
    if _has(text, config["zulassung"]["studium"]):
        return "studium"
    return "klaeren"


def classify_period(start: str, duration: str, config: dict) -> tuple[str, str]:
    goal_from = dt.date.fromisoformat(config["zielzeitraum"]["von"])
    goal_to = dt.date.fromisoformat(config["zielzeitraum"]["bis"])
    months = duration_months(duration)
    if not start or not months:
        missing = " und ".join(x for x, ok in (("Beginn", start), ("Dauer", months)) if not ok)
        return "klaeren", f"{missing} nicht angegeben."
    begin = dt.date.fromisoformat(start)
    end = add_months(begin, months)
    span = f"{begin:%d.%m.%Y} bis etwa {end:%d.%m.%Y}"
    if begin <= goal_from + dt.timedelta(days=31) and end >= goal_to - dt.timedelta(days=31):
        return "passt", f"{span}: deckt deinen Zeitraum ab."
    overlap_from, overlap_to = max(begin, goal_from), min(end, goal_to)
    if overlap_from < overlap_to:
        return "teil", f"{span}: deckt nur {overlap_from:%d.%m.%Y} bis {overlap_to:%d.%m.%Y} ab."
    return "ausserhalb", f"{span}: liegt außerhalb deines Zeitraums."


def classify(item: dict, config: dict) -> dict:
    text = item["role"] + " " + item["text"]
    topics = _matches(text, config["themen"])
    skills = _matches(text, config["kenntnisse"])
    admission = classify_admission(text, config)
    period, period_note = classify_period(item["start"], item["duration"], config)
    data_topics = {"Datenanalyse", "Prozessanalyse", "Process Mining", "Business Intelligence", "Data Engineering", "Data Science"}
    met = {
        "fach": bool(data_topics & set(topics)) or bool({"Python", "SQL", "Datenbanken"} & set(skills)),
        "profil": bool({"GIS und Geo-IT", "Fernerkundung"} & set(topics)) or bool({"Webentwicklung", "Kartografie"} & set(skills)),
        "praktikum": is_internship(item, config) and period != "ausserhalb",
        "umschulung": admission == "umschulung",
        "muenchen": _has(item["location"], ["münchen", "munich", "muenchen"]),
    }
    reason = []
    if topics:
        reason.append("Thema: " + ", ".join(topics[:3]))
    if skills:
        reason.append("passt zu " + ", ".join(skills[:3]))
    if met["muenchen"]:
        reason.append("in München")
    return {"topics": topics, "skills": skills, "admission": admission, "period": period, "periodNote": period_note,
            "reason": ("; ".join(reason) or "Praktikum im Raum München") + ".", "match": [c for c in CRITERIA if met[c]]}


# ---------- Dubletten ----------

def norm_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}".lower() if host else ""


def norm_text(value: str) -> str:
    value = value.lower()
    value = re.sub(r"\((?:m|w|d|f|x|all genders?|alle|div)[^)]*\)", " ", value)
    value = re.sub(r"\b(gmbh|ag|se|kg|co|mbh|inc|ltd|group|gruppe)\b", " ", value)
    return re.sub(r"[^a-z0-9äöüß]+", " ", value).strip()


def dedupe(items: list[dict]) -> list[dict]:
    """Führt Treffer über Quellen-ID, normalisierte URL oder gleiche Firma, Rolle und Ort zusammen."""
    items = sorted(items, key=lambda i: SOURCE_ORDER.get(i["kind"], 9))
    groups, index = [], {}
    for item in items:
        keys = [("id", item["kind"], item["sourceId"])]
        if norm_url(item["url"]):
            keys.append(("url", norm_url(item["url"])))
        city = norm_text(item["location"]).split(" ")[0] if item["location"] else ""
        if item["company"] and item["role"]:
            keys.append(("cro", norm_text(item["company"]), norm_text(item["role"]), city))
        group = next((index[k] for k in keys if k in index), None)
        if group is None:
            group = {"members": []}
            groups.append(group)
        group["members"].append(item)
        for key in keys:
            index.setdefault(key, group)
    merged = []
    for group in groups:
        first, *others = group["members"]
        item = dict(first)
        for other in others:
            for field in FIELDS:
                item[field] = item[field] or other[field]
            item["text"] += " " + other["text"]
        item["sources"] = [{"source": m["source"], "sourceName": m.get("sourceName", m["source"]), "sourceId": m["sourceId"], "url": m["url"]} for m in group["members"]]
        merged.append(item)
    return merged


# ---------- Zusammenführen mit dem bisherigen Stand ----------

def item_id(item: dict) -> str:
    prefix = {"greenhouse": "gh", "personio": "personio", "ashby": "ashby", "adzuna": "adzuna", "arbeitsagentur": "ba"}[item["kind"]]
    if item["kind"] == "greenhouse":
        return f"gh-{item['company'].lower().replace(' ', '')}-{item['sourceId']}"
    return f"{prefix}-{item['sourceId']}"


def merge(previous: dict, found: list[dict], sources: list[dict], config: dict, today: dt.date) -> dict:
    day = today.isoformat()
    ok = {s["name"] for s in sources if s["ok"]}
    disabled = {s["name"] for s in sources if not s["configured"]}
    old_sources = {s["name"]: s for s in previous.get("sources", [])}
    old = {}
    for item in previous.get("items", []):
        old[item["id"]] = item
        for member in item.get("sources", []):
            old.setdefault(f"{member.get('sourceName', member['source'])}|{member['sourceId']}", item)

    items = {}
    for raw in dedupe([i for i in found if relevant(i, config)]):
        raw["deadline"] = raw["deadline"] or extract_deadline(raw["text"])
        raw["start"] = raw["start"] or extract_start(raw["text"])
        raw["duration"] = raw["duration"] or extract_duration(raw["text"])
        new_id = item_id(raw)
        before = old.get(new_id) or next((old[k] for k in (f"{m['sourceName']}|{m['sourceId']}" for m in raw["sources"]) if k in old), {})
        item = {"id": before.get("id", new_id), **{f: raw[f] for f in FIELDS}, "source": raw["sources"][0]["sourceName"],
                "sourceId": raw["sourceId"], "sources": raw["sources"], **classify(raw, config),
                "firstSeen": before.get("firstSeen", day), "lastSeen": day, "active": True}
        items[item["id"]] = item

    cutoff = (today - dt.timedelta(days=config["aufbewahrenTage"])).isoformat()
    # Ältere Formate (vor Version 2) liefern nur noch das Funddatum, ihre Treffer werden neu bewertet
    carried = old if previous.get("version") == 2 else {}
    for item_key, item in carried.items():
        if item["id"] in items or item_key != item["id"] or item["lastSeen"] < cutoff or "sources" not in item:
            continue
        names = {m.get("sourceName", m["source"]) for m in item.get("sources", [])} or {item.get("sourceKey") or item.get("source")}
        if names and names <= disabled:
            continue  # Quelle abgeschaltet: Treffer entfernen
        # Fiel eine der Quellen aus, bleibt der alte Stand; sonst ist die Anzeige nicht mehr ausgeschrieben
        still_open = item["active"] and not names <= ok
        items[item["id"]] = {**item, "active": still_open}

    for source in sources:
        before = old_sources.get(source["name"], {})
        source["checkedAt"] = day
        source["lastSuccess"] = day if source["ok"] else before.get("lastSuccess", "")
        source["new"] = sum(1 for i in items.values() if i["firstSeen"] == day and i["active"]
                            and source["name"] in {m["sourceName"] for m in i.get("sources", [])}) if source["ok"] else 0
        if not source["ok"] and before.get("relevant") is not None:
            source["relevant"] = before["relevant"]
        if source["ok"]:
            source["relevant"] = sum(1 for i in items.values() if i["active"] and source["name"] in {m["sourceName"] for m in i.get("sources", [])})

    ordered = sorted(items.values(), key=lambda i: (i["firstSeen"], i["id"]), reverse=True)
    ordered.sort(key=lambda i: (not i["active"], -len(i["match"])))
    return {"version": 2, "generated": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
            "zielzeitraum": config["zielzeitraum"], "sources": sources, "items": ordered}


def main() -> int:
    load_env_file()
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    target = ROOT / "feed.json"
    previous = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    found, sources = collect(config)
    feed = merge(previous, found, sources, config, dt.date.today())
    target.write_text(json.dumps(feed, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for source in sources:
        state = "OK    " if source["ok"] else ("AUS   " if not source["configured"] else "FEHLER")
        print(state, source["name"], source.get("count", 0), "neu:", source.get("new", 0), source.get("error", ""))
    print(f"{sum(i['active'] for i in feed['items'])} aktive Treffer im Feed")
    active = [s for s in sources if s["configured"]]
    return 0 if not active or any(s["ok"] for s in active) else 2


if __name__ == "__main__":
    sys.exit(main())
