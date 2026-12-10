# Praktikums-Feed (internship-feed)

Importdienst für die Bewerbungs-App. Sucht täglich Praktika im Raum München, die zum IHK-Pflichtpraktikum der Umschulung zum Fachinformatiker für Daten- und Prozessanalyse passen (Zeitraum 07.06.2027 bis 01.02.2028), und schreibt sie nach `feed.json`. Die App liest diese Datei in den Reitern „Dashboard“ und „Stellenfeed“.

Die App selbst ist statisch und speichert im Browser. Abrufe mit Zugangsdaten und Zeitplan laufen deshalb hier in GitHub Actions; das Repo ist der dauerhafte Speicher.

## Quellen

| Quelle | Art | Stand |
|---|---|---|
| Adzuna | allgemeine Stellensuche (API) | braucht `ADZUNA_APP_ID` und `ADZUNA_APP_KEY`, sonst „Nicht eingerichtet“ |
| Greenhouse | Firmenboards NavVis, Isar Aerospace, Celonis, Capgemini (EU-Board) | live geprüft |
| Personio | XML-Feeds Idealworks, OroraTech, MaibornWolff | live geprüft (OroraTech und MaibornWolff derzeit ohne Stellen) |
| Personio Voltaro | XML-Feed | nicht vorhanden (404), wird als Fehler angezeigt |
| Ashby | öffentliche Boards | Adapter fertig, bisher kein Board eines Arbeitgebers aus der Liste gefunden |
| Arbeitsagentur | optional | ausgeschaltet; erst mit offiziell freigegebenem Zugang aktivieren |

Welche Firmen öffentliche Boards haben, prüft `probe.py` (Actions → „Quellen prüfen“ → Run workflow). Das Ergebnis steht in `probe.json`.

## Einordnung je Treffer

- **Felder:** Unternehmen, Rolle, Ort, Quelle, Quellen-ID, Anzeigenlink, Bewerbungsfrist, frühester Beginn, Dauer, Veröffentlichung, Funddatum. Frist, Beginn und Dauer werden aus dem Anzeigentext gelesen, wenn die Quelle sie nicht als Feld liefert; sonst bleiben sie leer und die App zeigt „nicht angegeben“.
- **Zulassung:** „IHK-Umschulung ausdrücklich möglich“, „IHK-Zulassung klären“ oder „Studium vorausgesetzt“, nach Stichwörtern im Text.
- **Zeitraum:** „Zeitraum passt“, „Teilzeitraum“, „Zeitraum klären“ (Beginn oder Dauer offen) oder „Außerhalb deines Zeitraums“.
- **Passung:** 0 bis 5 Punkte, dieselben Kriterien wie in der App, dazu ein kurzer Passungsgrund.
- **Dubletten:** zusammengeführt über Quellen-ID, normalisierte URL oder gleiche Firma, Rolle und Ort. Firmenboards gehen vor Suchmaschinen.
- **Ausfälle:** Eine fehlgeschlagene Quelle schließt keine Treffer; der letzte erfolgreiche Abruf bleibt im Status. Nicht mehr ausgeschriebene Treffer bleiben 45 Tage sichtbar.

Alle Stichwörter, Suchbegriffe, Firmen und der Zielzeitraum stehen in `config.json`.

## Einrichten

1. Adzuna-Konto unter https://developer.adzuna.com/ anlegen.
2. Im Repo: Settings → Secrets and variables → Actions → New repository secret: `ADZUNA_APP_ID` und `ADZUNA_APP_KEY`.
3. Actions → „Praktikums-Feed“ → Run workflow. Danach läuft der Import täglich um 05:17 UTC.

## Lokal starten

```bash
git clone https://github.com/robpi82/internship-feed.git
cd internship-feed
cp .env.example .env        # Zugangsdaten eintragen
python3 -m unittest discover -s tests
python3 feed.py             # schreibt feed.json und zeigt den Status je Quelle
```

Python 3.10 oder neuer, keine Zusatzpakete. Wer die App lokal gegen die eigene `feed.json` testen will, trägt in `dist/js/data.js` der App bei `feedUrl` den Pfad zur Datei ein und startet einen lokalen Server, zum Beispiel `python3 -m http.server` im Ordner über beiden Projekten.
