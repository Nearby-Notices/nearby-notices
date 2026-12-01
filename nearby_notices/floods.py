"""Flood alerts and warnings in force near a place, from each nation's own flood warning service, for the banner on the
results page and the outlines on its map. Fetched by this server, so nothing about the visitor is passed on.

England: the Environment Agency's flood-monitoring API (live alerts and warnings, each with its area's outline).
Scotland: SEPA's public flood warning areas service, which carries the live local warnings with their outlines, and
SEPA's flood alert areas, matched to SEPA's live Floodline feed of regional flood alerts.
Wales: Natural Resources Wales' live warnings API (free key, NN_NRW_KEY; 10 calls a minute), read whole every two
minutes and filtered by distance here, so a busy day never runs past its limit; area outlines from DataMapWales.
Without the key, Wales has the flood-risk map layer but no live warnings, and the page says so.
Northern Ireland has no public flood warning feed.

Every message is the agency's own words, shown as written, with a link to the agency's page. Results are kept for ten
minutes per point and distance; area outlines, which rarely change, for a day.
"""
from __future__ import annotations

import math
import os
import re
import threading
import time
import xml.etree.ElementTree as ET

import httpx

from . import config

EA = "https://environment.data.gov.uk/flood-monitoring/id/floods"
EA_PAGE = "https://check-for-flooding.service.gov.uk/target-area/{code}"
SEPA_BASE = "https://services-eu1.arcgis.com/jj6fR2HO7enbrICO/arcgis/rest/services"
SEPA_WARNINGS = SEPA_BASE + "/Flood_Warning_Areas_(public)_view/FeatureServer/0/query"
SEPA_ALERT_AREAS = SEPA_BASE + "/Floodline/FeatureServer/1/query"
SEPA_FEED = "https://floodline.sepa.org.uk/feed"
SEPA_PAGE = "https://floodline.sepa.org.uk/live-flood-information/"
NRW_ALL = "https://api.naturalresources.wales/floodwarnings/v3/all"
NRW_WFS = "https://datamap.gov.wales/geoserver/inspire-nrw/ows"
NRW_PAGE = "https://flood-warning.naturalresources.wales/?culture=en-GB"
NRW_KEY = os.environ.get("NN_NRW_KEY", "")
NRW_SECONDS = 120                  # the whole of Wales, once every two minutes at most
CACHE_SECONDS = 600
OUTLINE_SECONDS = 24 * 3600
MAX_ITEMS = 12
MAX_OUTLINE_POINTS = 400          # per area, after simplifying: enough to see the area, small enough to send

LABELS = {1: "Severe flood warning", 2: "Flood warning", 3: "Flood alert"}
SOURCES = {"England": "Environment Agency", "Scotland": "SEPA (Scottish Environment Protection Agency)",
           "Wales": "Natural Resources Wales", "Northern Ireland": None}

_lock = threading.Lock()
_cache: dict[tuple, tuple[float, dict]] = {}
_outlines: dict[str, tuple[float, dict | None]] = {}
_feed: list = [0.0, []]
_wales: list = [0.0, []]


