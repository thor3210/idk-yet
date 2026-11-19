#!/usr/bin/env python3
"""Kansen-radar en Jobradar.

Gemini zoekt zelf op Google naar events/wedstrijden (kansen) of vacatures (jobs),
elke link wordt gecontroleerd, en alles wordt bewaard in docs/data/<soort>.json.

Gebruik:  python scripts/radar.py            -> allebei
          python scripts/radar.py kansen     -> enkel kansen
          python scripts/radar.py jobs       -> enkel jobs
"""
from __future__ import annotations

import datetime as dt
import sys
from concurrent.futures import ThreadPoolExecutor

import lib
import site_builder

KANSEN_TYPES = ["Hackathon", "Wedstrijd", "Event", "Workshop", "Netwerk", "Beurs of subsidie", "Andere"]
JOB_TYPES = ["Stage", "Studentenjob", "Starter", "Junior", "Andere"]

PROMPT_KANSEN = """Vandaag is {today}. Zoek met Google Search naar echte kansen in België voor mij.

OVER MIJ EN WAT IK ZOEK
{profiel}

OPDRACHT
- Zoek dingen die tussen vandaag en {until} plaatsvinden, of waarvoor je je nu nog kan inschrijven.
- Alleen in België, of online en open voor mensen uit België.
- Alleen echte dingen die je via Google Search gevonden hebt. Verzin niets. Niets dat al voorbij is.
- Zoek breed: kijk bij verschillende organisatoren en steden, niet alleen bij één site.
- Geef {n_min} tot {n_max} items, de meest interessante eerst.

ANTWOORD
Alleen een JSON-lijst, zonder tekst ervoor of erna. Elk item ziet er zo uit:
{{"titel": "...", "type": "{types}",
  "datum": "YYYY-MM-DD (eerste dag) of leeg", "datum_tekst": "bv. '3 en 4 december' of 'doorlopend'",
  "deadline": "YYYY-MM-DD (laatste dag om in te schrijven) of leeg",
  "plaats": "stad, of 'Online'", "organisator": "...", "prijs": "bv. 'Gratis' of '€15' of leeg",
  "url": "link naar de officiële pagina", "waarom": "één korte zin waarom dit iets voor mij is"}}
"""

PROMPT_JOBS = """Vandaag is {today}. Zoek met Google Search naar echte vacatures in België voor mij.

OVER MIJ EN WAT IK ZOEK
{profiel}

OPDRACHT
- Alleen vacatures die in de laatste {dagen} dagen geplaatst zijn en nog openstaan.
- Zoek op verschillende sites: VDAB, Jobat, StepStone, Indeed, LinkedIn, Student.be, en websites van bedrijven zelf.
- Alleen echte vacatures die je via Google Search gevonden hebt. Verzin niets.
- Geef {n_min} tot {n_max} vacatures, de beste match eerst.

ANTWOORD
Alleen een JSON-lijst, zonder tekst ervoor of erna. Elk item ziet er zo uit:
{{"titel": "functietitel", "bedrijf": "...", "plaats": "stad, of 'Remote'",
  "type": "{types}", "geplaatst": "YYYY-MM-DD of leeg", "bron": "site waar het op staat, bv. 'VDAB'",
  "url": "link naar de vacature", "match": 1-5 (hoe goed past dit bij mij, 5 = perfect),
  "waarom": "één korte zin waarom dit bij mij past"}}
"""


def _clean_kans(it: dict) -> dict | None:
    titel = str(it.get("titel") or "").strip()
    if not titel:
        return None
    typ = str(it.get("type") or "").strip()
    return {
        "titel": titel,
        "type": typ if typ in KANSEN_TYPES else "Andere",
        "datum": lib.iso_or_empty(it.get("datum")),
        "datum_tekst": str(it.get("datum_tekst") or "").strip(),
        "deadline": lib.iso_or_empty(it.get("deadline")),
        "plaats": str(it.get("plaats") or "").strip(),
        "organisator": str(it.get("organisator") or "").strip(),
        "prijs": str(it.get("prijs") or "").strip(),
        "url": str(it.get("url") or "").strip(),
        "waarom": str(it.get("waarom") or "").strip(),
    }


def _clean_job(it: dict) -> dict | None:
    titel = str(it.get("titel") or "").strip()
    if not titel:
        return None
    typ = str(it.get("type") or "").strip()
    try:
        match = max(1, min(5, int(it.get("match") or 3)))
    except (TypeError, ValueError):
        match = 3
    return {
        "titel": titel,
        "bedrijf": str(it.get("bedrijf") or "").strip(),
        "plaats": str(it.get("plaats") or "").strip(),
        "type": typ if typ in JOB_TYPES else "Andere",
        "geplaatst": lib.iso_or_empty(it.get("geplaatst")),
        "bron": str(it.get("bron") or "").strip(),
        "url": str(it.get("url") or "").strip(),
        "match": match,
        "waarom": str(it.get("waarom") or "").strip(),
    }


