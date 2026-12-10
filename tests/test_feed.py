import datetime as dt
import io
import json
import pathlib
import sys
import unittest
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import feed  # noqa: E402

CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
# Testkonfiguration: je ein Board pro System, damit Beispieldaten eindeutig bleiben
TEST_CONFIG = json.loads(json.dumps(CONFIG))
TEST_CONFIG["quellen"]["greenhouse"] = [{"firma": "Celonis", "token": "celonis", "host": "boards-api.greenhouse.io"}]
TEST_CONFIG["quellen"]["ashby"] = [{"firma": "Geo", "token": "geo"}]
TEST_CONFIG["quellen"]["personio"] = [{"firma": "Idealworks", "slug": "idealworks"}, {"firma": "Voltaro", "slug": "voltaro"}]
TEST_CONFIG["suchbegriffe"] = CONFIG["suchbegriffe"][:2]
feed.time.sleep = lambda seconds: None
TODAY = dt.date(2026, 12, 10)

ADZUNA = {"results": [
    {"id": "4711", "title": "Praktikum Data Analytics (m/w/d)", "company": {"display_name": "Beispiel GmbH"},
     "location": {"display_name": "München, Bayern"}, "redirect_url": "https://www.adzuna.de/land/ad/4711?se=x",
     "created": "2026-12-08T10:00:00Z", "description": "Pflichtpraktikum ab 01.06.2027 für 8 Monate. Python, SQL und Power BI. Wir freuen uns auch über Umschüler (IHK)."},
    {"id": "4712", "title": "Senior Data Engineer", "company": {"display_name": "X"}, "location": {"display_name": "München"}, "redirect_url": "https://x/4712", "created": "2026-12-08"},
]}
GREENHOUSE = {"jobs": [
    {"id": 1, "title": "Intern Business Intelligence (all genders)", "location": {"name": "Munich, Germany"}, "absolute_url": "https://boards.greenhouse.io/celonis/jobs/1?gh_src=a",
     "first_published": "2026-12-01T09:00:00Z", "content": "&lt;p&gt;Duration: 6 months, starting March 2027. You are enrolled at a university. Tableau, SQL.&lt;/p&gt;"},
    {"id": 2, "title": "Mitarbeiter interne Logistik", "location": {"name": "Munich"}, "absolute_url": "https://x/2"},
    {"id": 3, "title": "Intern GIS Mapping", "location": {"name": "Berlin"}, "absolute_url": "https://x/3"},
]}
ASHBY = {"jobs": [{"id": "a1", "title": "Geospatial Intern", "location": "Munich", "jobUrl": "https://jobs.ashbyhq.com/geo/a1", "publishedAt": "2026-12-05T00:00:00Z",
                   "descriptionPlain": "Remote sensing and GIS with Python. Bewerbungsfrist: 15.01.2027."},
                  {"id": "a2", "title": "Data Intern", "isListed": False, "location": "Munich", "jobUrl": "https://x"}]}
PERSONIO = b"""<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs><position><id>42</id><office>M\xc3\xbcnchen</office><department>Data</department>
<name>Praktikum Data Analytics (m/w/d)</name><createdAt>2026-11-20T09:00:00+01:00</createdAt>
<jobDescriptions><jobDescription><name>Aufgaben</name><value>&lt;p&gt;Datenanalyse mit Python&lt;/p&gt;</value></jobDescription></jobDescriptions>
</position></workzag-jobs>"""
BA_V6 = {"ergebnisliste": [{"stellenangebotsTitel": "Praktikum Datenanalyse", "stellenlokationen": [{"adresse": {"ort": "München"}}],
                            "eintrittszeitraum": {"von": "2027-06-01"}, "datumErsteVeroeffentlichung": "2026-12-09", "hauptberuf": "Data Analyst",
                            "firma": "BMW AG", "referenznummer": "123-S"}]}


class AdapterTests(unittest.TestCase):
    def test_adzuna(self):
        item = feed.parse_adzuna(ADZUNA)[0]
        self.assertEqual((item["company"], item["role"], item["location"], item["published"]), ("Beispiel GmbH", "Praktikum Data Analytics (m/w/d)", "München, Bayern", "2026-12-08"))

    def test_greenhouse_strips_html(self):
        item = feed.parse_greenhouse(GREENHOUSE, "Celonis")[0]
        self.assertIn("Duration: 6 months", item["text"])
        self.assertNotIn("<p>", item["text"])

    def test_ashby_skips_unlisted(self):
        self.assertEqual([i["sourceId"] for i in feed.parse_ashby(ASHBY, "Geo")], ["a1"])

    def test_personio(self):
        item = feed.parse_personio(PERSONIO, "Idealworks", "idealworks")[0]
        self.assertEqual(item["url"], "https://idealworks.jobs.personio.de/job/42")
        self.assertIn("Datenanalyse mit Python", item["text"])

    def test_arbeitsagentur(self):
        item = feed.parse_arbeitsagentur(BA_V6)[0]
        self.assertEqual((item["company"], item["location"], item["start"]), ("BMW AG", "München", "2027-06-01"))


