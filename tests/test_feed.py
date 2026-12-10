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

BA_V4 = {"stellenangebote": [
    {"beruf": "Fachinformatiker/in - Daten- und Prozessanalyse", "titel": "Praktikum Datenanalyse (m/w/d)", "refnr": "10000-1",
     "arbeitsort": {"plz": "80331", "ort": "München", "region": "Bayern"}, "arbeitgeber": "Beispiel AG",
     "aktuelleVeroeffentlichungsdatum": "2026-12-01", "eintrittsdatum": "2027-06-01"},
    {"beruf": "Kaufmann/-frau", "titel": "Schülerpraktikum Büro", "refnr": "10000-2", "arbeitsort": {"ort": "Dachau"}, "arbeitgeber": "Büro GmbH"},
], "maxErgebnisse": "2"}
BA_OTHER = {"ergebnis": {"jobs": [{"referenznummer": "10000-3", "stellenangebotsTitel": "Trainee Data Analytics",
                                   "arbeitgeber": {"name": "Trainee AG"}, "arbeitsorte": [{"ort": "Garching"}]}]}}
BA_V6 = {"ergebnisliste": [{"stellenangebotsart": "PRAKTIKUM_TRAINEE", "stellenangebotsTitel": "Praktikant Strukturierung von Engineering-Daten für KI (w/m/x)",
    "eintrittszeitraum": {"von": "2027-01-18"}, "stellenlokationen": [{"adresse": {"plz": "80809", "ort": "München"}}],
    "datumErsteVeroeffentlichung": "2026-12-09", "hauptberuf": "Data Engineer", "alleBerufe": ["Data Engineer"],
    "firma": "BMW AG", "referenznummer": "123-S"}], "maxErgebnisse": 1}
GREENHOUSE = {"jobs": [
    {"id": 1, "title": "Intern Data Analytics (all genders)", "location": {"name": "Munich, Germany"}, "absolute_url": "https://x/1", "updated_at": "2026-12-02T10:00:00Z"},
    {"id": 2, "title": "Senior Data Engineer", "location": {"name": "Munich, Germany"}, "absolute_url": "https://x/2"},
    {"id": 3, "title": "Intern GIS Mapping", "location": {"name": "Berlin"}, "absolute_url": "https://x/3"},
    {"id": 4, "title": "Working Student Product Analytics", "location": {"name": "Munich"}, "absolute_url": "https://x/4"},
    {"id": 5, "title": "Mitarbeiter interne Logistik (m/w/d)", "location": {"name": "Parsdorf, Bavaria, Germany"}, "absolute_url": "https://x/5"},
]}
PERSONIO = b"""<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs><position><id>42</id><office>M\xc3\xbcnchen</office><department>Data</department>
<name>(Pflicht-)Praktikum / Werkstudium KI &amp; Prozessautomatisierung</name><employmentType>intern</employmentType>
<createdAt>2026-11-20T09:00:00+01:00</createdAt>
<jobDescriptions><jobDescription><name>Aufgaben</name><value>Python, Prozesse, Automatisierung</value></jobDescription></jobDescriptions>
</position></workzag-jobs>"""


class ParseTests(unittest.TestCase):
    def test_arbeitsagentur_v4(self):
        items = feed.parse_arbeitsagentur(BA_V4)
        self.assertEqual([i["id"] for i in items], ["ba-10000-1", "ba-10000-2"])
        self.assertEqual(items[0]["location"], "München")
        self.assertEqual(items[0]["url"], "https://www.arbeitsagentur.de/jobsuche/jobdetail/10000-1")
        self.assertEqual(items[0]["start"], "2027-06-01")

    def test_arbeitsagentur_other_shape(self):
        item = feed.parse_arbeitsagentur(BA_OTHER)[0]
        self.assertEqual((item["company"], item["title"], item["location"]), ("Trainee AG", "Trainee Data Analytics", "Garching"))

    def test_arbeitsagentur_v6(self):
        item = feed.parse_arbeitsagentur(BA_V6)[0]
        self.assertEqual((item["id"], item["company"], item["location"], item["start"], item["published"]), ("ba-123-S", "BMW AG", "München", "2027-01-18", "2026-12-09"))
        self.assertEqual(item["url"], "https://www.arbeitsagentur.de/jobsuche/jobdetail/123-S")
        self.assertEqual(feed.score(item, CONFIG), ["fach", "praktikum", "muenchen"])

    def test_greenhouse(self):
        items = feed.parse_greenhouse(GREENHOUSE, "NavVis")
        self.assertEqual(items[0]["id"], "gh-navvis-1")
        self.assertEqual(items[0]["published"], "2026-12-02")

    def test_personio(self):
        item = feed.parse_personio(PERSONIO, "Voltaro", "voltaro")[0]
        self.assertEqual(item["url"], "https://voltaro.jobs.personio.de/job/42")
        self.assertEqual(item["location"], "München")
        self.assertIn("Automatisierung", item["text"])


