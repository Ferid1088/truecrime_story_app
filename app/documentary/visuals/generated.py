"""Generated visuals the plan asks for — maps and document cards — become
ordinary library assets (provider "generated"), so the renderer only
ever sees files. Text that appears on screen (dates, quotes, place
names, labels) is localized per language at production time.
"""

from __future__ import annotations

import asyncio
import json
import re

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.db.models import Case, VisualAsset, VisualPlan
from app.documentary.visuals import maps as MAPS
from app.providers.generation import get_generation_provider
from app.services.tracking import stamp_run, track_run


async def _case_anchor(db: Session, case: Case, place: str) -> tuple[float, float] | None:
    """Where the case happens: the first place of the case that was
    mapped before (so an ambiguous name resolves near it)."""
    first = (db.query(VisualAsset)
             .filter(VisualAsset.case_id == case.id, VisualAsset.asset_type == "map",
                     VisualAsset.location.isnot(None), VisualAsset.location != place)
             .order_by(VisualAsset.id).first())
    if first is None:
        return None
    geo = await MAPS.geocode(first.location)
    return (geo["lat"], geo["lon"]) if geo else None


async def _previous_point(previous) -> tuple[float, float] | None:
    if isinstance(previous, str):
        geo = await MAPS.geocode(previous)
        return (geo["lat"], geo["lon"]) if geo else None
    return MAPS.as_point(previous)


async def zoom_info(db: Session, case: Case, place: str, previous=None, returns: int = 0) -> dict | None:
    """Where a zoom-in map beat goes: the place's coordinates and granularity (cached geocoding),
    and the place shown before it (the route variant starts there). None: the place cannot be found."""
    prev = await _previous_point(previous)
    geo = await MAPS.geocode(place, near=prev or await _case_anchor(db, case, place))
    if not geo:
        return None
    after = None
    if isinstance(previous, dict) and previous.get("place") and previous["place"] != place:
        after = {"place": previous["place"], "lat": previous["lat"], "lon": previous["lon"]}
    return {"place": place, "lat": geo["lat"], "lon": geo["lon"], "names": MAPS.step_names(geo, place),
            "granularity": geo.get("granularity") or "city", "return": returns, "after": after}


async def _zoom_info_retried(db: Session, case: Case, place: str, previous, returns: int) -> dict:
    """The zoom info of a place, asked again when it fails (config zoom_map.limits stage_retries); a place that still cannot be found stops the plan with the reason: no other map and no
    other picture is put in its place without the owner knowing."""
    from app.documentary.zoom_map.shot import ZoomMapFailed

    limits = ai_config.zoom().limits
    attempts = int(limits["stage_retries"]) + 1
    for attempt in range(1, attempts + 1):
        info = await zoom_info(db, case, place, previous, returns)
        if info:
            return info
        if attempt < attempts:
            await asyncio.sleep(float(limits["stage_retry_wait_seconds"]))
    raise ZoomMapFailed(f"The map place '{place}' could not be found after {attempts} attempts (geocoding). No other map or picture is used in its place: "
                        "correct the place or fix the geocoder and run the planning again.")


async def materialize(db: Session, case: Case, plan_row: VisualPlan) -> dict:
    """Find and attach what the plan's map shots need: the zoom info of each place."""
    plan = json.loads(plan_row.plan_json or "{}")
    if any(s["command"] == "SHOW_MAP" for pb in plan.get("beats") or [] for s in pb["shots"]) and not (ai_config.zoom_map is not None and ai_config.zoom_map.enabled):
        raise RuntimeError("The plan has map shots but the zoom maps are switched off (zoom_map.enabled): switch them on; no other kind of map exists.")
    reqs = {b["beat_id"]: b for b in json.loads(plan_row.requirements_json or "{}").get("beats", [])}
    stats = {"maps": 0}
    previous: dict | None = None            # the film's previously mapped place: the next map is a route from it
    for pb in plan.get("beats") or []:
        req = reqs.get(pb["beat_id"], {})
        for s in pb["shots"]:
            if s["command"] != "SHOW_MAP":
                continue
            place = s.get("map_place") or req.get("map_place")
            if not place:
                raise RuntimeError(f"Beat {pb['beat_id']} asks for a map but names no place: the plan has to say where.")
            info = await _zoom_info_retried(db, case, place, previous, int(s.get("map_return") or 0))
            s["map_zoom"] = info
            s["map_info"] = {"place": place, "granularity": info["granularity"], "after_place": (previous or {}).get("place")}
            previous = {"place": place, "lat": info["lat"], "lon": info["lon"]}
            stats["maps"] += 1
    plan_row.plan_json = json.dumps(plan, ensure_ascii=False)
    db.commit()
    return stats


# ---------------------------------------------------------------------------
# on-screen text per language
# ---------------------------------------------------------------------------

MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"],
    "de": ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
           "September", "Oktober", "November", "Dezember"],
    "fa": ["ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن", "ژوئیه", "اوت",
           "سپتامبر", "اکتبر", "نوامبر", "دسامبر"],
    "ar": ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس",
           "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
           "septiembre", "octubre", "noviembre", "diciembre"],
    "it": ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
           "settembre", "ottobre", "novembre", "dicembre"],
    "fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"],
    "pt": ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
           "setembro", "outubro", "novembro", "dezembro"],
    "tr": ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
           "Eylül", "Ekim", "Kasım", "Aralık"],
    "sv": ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti",
           "september", "oktober", "november", "december"],
}
# The month on a card's big date, in capitals (Turkish capitals are not str.upper(): i is İ, ı is I).
MONTH_ABBREVIATIONS = {
    "es": ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"],
    "it": ["GEN", "FEB", "MAR", "APR", "MAG", "GIU", "LUG", "AGO", "SET", "OTT", "NOV", "DIC"],
    "fr": ["JANV", "FÉVR", "MARS", "AVR", "MAI", "JUIN", "JUIL", "AOÛT", "SEPT", "OCT", "NOV", "DÉC"],
    "pt": ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"],
    "tr": ["OCA", "ŞUB", "MAR", "NİS", "MAY", "HAZ", "TEM", "AĞU", "EYL", "EKİ", "KAS", "ARA"],
    "sv": ["JAN", "FEB", "MAR", "APR", "MAJ", "JUN", "JUL", "AUG", "SEP", "OKT", "NOV", "DEC"],
}
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def format_date(text: str, language: str) -> str | None:
    """'16 July 2007' / 'July 16, 2007' / 'July 2007' / '2007' -> localized.
    None when the text is not a plain date (then the localizer handles it)."""
    t = " ".join(text.replace(",", " ").split())
    months = {m.lower(): i for i, m in enumerate(MONTHS["en"])}
    day = month = year = None
    for tok in t.split():
        low = tok.lower().rstrip(".")
        low = re.sub(r"(st|nd|rd|th)$", "", low) if low[:1].isdigit() else low
        if low in months:
            month = months[low]
        elif low.isdigit() and len(low) == 4:
            year = low
        elif low.isdigit() and 1 <= int(low) <= 31:
            day = int(low)
        elif low not in ("of", "the", "on"):
            return None
    if year is None:
        return None
    m = MONTHS[language if language in MONTHS else "en"]
    if language == "de":
        out = " ".join(filter(None, [f"{day}." if day else None,
                                     m[month] if month is not None else None, year]))
    elif language in ("es", "pt"):          # "13 de noviembre de 2007", "noviembre de 2007"
        out = " de ".join(filter(None, [str(day) if day else None,
                                        m[month] if month is not None else None, year]))
    elif language == "fr":                  # "1er novembre 2007", "13 novembre 2007"
        out = " ".join(filter(None, [("1er" if day == 1 else str(day)) if day else None,
                                     m[month] if month is not None else None, year]))
    elif language in ("fa", "ar"):
        out = " ".join(filter(None, [str(day) if day else None,
                                     m[month] if month is not None else None, year]))
        if language == "fa":
            out = out.translate(_FA_DIGITS)
    else:
        out = " ".join(filter(None, [str(day) if day else None,
                                     m[month] if month is not None else None, year]))
    return out


LABELS = {
    "illustration": {"en": "Illustrative image", "de": "Symbolbild",
                     "fa": "تصویر نمادین", "ar": "صورة تعبيرية", "es": "Imagen ilustrativa",
                     "it": "Immagine illustrativa", "fr": "Image d'illustration",
                     "pt": "Imagem ilustrativa", "tr": "Temsili görsel", "sv": "Illustrativ bild"},
    "translated_quote": {"en": "", "de": "Übersetzung", "fa": "ترجمه", "ar": "ترجمة", "es": "Traducción",
                         "it": "Traduzione", "fr": "Traduction", "pt": "Tradução", "tr": "Çeviri", "sv": "Översättning"},
}

LOCALIZER_SYSTEM = prompt("documentary/visuals/generated/localizer_system")


async def localize_texts(db: Session, case_id: int, items: dict[str, str],
                         language: str, narration_excerpt: str = "") -> dict[str, str]:
    """{id: english} -> {id: localized}. Dates are formatted
    deterministically; everything else goes to role overlay_localizer."""
    out, todo = {}, {}
    for k, v in items.items():
        if language == "en":
            out[k] = v
            continue
        d = format_date(v, language) if k.startswith("date") else None
        if d:
            out[k] = d
        else:
            todo[k] = v
    if todo:
        from app.documentary.spoken import LANG_NAMES

        gen = get_generation_provider()
        with track_run(db, case_id, f"Overlay Localizer ({language})",
                       input_summary=f"{len(todo)} texts") as run:
            data, res = await run_agent("visuals.localize_overlays", gen, json.dumps({"language": language, "texts": todo,
                            "narration_excerpt": narration_excerpt[:3000]},
                           ensure_ascii=False), system=LOCALIZER_SYSTEM.format(name=LANG_NAMES.get(language, language)))
            stamp_run(run, res, "overlay_localizer")
        texts = (data or {}).get("texts") or {}
        for k, v in todo.items():
            t = texts.get(k)
            out[k] = str(t).strip().strip("\"«»“”„") if t else v
    return out