class ExtractionTests(unittest.TestCase):
    def test_fields(self):
        self.assertEqual(feed.extract_start("Pflichtpraktikum ab 01.06.2027 für 8 Monate"), "2027-06-01")
        self.assertEqual(feed.extract_start("starting March 2027"), "2027-03-01")
        self.assertEqual(feed.extract_duration("für 6 Monate"), "6 Monate")
        self.assertEqual(feed.extract_duration("3-6 Monate"), "3–6 Monate")
        self.assertEqual(feed.extract_deadline("Bewerbungsfrist: 15.01.2027."), "2027-01-15")
        self.assertEqual(feed.extract_deadline("Keine Frist genannt"), "")

    def test_period(self):
        self.assertEqual(feed.classify_period("2027-06-01", "8 Monate", CONFIG)[0], "passt")
        self.assertEqual(feed.classify_period("2027-03-01", "6 Monate", CONFIG)[0], "teil")
        self.assertEqual(feed.classify_period("2027-01-01", "3 Monate", CONFIG)[0], "ausserhalb")
        state, note = feed.classify_period("", "6 Monate", CONFIG)
        self.assertEqual(state, "klaeren")
        self.assertIn("Beginn", note)

    def test_admission(self):
        self.assertEqual(feed.classify_admission("auch für Umschüler", CONFIG), "umschulung")
        self.assertEqual(feed.classify_admission("You are enrolled at a university", CONFIG), "studium")
        self.assertEqual(feed.classify_admission("Praktikum im Team Daten", CONFIG), "klaeren")


class SelectionTests(unittest.TestCase):
    def test_relevant(self):
        gh = feed.parse_greenhouse(GREENHOUSE, "Celonis")
        self.assertTrue(feed.relevant(gh[0], CONFIG))
        self.assertFalse(feed.relevant(gh[1], CONFIG), "„interne“ ist kein Praktikum")
        self.assertFalse(feed.relevant(gh[2], CONFIG), "nicht im Raum München")
        self.assertFalse(feed.relevant(feed.parse_adzuna(ADZUNA)[1], CONFIG), "kein Praktikum")

    def test_classify(self):
        item = feed.parse_adzuna(ADZUNA)[0]
        item["start"], item["duration"] = feed.extract_start(item["text"]), feed.extract_duration(item["text"])
        result = feed.classify(item, CONFIG)
        self.assertEqual(result["admission"], "umschulung")
        self.assertEqual(result["period"], "passt")
        self.assertEqual(result["match"], ["fach", "praktikum", "umschulung", "muenchen"])
        self.assertIn("Datenanalyse", result["reason"])


def tagged(items, name):
    for item in items:
        item["sourceName"] = name
    return items


class DedupeTests(unittest.TestCase):
    def test_same_source_id_url_and_company_role_location(self):
        a = tagged(feed.parse_personio(PERSONIO, "Idealworks", "idealworks"), "Personio Idealworks")[0]
        b = tagged(feed.parse_adzuna({"results": [{"id": "9", "title": "Praktikum Data Analytics (w/m/d)", "company": {"display_name": "Idealworks GmbH"},
                                                    "location": {"display_name": "München"}, "redirect_url": "https://adzuna/9", "description": "ab 01.06.2027"}]}), "Adzuna")[0]
        c = dict(a, sourceId="other", url="https://www.idealworks.jobs.personio.de/job/42/?x=1")
        merged = feed.dedupe([b, a, c])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["kind"], "personio", "Firmenboard vor Suchmaschine")
        self.assertEqual(merged[0]["start"], "", "Felder werden nicht erfunden")
        self.assertEqual(len(merged[0]["sources"]), 3)

    def test_different_location_stays_separate(self):
        a = tagged(feed.parse_personio(PERSONIO, "Idealworks", "idealworks"), "P")[0]
        b = dict(a, sourceId="2", url="https://y/2", location="Berlin")
        self.assertEqual(len(feed.dedupe([a, b])), 2)