def _get(client: httpx.Client, url: str, params: dict | None = None, timeout: float = 12) -> httpx.Response:
    r = client.get(url, params=params, headers={"User-Agent": config.USER_AGENT, "Accept": "application/json"},
                   timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    return r


# ---- outlines -------------------------------------------------------------------------------------------------

def _rdp(points: list, tol: float) -> list:
    """Ramer-Douglas-Peucker: drop the points that bend a line by less than tol (in degrees)."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a][:2], points[b][:2]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5
        far, at = 0.0, None
        for i in range(a + 1, b):
            x, y = points[i][:2]
            # a closed ring starts and ends on the same point: measure from that point instead of from a line
            d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm if norm > 1e-12 else ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
            if d > far:
                far, at = d, i
        if at is not None and far > tol:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [p for p, k in zip(points, keep) if k]


def simplify(geometry: dict | None, max_points: int = MAX_OUTLINE_POINTS) -> dict | None:
    """A Polygon or MultiPolygon cut down to at most about max_points points, coordinates to five decimal places
    (about a metre). Tiny parts that vanish when simplified are dropped."""
    if not geometry or geometry.get("type") not in ("Polygon", "MultiPolygon"):
        return None
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    tol = 0.0002
    for _ in range(12):
        out = []
        for poly in polys:
            rings = [[[round(x, 5), round(y, 5)] for x, y, *_ in _rdp(ring, tol)] for ring in poly]
            rings = [r for r in rings if len(r) >= 4]
            if rings:
                out.append(rings)
        if sum(len(r) for p in out for r in p) <= max_points or not out:
            break
        tol *= 1.8
    return {"type": "MultiPolygon", "coordinates": out} if out else None


def _ea_outline(client: httpx.Client, code: str, url: str) -> dict | None:
    with _lock:
        hit = _outlines.get(code)
        if hit and time.time() - hit[0] < OUTLINE_SECONDS:
            return hit[1]
    try:
        features = _get(client, url.replace("http://", "https://", 1), timeout=15).json().get("features") or []
        shape = simplify(features[0]["geometry"]) if features else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        shape = None
    with _lock:
        _outlines[code] = (time.time(), shape)
    return shape


# ---- England --------------------------------------------------------------------------------------------------

def england(client: httpx.Client, lat: float, lon: float, km: float) -> list[dict]:
    items = _get(client, EA, {"lat": lat, "long": lon, "dist": round(km, 1)}).json().get("items") or []
    out = []
    for i in items:
        level = int(i.get("severityLevel") or 4)
        if level > 3:                       # 4 = no longer in force
            continue
        area = i.get("floodArea") or {}
        code = i.get("floodAreaID") or area.get("notation") or ""
        out.append({"source": "Environment Agency", "level": level, "label": LABELS[level],
                    "area": i.get("description") or "", "river": area.get("riverOrSea") or "",
                    "message": (i.get("message") or "").strip(), "raised": i.get("timeRaised") or "",
                    "url": EA_PAGE.format(code=code) if code else "https://check-for-flooding.service.gov.uk/",
                    "_outline": (code, area.get("polygon"))})
    return out


# ---- Scotland -------------------------------------------------------------------------------------------------

def _level(severity: str) -> int:
    s = (severity or "").lower()
    return 1 if "severe" in s else 2 if "warning" in s else 3


def _sepa_feed(client: httpx.Client) -> list[dict]:
    """SEPA's live Floodline feed: one item per alert or warning in force, titled 'A FLOOD ALERT has been issued for X'."""
    with _lock:
        if time.time() - _feed[0] < CACHE_SECONDS:
            return _feed[1]
    root = ET.fromstring(_get(client, SEPA_FEED).content)
    items = []
    for it in root.findall("./channel/item"):
        title = it.findtext("title") or ""
        m = re.match(r"\s*An?\s+(SEVERE FLOOD WARNING|FLOOD WARNING|FLOOD ALERT)\s+has been issued for\s+(.+?)\s*$", title, re.IGNORECASE)
        if m:
            items.append({"kind": m.group(1).upper(), "area": m.group(2), "link": it.findtext("link") or SEPA_PAGE,
                          "text": re.sub(r"\s+", " ", it.findtext("description") or "").strip(), "date": it.findtext("pubDate") or ""})
    with _lock:
        _feed[:] = [time.time(), items]
    return items


def scotland(client: httpx.Client, lat: float, lon: float, km: float) -> list[dict]:
    near = {"geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326, "distance": int(km * 1000),
            "units": "esriSRUnit_Meter", "spatialRel": "esriSpatialRelIntersects", "f": "geojson", "outSR": 4326}
    try:
        feed = _sepa_feed(client)
    except (httpx.HTTPError, ET.ParseError):
        feed = []
    links = {f["area"].lower(): f["link"] for f in feed}
    out = []
    warnings = _get(client, SEPA_WARNINGS, {**near, "where": "severity IS NOT NULL", "returnGeometry": "true",
                                            "geometryPrecision": 5, "maxAllowableOffset": 0.0003,
                                            "outFields": "fwa_name,severity,message,startTime,alert_area"}).json()
    for f in (warnings.get("features") or [])[:MAX_ITEMS]:
        p = f.get("properties") or {}
        level = _level(p.get("severity"))
        name = p.get("fwa_name") or ""
        out.append({"source": "SEPA", "level": level, "label": LABELS[level], "area": name, "river": "",
                    "message": (p.get("message") or "").strip(), "raised": p.get("startTime") or "",
                    "url": links.get(name.lower(), SEPA_PAGE), "outline": simplify(f.get("geometry"))})
    # Regional flood alerts: the alert areas that reach this place, matched by name to the live feed.
    areas = _get(client, SEPA_ALERT_AREAS, {**near, "returnGeometry": "false", "outFields": "NAME"}).json()
    names = {(f.get("properties") or {}).get("NAME", "").lower() for f in areas.get("features") or []}
    for f in feed:
        if f["kind"] == "FLOOD ALERT" and f["area"].lower() in names:
            out.append({"source": "SEPA", "level": 3, "label": LABELS[3], "area": f["area"], "river": "",
                        "message": f["text"], "raised": f["date"], "url": f["link"], "outline": None})
    return out


# ---- Wales ----------------------------------------------------------------------------------------------------

def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def _nrw_outline(client: httpx.Client, code: str) -> dict | None:
    """The outline of a Welsh warning (code ...FW...) or alert (code ...WA...) area from DataMapWales, by its code."""
    with _lock:
        hit = _outlines.get("nrw:" + code)
        if hit and time.time() - hit[0] < OUTLINE_SECONDS:
            return hit[1]
    layer = "inspire-nrw:NRW_FLOOD_WARNING" if "FW" in code[3:6].upper() else "inspire-nrw:NRW_FLOOD_WATCH_AREAS"
    shape = None
    if re.fullmatch(r"[0-9A-Za-z]+", code):
        try:
            r = _get(client, NRW_WFS, {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": layer,
                                       "outputFormat": "application/json", "srsName": "EPSG:4326", "count": 1,
                                       "CQL_FILTER": f"fwd_tacode='{code}'"}, timeout=15)
            features = r.json().get("features") or []
            shape = simplify(features[0]["geometry"]) if features else None
        except (httpx.HTTPError, ValueError, KeyError, IndexError):
            shape = None
    with _lock:
        _outlines["nrw:" + code] = (time.time(), shape)
    return shape


def wales(client: httpx.Client, lat: float, lon: float, km: float) -> list[dict]:
    with _lock:
        fresh = time.time() - _wales[0] < NRW_SECONDS
        features = _wales[1]
    if not fresh:
        r = client.get(NRW_ALL, headers={"Ocp-Apim-Subscription-Key": NRW_KEY, "User-Agent": config.USER_AGENT,
                                         "Accept": "application/json"}, timeout=12)
        r.raise_for_status()
        features = r.json().get("features") or []
        with _lock:
            _wales[:] = [time.time(), features]
    out = []
    for f in features:
        p = f.get("properties") or {}
        try:
            level = int(float(p.get("SEVERITYVALUE") or 4))
            flon, flat = (f.get("geometry") or {}).get("coordinates")[:2]
        except (TypeError, ValueError):
            continue
        if level > 3 or _km(lat, lon, flat, flon) > km + 3:     # the point is the area's middle; areas run along rivers
            continue
        raised = p.get("TIMERAISED") or ""
        if str(raised).isdigit():
            raised = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(int(raised) / 1000))
        out.append({"source": "Natural Resources Wales", "level": level, "label": LABELS[level], "area": p.get("DESCRIPTION") or "",
                    "river": "", "message": (p.get("RIM_ENGLISH") or "").strip(), "raised": raised, "url": NRW_PAGE,
                    "_code": p.get("FWACODE") or ""})
    return out


