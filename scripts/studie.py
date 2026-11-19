#!/usr/bin/env python3
"""Studiehulp.

Zet je cursusbestanden in de map studie/<Vak>/ (pdf, pptx, docx, txt of md).
Voor elk nieuw of gewijzigd bestand maakt Gemini een samenvatting, begrippen,
meerkeuzevragen en open vragen. Alles komt in docs/data/studie.json.
"""
from __future__ import annotations

import base64
import hashlib
import sys
import time
from pathlib import Path

import lib
import site_builder

STUDIE = lib.ROOT / "studie"
STATE = lib.DATA / "studie.json"
EXTS = {".pdf", ".pptx", ".docx", ".txt", ".md"}
MAX_PDF = 18 * 1024 * 1024
MAX_CHARS = 400_000

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "titel": {"type": "STRING"},
        "samenvatting": {"type": "STRING"},
        "kernpunten": {"type": "ARRAY", "items": {"type": "STRING"}},
        "begrippen": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "term": {"type": "STRING"}, "uitleg": {"type": "STRING"}}, "required": ["term", "uitleg"]}},
        "meerkeuze": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "vraag": {"type": "STRING"},
            "opties": {"type": "ARRAY", "items": {"type": "STRING"}},
            "juist": {"type": "INTEGER"},
            "uitleg": {"type": "STRING"}}, "required": ["vraag", "opties", "juist", "uitleg"]}},
        "open_vragen": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "vraag": {"type": "STRING"}, "antwoord": {"type": "STRING"}}, "required": ["vraag", "antwoord"]}},
    },
    "required": ["titel", "samenvatting", "kernpunten", "begrippen", "meerkeuze", "open_vragen"],
}

PROMPT = """Je bent een goede studiecoach. Hieronder staat cursusmateriaal van het vak "{vak}" (bestand: {bestand}).
Maak er studiemateriaal van in dezelfde taal als de cursus (meestal Nederlands), in eenvoudige, duidelijke taal.

- titel: een korte, duidelijke titel voor dit hoofdstuk
- samenvatting: 5 tot 8 zinnen die de kern uitleggen
- kernpunten: de {n_kern} belangrijkste dingen om te onthouden
- begrippen: de belangrijkste begrippen met een korte uitleg (max. 15)
- meerkeuze: {n_mc} meerkeuzevragen met telkens 4 opties; "juist" is het nummer (0 tot 3) van het juiste antwoord;
  "uitleg" zegt in één of twee zinnen waarom dat het juiste antwoord is. Wissel de plaats van het juiste antwoord af.
- open_vragen: {n_open} examenachtige open vragen met een goed modelantwoord

Baseer je alleen op het materiaal. Verzin geen dingen die er niet in staan."""


def sha1(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


def extract(p: Path) -> list[dict]:
    ext = p.suffix.lower()
    if ext == ".pdf":
        b = p.read_bytes()
        if len(b) > MAX_PDF:
            raise ValueError("PDF is groter dan 18 MB. Splits hem op in kleinere delen.")
        return [{"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(b).decode()}}]
    if ext == ".pptx":
        from pptx import Presentation
        out = []
        for n, slide in enumerate(Presentation(str(p)).slides, 1):
            bits = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                    bits.append(shape.text_frame.text.strip())
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        bits.append(" | ".join(c.text.strip() for c in row.cells))
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
                bits.append("Notities: " + slide.notes_slide.notes_text_frame.text.strip())
            if bits:
                out.append(f"--- Slide {n} ---\n" + "\n".join(bits))
        text = "\n\n".join(out)
    elif ext == ".docx":
        import docx
        d = docx.Document(str(p))
        text = "\n".join(par.text for par in d.paragraphs if par.text.strip())
        for t in d.tables:
            for row in t.rows:
                text += "\n" + " | ".join(c.text.strip() for c in row.cells)
    else:
        text = p.read_text(encoding="utf-8", errors="ignore")
    if not text.strip():
        raise ValueError("Er staat geen tekst in dit bestand (enkel afbeeldingen?). Exporteer het als PDF.")
    return [{"text": text[:MAX_CHARS]}]


def files() -> list[Path]:
    if not STUDIE.exists():
        return []
    return sorted(p for p in STUDIE.rglob("*")
                  if p.is_file() and p.suffix.lower() in EXTS and p.name.upper() != "LEESMIJ.MD"
                  and not any(part.startswith(".") for part in p.relative_to(STUDIE).parts))


def vak_of(p: Path) -> str:
    rel = p.relative_to(STUDIE)
    return rel.parts[0] if len(rel.parts) > 1 else "Algemeen"


def clean(res: dict) -> dict:
    mc = []
    for q in res.get("meerkeuze") or []:
        opts = [str(o) for o in (q.get("opties") or [])][:6]
        j = q.get("juist")
        if len(opts) >= 2 and isinstance(j, int) and 0 <= j < len(opts):
            mc.append({"vraag": q.get("vraag", ""), "opties": opts, "juist": j, "uitleg": q.get("uitleg", "")})
    res["meerkeuze"] = mc
    return res


def main() -> int:
    st = lib.settings()["studie"]
    state = lib.load_json(STATE, {"docs": {}})
    present = {str(p.relative_to(STUDIE)): p for p in files()}
    # verwijderde bestanden ook uit de site halen
    for key in list(state["docs"]):
        if key not in present:
            lib.log(f"Weg: {key}")
            del state["docs"][key]
    todo = [(k, p) for k, p in present.items()
            if state["docs"].get(k, {}).get("sha") != sha1(p) or state["docs"][k].get("fout")]
    lib.log(f"{len(present)} bestanden, {len(todo)} nieuw of gewijzigd.")
    failed = 0
    for i, (key, p) in enumerate(todo[: st["max_per_keer"]]):
        if i:
            time.sleep(8)  # rustig aan voor de gratis limiet
        vak = vak_of(p)
        lib.log(f"→ {key}")
        entry = {"vak": vak, "bestand": p.name, "sha": sha1(p), "verwerkt": lib.now().isoformat(timespec="minutes")}
        try:
            prompt = PROMPT.format(vak=vak, bestand=p.name, n_kern=st["kernpunten"],
                                   n_mc=st["meerkeuze"], n_open=st["open_vragen"])
            res = lib.gemini(extract(p) + [{"text": prompt}], schema=SCHEMA)
            entry["inhoud"] = clean(lib.parse_json(res["text"]))
            entry["model"] = res["model"]
        except Exception as e:  # noqa: BLE001
            failed += 1
            entry["fout"] = str(e)[:300]
            lib.log(f"  ! {e}")
        state["docs"][key] = entry
        lib.save_json(STATE, state)  # na elk bestand opslaan
    if len(todo) > st["max_per_keer"]:
        lib.log(f"Nog {len(todo) - st['max_per_keer']} bestanden te gaan: die komen bij de volgende keer.")
    state["updated"] = lib.now().isoformat(timespec="minutes")
    lib.save_json(STATE, state)
    site_builder.build()
    return 1 if failed and failed == len(todo[: st["max_per_keer"]]) else 0


if __name__ == "__main__":
    sys.exit(main())
