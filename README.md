# Thor's radar

Drie hulpjes die vanzelf draaien op GitHub, met je gratis Gemini-sleutel:

| Tool | Wat doet het | Wanneer |
|---|---|---|
| ✦ **Kansen-radar** | Zoekt hackathons, wedstrijden, events en workshops in België | Elke maandagochtend |
| ◎ **Jobradar** | Zoekt stages, studentenjobs en starterjobs rond innovatie | Elke maandagochtend |
| ❋ **Studiehulp** | Maakt van je cursus een samenvatting, flashcards en oefenvragen | Telkens als je een bestand in `studie/` zet |

## Bekijken
1. Klik op **Code → Download ZIP** en pak de zip uit.
2. Open `docs/index.html` in je browser.

## Cursus toevoegen (Studiehulp)
1. Ga naar de map `studie` en klik op **Add file → Upload files**.
2. Sleep er een map in met de naam van het vak (bv. `Marketing`), of losse bestanden.
   Werkt met PDF, PowerPoint (.pptx), Word (.docx), .txt en .md.
3. Klik op **Commit changes**. Na een paar minuten is het klaar: download de zip opnieuw.

Een bestand verwijderen uit `studie/` haalt het ook van de site.

## Zelf aanpassen (met het potloodje ✏️ op github.com)
| Wat | Waar |
|---|---|
| Wat de Kansen-radar zoekt | `config/kansen.md` |
| Welke jobs de Jobradar zoekt | `config/jobs.md` |
| Aantallen, hoe lang dingen blijven staan, AI-modellen | `config/settings.json` |
| De layout | `scripts/site_builder.py` |

## Meteen vernieuwen
**Actions → Kansen- en jobradar → Run workflow** (kies allebei, kansen of jobs).

## Goed om te weten
- Gemini zoekt zelf op Google. Elke link wordt gecontroleerd: werkt hij niet, dan zie je een
  🔎 *zoeklink* die een Google-zoekopdracht opent.
- De sleutel staat veilig in **Settings → Secrets and variables → Actions** als `GEMINI_API_KEY`.
- Verbruik: een paar vragen per week voor de radars, één vraag per cursusbestand. Ruim binnen de gratis limiet.
- De repo is privé. Alleen jij ziet alles.
