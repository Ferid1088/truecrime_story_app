"""Places for the zoom maps: the geocoder (config, default OpenStreetMap Nominatim, credited on screen) finds a place and its granularity, and names the steps the camera
passes. Geocodes are cached; requests carry a descriptive User-Agent and are spaced out. The map itself is drawn by the zoom-map renderer (app/documentary/zoom_map)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import time
from pathlib import Path

import httpx

from app.core.ai_config import ai_config
from app.documentary.storage import cases_root

_last_request = 0.0


def cache_dir() -> Path:
    d = cases_root().parent / "map_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


async def _polite_get(client: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    global _last_request
    wait = 1.0 - (time.monotonic() - _last_request)
    if wait > 0:
        await asyncio.sleep(wait)
    _last_request = time.monotonic()
    r = await client.get(url, **kw)
    r.raise_for_status()
    return r


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


# ---------------------------------------------------------------------------
# place granularity + zoom chain (pure)
# ---------------------------------------------------------------------------

# Nominatim addresstype (or place type) -> granularity of the map story.
_GRANULARITY = {
    "country": "country",
    "state": "state", "region": "state", "province": "state",
    "county": "county", "state_district": "county", "district": "county",
    "municipality": "county",
    "city": "city",
    "town": "town",
    "village": "village", "hamlet": "village", "isolated_dwelling": "village",
    "farm": "village", "locality": "village",
    "suburb": "suburb", "city_district": "suburb", "borough": "suburb",
    "quarter": "suburb", "neighbourhood": "suburb", "city_block": "suburb",
    "road": "road",
    "building": "building", "house_number": "building", "house_name": "building",
    "amenity": "building", "shop": "building", "tourism": "building",
    "office": "building", "craft": "building", "man_made": "building",
    "railway": "building", "aeroway": "building", "historic": "building",
    "emergency": "building", "military": "building", "club": "building",
}
# Natural/land-use features are shown whole: their extent decides the zoom.
_AREA_CLASSES = {"natural", "landuse", "leisure", "waterway", "water"}
_AREA_TYPES = {
    "wood", "forest", "park", "nature_reserve", "protected_area", "national_park",
    "heath", "moor", "wetland", "scrub", "grassland", "meadow", "water", "lake",
    "reservoir", "river", "beach", "bay", "valley", "peak", "ridge", "cliff",
    "island", "islet", "garden", "cemetery", "farmland", "quarry",
}

def granularity(result: dict) -> str:
    """Granularity of one Nominatim result: country | state | county |
    city | town | village | suburb | road | building | area | unknown."""
    cls = str(result.get("class") or result.get("osm_class") or "").lower()
    typ = str(result.get("type") or result.get("osm_type") or "").lower()
    at = str(result.get("addresstype") or "").lower()
    if cls in _AREA_CLASSES or typ in _AREA_TYPES:
        return "area"
    if cls == "boundary" and typ not in ("administrative", ""):
        return "area"  # historic/protected boundaries (a forest district)
    if at in _GRANULARITY:
        return _GRANULARITY[at]
    if cls == "highway":
        return "road"
    if cls == "place" and typ in _GRANULARITY:
        return _GRANULARITY[typ]
    if cls in _GRANULARITY:
        return _GRANULARITY[cls]
    return "unknown"


def _bbox(result: dict) -> list[float] | None:
    """[south, north, west, east] from Nominatim's boundingbox."""
    bb = result.get("boundingbox") or result.get("bbox")
    try:
        s, n, w, e = (float(x) for x in bb)
    except (TypeError, ValueError):
        return None
    return [s, n, w, e] if n >= s and e >= w else None


def as_point(p) -> tuple[float, float] | None:
    """(lat, lon) of a place info dict or a (lat, lon) pair; None otherwise."""
    if p is None:
        return None
    if isinstance(p, dict):
        try:
            return float(p["lat"]), float(p["lon"])
        except (KeyError, TypeError, ValueError):
            return None
    try:
        lat, lon = p
        return float(lat), float(lon)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# geocoding
# ---------------------------------------------------------------------------


def _place_info(x: dict) -> dict:
    return {"lat": float(x["lat"]), "lon": float(x["lon"]),
            "display_name": x.get("display_name"),
            "granularity": granularity(x), "bbox": _bbox(x),
            "addresstype": x.get("addresstype"), "osm_class": x.get("class"),
            "osm_type": x.get("type"), "place_rank": x.get("place_rank"), "address": x.get("address") or {}}