class MigrationTests(unittest.TestCase):
    def test_v1_items_are_not_carried_over(self):
        old = {"version": 1, "items": [{"id": "gh-celonis-1", "source": "x", "firstSeen": "2026-12-01", "lastSeen": "2026-12-09", "active": True, "match": []},
                                        {"id": "gh-x-9", "source": "x", "sourceKey": "Greenhouse X", "firstSeen": "2026-12-01", "lastSeen": "2026-12-09", "active": True, "match": []}]}
        found = tagged(feed.parse_greenhouse(GREENHOUSE, "Celonis"), "Greenhouse Celonis")
        result = feed.merge(old, found, [{"name": "Greenhouse Celonis", "ok": True, "configured": True, "count": 3}], TEST_CONFIG, TODAY)
        self.assertEqual([i["id"] for i in result["items"]], ["gh-celonis-1"])
        self.assertEqual(result["items"][0]["firstSeen"], "2026-12-01", "Funddatum bleibt erhalten")


class MergeTests(unittest.TestCase):
    def run_collect(self, fail=(), env=None):
        def fetcher(url, headers=None):
            for part in fail:
                if part in url:
                    raise urllib.error.HTTPError(url, 404 if part == "voltaro" else 503, "x", {}, io.BytesIO())
            if "adzuna" in url:
                return json.dumps(ADZUNA).encode()
            if "greenhouse" in url:
                return json.dumps(GREENHOUSE).encode()
            if "ashby" in url:
                return json.dumps(ASHBY).encode()
            if "voltaro" in url:
                raise urllib.error.HTTPError(url, 404, "x", {}, io.BytesIO())
            return PERSONIO
        return feed.collect(TEST_CONFIG, fetcher, env if env is not None else {"ADZUNA_APP_ID": "a", "ADZUNA_APP_KEY": "b"})

    def test_missing_credentials_only_disable_adzuna(self):
        found, sources = self.run_collect(env={})
        state = {s["name"]: s for s in sources}
        self.assertFalse(state["Adzuna"]["configured"])
        self.assertIn("ADZUNA_APP_ID", state["Adzuna"]["error"])
        self.assertFalse(state["Arbeitsagentur"]["configured"], "BA standardmäßig aus")
        self.assertTrue(state["Greenhouse Celonis"]["ok"])

    def test_missing_feed_is_reported(self):
        _, sources = self.run_collect(fail=("voltaro",))
        voltaro = next(s for s in sources if s["name"] == "Personio Voltaro")
        self.assertEqual(voltaro["error"], "Kein öffentlicher Feed gefunden (404).")

    def test_outage_keeps_items_and_last_success(self):
        found, sources = self.run_collect()
        first = feed.merge({}, found, sources, TEST_CONFIG, TODAY)
        celonis = [i for i in first["items"] if i["source"] == "Greenhouse Celonis"]
        self.assertEqual(len(celonis), 1)
        self.assertEqual(celonis[0]["deadline"], "", "Anzeige ohne Frist bleibt leer")
        found2, sources2 = self.run_collect(fail=("greenhouse",))
        second = feed.merge(first, found2, sources2, TEST_CONFIG, TODAY + dt.timedelta(days=1))
        state = {i["id"]: i for i in second["items"]}
        self.assertTrue(state[celonis[0]["id"]]["active"], "Ausfall schließt keine Treffer")
        gh = next(s for s in second["sources"] if s["name"] == "Greenhouse Celonis")
        self.assertEqual((gh["ok"], gh["lastSuccess"]), (False, "2026-12-10"))
        self.assertTrue(gh["error"])

    def test_gone_firstseen_new_and_disabled_dropped(self):
        found, sources = self.run_collect()
        old_ba = {"id": "ba-1", "source": "Arbeitsagentur", "sources": [{"source": "Arbeitsagentur", "sourceName": "Arbeitsagentur", "sourceId": "1", "url": "u"}],
                  "lastSeen": "2026-12-09", "firstSeen": "2026-12-01", "active": True, "match": []}
        first = feed.merge({"version": 2, "items": [old_ba]}, found, sources, TEST_CONFIG, TODAY)
        self.assertNotIn("ba-1", {i["id"] for i in first["items"]}, "abgeschaltete Quelle entfernt")
        self.assertTrue(all(s.get("new", 0) >= 0 for s in first["sources"]))
        adzuna_status = next(s for s in first["sources"] if s["name"] == "Adzuna")
        self.assertEqual(adzuna_status["new"], 1)
        found2 = [i for i in found if i["kind"] != "adzuna"]
        later = feed.merge(first, found2, sources, TEST_CONFIG, TODAY + dt.timedelta(days=2))
        adz = next(i for i in later["items"] if i["id"] == "adzuna-4711")
        self.assertFalse(adz["active"], "nicht mehr ausgeschrieben")
        self.assertEqual(adz["firstSeen"], "2026-12-10")
        geo = next(i for i in later["items"] if i["id"] == "ashby-a1")
        self.assertEqual((geo["deadline"], geo["firstSeen"]), ("2027-01-15", "2026-12-10"))


if __name__ == "__main__":
    unittest.main()
