#!/usr/bin/env python3
"""Prüft, welche Arbeitgeber öffentliche Stellenboards haben (Greenhouse, Ashby, Personio).

Schreibt probe.json: je Kandidat und System, ob abrufbar, Board-Name, Anzahl Stellen und Beispieltitel.
Nur so werden Boards eingebunden, die einem Arbeitgeber zugeordnet und erfolgreich abgerufen wurden.
"""
import json, pathlib, urllib.error, urllib.request, xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent
UA = {"User-Agent": "internship-feed-probe/1.0"}
CANDIDATES = {
    "360 Consulting": ["360consulting"], "GAF Geospatial": ["gaf", "gafag"], "WIGeoGIS": ["wigeogis"],
    "Idealworks": ["idealworks"], "processand": ["processand"], "Esri Deutschland": ["esrideutschland", "esri"],
    "European Space Imaging": ["euspaceimaging", "europeanspaceimaging"], "Celonis": ["celonis"],
    "Alexander Thamm": ["alexanderthamm", "at"], "BMW Group": ["bmwgroup", "bmw"], "OroraTech": ["ororatech"],
    "Airbus": ["airbus"], "IABG": ["iabg"], "Vokal + Partner": ["vokal"], "DLR": ["dlr"],
    "Stadtwerke München": ["swm"], "bayernets": ["bayernets"], "Bayernwerk": ["bayernwerk"], "MVV": ["mvv"],
    "valantic": ["valantic"], "MaibornWolff": ["maibornwolff"], "iteratec": ["iteratec"], "inovex": ["inovex"],
    "msg": ["msg", "msggroup"], "Reply": ["reply"], "Sulzer": ["sulzer"], "MVI Group": ["mvigroup", "mvi"],
    "deerstreet": ["deerstreet"], "Voltaro": ["voltaro"], "Accenture": ["accenture"], "Capgemini": ["capgemini"],
    "Deloitte": ["deloitte"], "PwC": ["pwc"], "KPMG": ["kpmg"], "Siemens": ["siemens"], "MAN Truck & Bus": ["man", "mantruckandbus"],
    "Infineon": ["infineon"], "MTU Aero Engines": ["mtu", "mtuaeroengines"], "Rohde & Schwarz": ["rohdeschwarz"],
    "Isar Aerospace": ["isaraerospace"], "Flughafen München": ["munichairport"], "Lufthansa Group": ["lufthansa"],
    "ADAC": ["adac"], "Allianz": ["allianz"], "Munich Re": ["munichre"], "MEAG": ["meag"], "Paulaner": ["paulaner"],
    "BONAGO": ["bonago"], "SKOPOS GROUP": ["skopos", "skoposgroup"], "NavVis": ["navvis"],
    "Quantum-Systems": ["quantumsystems", "quantum-systems"], "3D Mapping Solutions": ["3dmapping", "3d-mapping"],
    "LDBV": ["ldbv"], "IBM": ["ibm"], "Fraunhofer": ["fraunhofer"],
}

def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return r.read()

def greenhouse(token):
    for host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
        try:
            board = json.loads(get(f"https://{host}/v1/boards/{token}"))
            jobs = json.loads(get(f"https://{host}/v1/boards/{token}/jobs")).get("jobs", [])
            return {"ok": True, "host": host, "name": board.get("name"), "jobs": len(jobs), "sample": [(j.get("title"), (j.get("location") or {}).get("name")) for j in jobs[:4]]}
        except Exception as error:
            last = str(error)
    return {"ok": False, "error": last}

def ashby(token):
    try:
        data = json.loads(get(f"https://api.ashbyhq.com/posting-api/job-board/{token}"))
        jobs = data.get("jobs", [])
        return {"ok": True, "jobs": len(jobs), "sample": [(j.get("title"), j.get("location"), j.get("jobUrl")) for j in jobs[:4]]}
    except Exception as error:
        return {"ok": False, "error": str(error)}

def personio(token):
    for domain in ("jobs.personio.de", "jobs.personio.com"):
        try:
            root = ET.fromstring(get(f"https://{token}.{domain}/xml?language=de"))
            pos = list(root.iter("position"))
            return {"ok": True, "domain": domain, "jobs": len(pos), "sample": [(p.findtext("name"), p.findtext("office")) for p in pos[:4]]}
        except Exception as error:
            last = str(error)
    return {"ok": False, "error": last}

result = {}
for company, tokens in CANDIDATES.items():
    result[company] = {}
    for token in tokens:
        for name, check in (("greenhouse", greenhouse), ("ashby", ashby), ("personio", personio)):
            outcome = check(token)
            if outcome["ok"] or f"{name}:{token}" not in result[company]:
                result[company][f"{name}:{token}"] = outcome
found = {c: {k: v for k, v in r.items() if v["ok"]} for c, r in result.items()}
(ROOT / "probe.json").write_text(json.dumps({"found": {c: v for c, v in found.items() if v}, "all": result}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(json.dumps({c: list(v) for c, v in found.items() if v}, ensure_ascii=False, indent=1))