class SelectionTests(unittest.TestCase):
    def test_relevant(self):
        ba = feed.parse_arbeitsagentur(BA_V4)
        gh = feed.parse_greenhouse(GREENHOUSE, "NavVis")
        self.assertTrue(feed.relevant(ba[0], CONFIG))
        self.assertFalse(feed.relevant(ba[1], CONFIG), "Schülerpraktikum")
        self.assertTrue(feed.relevant(gh[0], CONFIG))
        self.assertFalse(feed.relevant(gh[1], CONFIG), "kein Praktikum")
        self.assertFalse(feed.relevant(gh[2], CONFIG), "nicht im Raum München")
        self.assertFalse(feed.relevant(gh[3], CONFIG), "nur Werkstudium")
        self.assertFalse(feed.relevant(gh[4], CONFIG), "„interne“ ist kein Praktikum")
        self.assertFalse(feed.relevant(feed.parse_arbeitsagentur(BA_OTHER)[0], CONFIG), "Trainee ohne Praktikum")
        self.assertTrue(feed.relevant(feed.parse_personio(PERSONIO, "Voltaro", "voltaro")[0], CONFIG))

    def test_score(self):
        ba = feed.parse_arbeitsagentur(BA_V4)[0]
        self.assertEqual(feed.score(ba, CONFIG), ["fach", "praktikum", "umschulung", "muenchen"])
        gh = feed.parse_greenhouse(GREENHOUSE, "NavVis")[0]
        self.assertEqual(feed.score(gh, CONFIG), ["fach", "praktikum", "muenchen"])


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.today = dt.date(2026, 12, 10)

    def found(self):
        items = feed.parse_arbeitsagentur(BA_V4) + feed.parse_greenhouse(GREENHOUSE, "NavVis")
        for item in items:
            item["sourceKey"] = "Arbeitsagentur" if item["id"].startswith("ba-") else "Greenhouse NavVis"
        return items

    def test_new_and_kept(self):
        sources = [{"name": "Arbeitsagentur", "ok": True}, {"name": "Greenhouse NavVis", "ok": True}]
        first = feed.merge({}, self.found(), sources, CONFIG, self.today)
        self.assertEqual({i["id"] for i in first["items"]}, {"ba-10000-1", "gh-navvis-1"})
        self.assertEqual(first["items"][0]["id"], "ba-10000-1", "mehr Punkte zuerst")
        later = feed.merge(first, self.found(), sources, CONFIG, self.today + dt.timedelta(days=3))
        self.assertTrue(all(i["firstSeen"] == "2026-12-10" and i["lastSeen"] == "2026-12-13" for i in later["items"]))

    def test_gone_and_failed_source(self):
        sources = [{"name": "Arbeitsagentur", "ok": True}, {"name": "Greenhouse NavVis", "ok": True}]
        first = feed.merge({}, self.found(), sources, CONFIG, self.today)
        failed = [{"name": "Arbeitsagentur", "ok": True}, {"name": "Greenhouse NavVis", "ok": False, "error": "x"}]
        nxt = feed.merge(first, [], failed, CONFIG, self.today + dt.timedelta(days=1))
        state = {i["id"]: i["active"] for i in nxt["items"]}
        self.assertEqual(state, {"ba-10000-1": False, "gh-navvis-1": True})
        dropped = feed.merge(nxt, [], sources, CONFIG, self.today + dt.timedelta(days=60))
        self.assertEqual(dropped["items"], [])


class CollectTests(unittest.TestCase):
    def test_failures_are_isolated_and_eu_fallback(self):
        calls = []

        def fetcher(url, headers=None):
            calls.append(url)
            if "arbeitsagentur" in url:
                if "/v6/" in url:
                    raise urllib.error.HTTPError(url, 403, "No match", {}, io.BytesIO())
                return json.dumps(BA_V4).encode()
            if "jobs.personio.de" in url:
                raise urllib.error.HTTPError(url, 404, "nf", {}, io.BytesIO())
            if url.startswith("https://boards-api.greenhouse.io/"):
                raise urllib.error.HTTPError(url, 404, "nf", {}, io.BytesIO())
            if "greenhouse" in url:
                return json.dumps(GREENHOUSE).encode()
            return PERSONIO

        found, sources = feed.collect(CONFIG, fetcher)
        status = {s["name"]: s["ok"] for s in sources}
        self.assertTrue(status["Arbeitsagentur"], "Rückfall auf v4")
        self.assertTrue(any("/v4/" in c for c in calls))
        self.assertTrue(any("jobs.personio.com" in c for c in calls), "Rückfall auf .com")
        self.assertTrue(status["Greenhouse NavVis"])
        self.assertTrue(all(status[f"Personio {b['firma']}"] for b in CONFIG["personio"]))
        self.assertTrue(any("boards-api.eu.greenhouse.io" in c for c in calls))
        self.assertTrue(all(i["sourceKey"] for i in found))


if __name__ == "__main__":
    unittest.main()
