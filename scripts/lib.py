"""Gedeelde hulpfuncties: Gemini aanspreken, gegevens opslaan, links controleren."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DOCS = ROOT / "docs"
DATA = DOCS / "data"
TZ = ZoneInfo("Europe/Brussels")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

MONTHS = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]
MONTHS_LONG = ["januari", "februari", "maart", "april", "mei", "juni", "juli",
               "augustus", "september", "oktober", "november", "december"]
DAYS = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]


def log(msg: str) -> None:
    print(msg, flush=True)


def now() -> dt.datetime:
    return dt.datetime.now(TZ)


def today() -> dt.date:
    return now().date()


def settings() -> dict:
    return json.loads((CONFIG / "settings.json").read_text(encoding="utf-8"))


def read_config(name: str) -> str:
    """Leest een tekstbestand uit config/ en laat regels met # weg."""
    lines = (CONFIG / name).read_text(encoding="utf-8").splitlines()
    return "\n".join(l for l in lines if not l.lstrip().startswith("#")).strip()


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def iso_or_empty(s) -> str:
    s = str(s or "").strip()[:10]
    try:
        dt.date.fromisoformat(s)
        return s
    except ValueError:
        return ""


def nice_date(iso: str, with_day: bool = False) -> str:
    if not iso:
        return ""
    d = dt.date.fromisoformat(iso[:10])
    txt = f"{d.day} {MONTHS_LONG[d.month - 1]} {d.year}"
    return f"{DAYS[d.weekday()]} {txt}" if with_day else txt


# ------------------------------------------------------------------ Gemini

class GeminiError(RuntimeError):
    pass


def gemini(parts: list, *, search: bool = False, schema: dict | None = None, timeout: int = 300) -> dict:
    """Stuurt één vraag naar Gemini en probeert de modellen uit settings.json na elkaar.

    search=True laat Gemini zelf googelen (Google Search grounding).
    Geeft {"text", "sources", "model"} terug.
    """
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiError("Geen GEMINI_API_KEY gevonden. Zet die bij Settings > Secrets and variables > Actions.")
    gen = {"temperature": 0.3}
    if schema:
        gen.update(responseMimeType="application/json", responseSchema=schema)
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": gen}
    if search:
        body["tools"] = [{"google_search": {}}]
    payload = json.dumps(body).encode("utf-8")
    last = "onbekend"
    for model in settings()["models"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            req = urllib.request.Request(url, data=payload, headers={
                "Content-Type": "application/json", "x-goog-api-key": key})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    res = json.load(r)
                cand = (res.get("candidates") or [{}])[0]
                text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", [])
                               if not p.get("thought"))
                if not text.strip():
                    raise ValueError(f"leeg antwoord (reden: {cand.get('finishReason', '?')})")
                sources = []
                for ch in (cand.get("groundingMetadata") or {}).get("groundingChunks") or []:
                    w = ch.get("web") or {}
                    if w.get("uri"):
                        sources.append({"uri": w["uri"], "title": w.get("title", "")})
                log(f"  Gemini gelukt met {model} ({len(sources)} bronnen).")
                return {"text": text, "sources": sources, "model": model}
            except urllib.error.HTTPError as e:
                raw = e.read().decode("utf-8", "ignore")
                detail = raw[:200].replace("\n", " ")
                quota = sorted(set(re.findall(r'"quotaId":\s*"([^"]+)"', raw)))
                last = f"{model} HTTP {e.code}: {', '.join(quota) or detail}"
                log(f"  ! {last}")
                if any("PerDay" in q for q in quota):
                    break  # daglimiet op: wachten helpt niet, probeer het volgende model
                if e.code in (429, 500, 503) and attempt < 2:
                    time.sleep(25 * (attempt + 1))
                    continue
                break
            except Exception as e:  # noqa: BLE001
                last = f"{model}: {e}"
                log(f"  ! {last}")
                break
    raise GeminiError(f"Gemini lukte met geen enkel model. Laatste fout: {last}")


def parse_json(text: str):
    """Haalt JSON uit een antwoord, ook als er ```json ... ``` of tekst rond staat."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    starts = [i for i in (t.find("["), t.find("{")) if i >= 0]
    if not starts:
        raise ValueError("geen JSON in het antwoord")
    s = min(starts)
    end = t.rfind("]" if t[s] == "[" else "}")
    return json.loads(t[s:end + 1])


# ------------------------------------------------------------------ links

def url_ok(url: str) -> bool:
    """Bestaat deze link echt? (sites die robots weren tellen als 'waarschijnlijk wel')."""
    if not url or not url.startswith(("http://", "https://")):
        return False
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={
            "User-Agent": UA, "Accept-Language": "nl-BE,nl;q=0.9,en;q=0.7"})
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                return r.status < 400
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return False
            if e.code in (400, 405, 501) and method == "HEAD":
                continue
            return True  # 401/403/429/999...: site blokkeert robots, pagina bestaat wellicht
        except Exception:  # noqa: BLE001
            if method == "HEAD":
                continue
            return False
    return False


def search_link(query: str) -> str:
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)


def domain(url: str) -> str:
    return urllib.parse.urlparse(url or "").netloc.lower().removeprefix("www.")