def step_names(geo: dict, place: str) -> list[str]:
    """The places a zoom passes, widest first, from the geocoder's address: country, region (state and county),
    town, then the place itself. A level the address does not have is left out; the place is always last."""
    a = geo.get("address") or {}
    country = a.get("country")
    state = a.get("state") or a.get("region") or a.get("province")
    region = " \u00b7 ".join(x for x in (state, a.get("county")) if x)
    town = next((a[k] for k in ("city", "town", "village", "municipality", "hamlet", "suburb") if a.get(k)), None)
    names = [x for x in (country, region, town) if x]
    label = place.split(",")[0].strip()
    return [*[n for n in names if n != label], label]


def _fold(t: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFKD", t or "").lower()
    return "".join(ch for ch in t if not unicodedata.combining(ch)).replace("ß", "ss")


async def _lookup(place: str, client: httpx.AsyncClient | None,
                  near: tuple[float, float] | None = None) -> list[dict] | None:
    """The geocoder's places named like `place` (cached per query; with `near` the geocoder is
    asked to prefer that area, under its own cache entry). None: the geocoder could not be asked."""
    maps = ai_config.maps
    bias = ("" if near is None else f"|{round(near[0], 1)},{round(near[1], 1)}")
    key = hashlib.sha1((place.lower() + bias).encode()).hexdigest()[:16]
    f = cache_dir() / f"geo7_{key}.json"
    if f.exists():
        res = json.loads(f.read_text())
    else:
        own = client is None
        if own:
            from app.core.provider_guard import guard_real_provider
            guard_real_provider("map/geocoder", "construct an HTTP client")
        client = client or httpx.AsyncClient(
            timeout=25, headers={"User-Agent": ai_config.visual_search.user_agent})
        params: dict = {"q": place, "format": "json", "limit": 5, "addressdetails": 1, "accept-language": "en"}
        if near is not None:
            params["limit"] = maps.near_limit
            d = maps.near_viewbox_degrees
            params["viewbox"] = f"{near[1] - d},{near[0] + d},{near[1] + d},{near[0] - d}"
            params["bounded"] = 1
        try:
            r = await _polite_get(client, maps.geocoder_url, params=params)
            res = r.json()
        except (httpx.HTTPError, ValueError):
            return None
        finally:
            if own:
                await client.aclose()
        res = [_place_info(x) for x in res or [] if "lat" in x and "lon" in x]
        f.write_text(json.dumps(res))
    # The result must really be that place: every word of the name (before
    # the first comma) appears in the result ("Bundesstraße 188" is not
    # "An der Bundesstraße").
    words = [w for w in re.findall(r"\w+", _fold(place.split(",")[0])) if len(w) > 1 or w.isdigit()]
    return [x for x in res if all(w in _fold(x.get("display_name") or "") for w in words)]


def place_fallbacks(place: str) -> list[str]:
    """The names to try for a place, most specific first: the name itself, the name without its trailing words down to two
    words ("Cunningham Court Residence, Ohio" -> "Cunningham Court, Ohio"), then the region after the first comma."""
    head, _, tail = place.partition(",")
    words, names = head.split(), [place]
    for n in range(len(words) - 1, 1, -1):
        names.append(" ".join(words[:n]) + (f", {tail.strip()}" if tail.strip() else ""))
    if tail.strip():
        names.append(tail.strip())
    return list(dict.fromkeys(names))


async def geocode(place: str, client: httpx.AsyncClient | None = None,
                  near: tuple[float, float] | None = None) -> dict | None:
    """The first of `place_fallbacks(place)` the geocoder can find (a made-up name such as "Cunningham Court Residence" is
    not a place of its own), see `_geocode_exact`."""
    for name in place_fallbacks(place):
        found = await _geocode_exact(name, client, near)
        if found:
            return found
    return None


async def _geocode_exact(place: str, client: httpx.AsyncClient | None = None,
                         near: tuple[float, float] | None = None) -> dict | None:
    """{"lat", "lon", "display_name", "granularity", "bbox" ([s, n, w,
    e]), "addresstype", "osm_class", "osm_type", "place_rank"} or None.
    Several places share a name (there is more than one "Wilhelmshof"):
    with `near` (a place of the same case) the closest match wins; when even
    that one is far away (the case's own "Rocky Point" is not among the geocoder's first
    answers) the geocoder is asked again to prefer the area of `near`.
    Results cached per query."""
    res = await _lookup(place, client)
    if res is None:
        return None
    if near is None:
        return res[0] if res else None
    best = min(res, key=lambda x: _km(near, (x["lat"], x["lon"])), default=None)
    if best is None or _km(near, (best["lat"], best["lon"])) > ai_config.maps.near_retry_km:
        biased = await _lookup(place, client, near)
        if biased:
            best = min(biased + ([best] if best else []), key=lambda x: _km(near, (x["lat"], x["lon"])))
    return best