# ---- all ------------------------------------------------------------------------------------------------------

def near(lat: float, lon: float, miles: float, country: str | None, client: httpx.Client | None = None) -> dict:
    """Flood alerts and warnings in force within the distance of the point, most serious first, for the place's
    own nation. Returns {"items": [...], "source": agency or None, "note": a line for the page or ""}."""
    country = country if country in SOURCES else "England"
    key = (round(lat, 3), round(lon, 3), round(miles, 1), country)
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    own = client is None
    client = client or httpx.Client()
    km = max(1.0, miles * 1.609344)
    try:
        if country == "England":
            items = sorted(england(client, lat, lon, km), key=lambda i: (i["level"], i["area"]))
            for i in items[:MAX_ITEMS]:
                code, url = i.pop("_outline")
                i["outline"] = _ea_outline(client, code, url) if code and url else None
            for i in items[MAX_ITEMS:]:
                i.pop("_outline", None)
                i["outline"] = None
            note = ""
        elif country == "Scotland":
            items, note = scotland(client, lat, lon, km), ""
        elif country == "Wales" and NRW_KEY:
            items = sorted(wales(client, lat, lon, km), key=lambda i: (i["level"], i["area"]))
            for n, i in enumerate(items):
                code = i.pop("_code")
                i["outline"] = _nrw_outline(client, code) if code and n < MAX_ITEMS else None
            note = ""
        elif country == "Wales":
            items = []
            note = ("Live flood warnings for Wales come from Natural Resources Wales, which needs a key this service does not "
                    "have yet; check Natural Resources Wales directly. The flood risk map below covers Wales.")
        else:
            items = []
            note = "Northern Ireland has no public flood warning service to show here."
    finally:
        if own:
            client.close()
    items.sort(key=lambda i: (i["level"], i["area"]))
    result = {"items": items[:MAX_ITEMS], "count": len(items), "source": SOURCES.get(country), "country": country, "note": note}
    with _lock:
        _cache[key] = (time.time(), result)
        for k in [k for k, (t, _) in _cache.items() if time.time() - t > CACHE_SECONDS]:
            del _cache[k]
    return result
