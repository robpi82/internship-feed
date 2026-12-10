# Praktikums-Feed

Sucht jeden Morgen nach Praktikumsstellen im Raum München, die zur Umschulung als Fachinformatiker für Daten- und Prozessanalyse passen, und schreibt sie nach `feed.json`. Die Bewerbungs-App liest diese Datei im Reiter „Feed“.

## Quellen
- Jobsuche der Bundesagentur für Arbeit, Angebotsart Praktikum/Trainee, 40 km um München. Die Schnittstelle ist nicht offiziell dokumentiert, sondern von [bundesAPI](https://github.com/bundesAPI/jobsuche-api) beschrieben. Ändert die Arbeitsagentur sie, meldet der Feed diese Quelle als fehlerhaft.
- Karriereseiten auf Greenhouse (NavVis, Isar Aerospace) und Personio (Idealworks). Voltaro bietet keinen öffentlichen Personio-Feed an.

## Passung
Jede Stelle bekommt 0 bis 5 Punkte, einen je erfülltem Kriterium. Erkannt wird das über Stichwörter in Titel und Beschreibung, daher ist es eine grobe Vorsortierung. In der App kannst du die Kriterien je Stelle anpassen.

| Kriterium | Erkannt an |
|---|---|
| Aufgaben passen zu Daten- und Prozessanalyse | z. B. Daten, Analytics, Prozess, SQL, Python |
| Passt zu deinem Hintergrund | z. B. GIS, Geo, Mapping, Fernerkundung, Frontend |
| Praktikum ausgeschrieben | Quelle Praktikum oder „Praktikum/Intern“ im Titel |
| Umschulung berücksichtigt | Umschulung, Fachinformatiker, IHK |
| Arbeitsort München | Ort München/Munich |

## Anpassen
Alles steht in `config.json`: Suchbegriffe, Umkreis, Firmen, Stichwörter. Eine Firma auf Greenhouse ergänzt du mit dem Kürzel aus der Adresse `job-boards.greenhouse.io/KÜRZEL`, eine Personio-Firma mit dem Kürzel aus `KÜRZEL.jobs.personio.de`. Nach dem Speichern läuft der Feed sofort neu.

## Läufe
- Automatisch täglich um 05:17 UTC.
- Manuell: Reiter **Actions** → **Praktikums-Feed** → **Run workflow**.
- Stellen, die nicht mehr ausgeschrieben sind, bleiben 45 Tage als „nicht mehr ausgeschrieben“ im Feed.

Feed-Adresse für die App: `https://raw.githubusercontent.com/robpi82/internship-feed/main/feed.json`