def _check_links(items: list[dict], who_key: str) -> None:
    """Controleert elke link. Werkt een link niet, dan wordt het een Google-zoeklink."""
    with ThreadPoolExecutor(max_workers=8) as ex:
        oks = list(ex.map(lambda i: lib.url_ok(i["url"]), items))
    for it, ok in zip(items, oks):
        it["zoeklink"] = not ok
        if not ok:
            it["url"] = lib.search_link(f'{it["titel"]} {it.get(who_key, "")}'.strip())
    log_ok = sum(oks)
    lib.log(f"  Links: {log_ok}/{len(items)} werken rechtstreeks, de rest wordt een zoeklink.")


def _merge(kind: str, items: list[dict], who_key: str, keep_days: int, run_day: dt.date) -> dict:
    path = lib.DATA / f"{kind}.json"
    state = lib.load_json(path, {"items": {}})
    run = run_day.isoformat()
    for it in items:
        key = lib.norm(f'{it["titel"]} {it.get(who_key, "")}')
        old = state["items"].get(key, {})
        it["first_seen"] = old.get("first_seen", run)
        it["last_seen"] = run
        state["items"][key] = it
    # opruimen: voorbije dingen en dingen die al lang niet meer gevonden zijn
    cutoff = (run_day - dt.timedelta(days=keep_days)).isoformat()
    keep = {}
    for key, it in state["items"].items():
        if it["last_seen"] < cutoff:
            continue
        if kind == "kansen":
            end = it.get("datum") or ""
            if end and end < run and not (it.get("deadline") and it["deadline"] >= run):
                continue
            if not end and it.get("deadline") and it["deadline"] < run:
                continue
        keep[key] = it
    state = {"updated": lib.now().isoformat(timespec="minutes"), "last_run": run, "items": keep}
    lib.save_json(path, state)
    return state


def run(kind: str) -> None:
    st = lib.settings()[kind]
    t = lib.today()
    lib.log(f"== {kind} ==")
    if kind == "kansen":
        prompt = PROMPT_KANSEN.format(
            today=lib.nice_date(t.isoformat(), True), until=lib.nice_date((t + dt.timedelta(weeks=st["weken_vooruit"])).isoformat()),
            profiel=lib.read_config("kansen.md"), n_min=st["min"], n_max=st["max"], types="|".join(KANSEN_TYPES))
        clean, who = _clean_kans, "organisator"
    else:
        prompt = PROMPT_JOBS.format(
            today=lib.nice_date(t.isoformat(), True), dagen=st["dagen_terug"],
            profiel=lib.read_config("jobs.md"), n_min=st["min"], n_max=st["max"], types="|".join(JOB_TYPES))
        clean, who = _clean_job, "bedrijf"

    items: list[dict] = []
    for attempt in range(2):  # soms antwoordt Gemini met slechte JSON: dan nog één keer proberen
        res = lib.gemini([{"text": prompt}], search=True)
        try:
            raw = lib.parse_json(res["text"])
            if isinstance(raw, dict):
                raw = next((v for v in raw.values() if isinstance(v, list)), [])
            items = [c for c in (clean(i) for i in raw if isinstance(i, dict)) if c]
            break
        except (ValueError, TypeError) as e:
            lib.log(f"  ! Antwoord was geen bruikbare JSON ({e}), opnieuw…")
    if not items:
        raise RuntimeError("Gemini gaf geen bruikbare resultaten.")
    # dubbels in hetzelfde antwoord weghalen
    seen, uniq = set(), []
    for it in items:
        k = lib.norm(f'{it["titel"]} {it.get(who, "")}')
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    lib.log(f"  {len(uniq)} resultaten gevonden.")
    _check_links(uniq, who)
    state = _merge(kind, uniq, who, st["bewaar_dagen"], t)
    lib.log(f"  Opgeslagen: {len(state['items'])} items in totaal.")


def main() -> int:
    kinds = sys.argv[1:] or ["kansen", "jobs"]
    ok = 0
    for kind in kinds:
        try:
            run(kind)
            ok += 1
        except Exception as e:  # noqa: BLE001
            lib.log(f"!! {kind} mislukt: {e}")
    site_builder.build()
    return 0 if ok == len(kinds) else 1


if __name__ == "__main__":
    sys.exit(main())
