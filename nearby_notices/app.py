"""The web app: one search box, results as a list, grouped by kind, or on a map, with plain English beside the
verbatim notice, and a privacy page.

No cookies, no accounts. What the user types is used for the search and not stored. Access logs are off;
the only counters are daily totals with no identifiers. Notices are read by a background worker so the
page returns at once; a small script then asks /status every few seconds and swaps in each card as it is
ready, so the page never reloads under the reader. The search itself lives in search.py, shared with the MCP server.
"""
from __future__ import annotations

import logging
import re
import threading
from datetime import date
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import (
    config,
    extract,
    floods,
    food,
    gazette,
    geo,
    groups,
    kinds,
    places,
    progress,
    ratelimit,
    search,
    store,
    worker,
)
from .categories import ALLOWED, EXCLUDED

logging.getLogger("uvicorn.access").disabled = True
ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="Nearby Notices", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
templates = Jinja2Templates(directory=ROOT / "templates")
# Pages, the food layer's JSON and the stylesheet are text: compressed they travel at about a fifth of the size
# (the food layer for one search was 256 KB uncompressed).
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Searches cost Gazette and model calls; the rest is cheap. Limits per client per minute, with no address kept (see ratelimit.py).
LIMITS = {"/search": config.SEARCHES_PER_MINUTE, "/feedback": 30, "/food": 20, "/floods": 20}


FRONT_PAGES = {"/", "/about", "/privacy"}
# The landing and Privacy pages are also published as plain pages on an always-on host (deploy/build_front.py), so they
# appear at once while this server wakes. From there, the search bar asks this server how a search is going and nudges it
# awake; only those two read-only addresses answer that host.
FRONT_ORIGINS = {"https://nearbynotices.co.uk", "https://www.nearbynotices.co.uk"}
FRONT_READS = {"/progress", "/health"}


@app.middleware("http")
async def _frame_rule(request: Request, call_next):
    """Only this site and its GitHub Pages front may show these pages in a frame, so no other site can wrap them.
    Files under /static are kept by the browser: a file named with ?v= changes its number whenever it changes, so it
    is kept for a year; the rest (icons) for a day. Without this every page view asked again for every file."""
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = f"frame-ancestors 'self' {config.PAGES_FRONT}"
    origin = request.headers.get("origin", "")
    if origin in FRONT_ORIGINS and request.url.path in FRONT_READS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    if request.url.path.startswith("/static/") and response.status_code == 200:
        versioned = "v" in request.query_params
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if versioned else "public, max-age=86400"
    elif request.url.path in FRONT_PAGES and response.status_code == 200:
        # The front pages are the same for everyone. A returning visitor's browser shows its own copy at once (for a week)
        # and fetches a fresh one in the background, which also wakes a server that has gone quiet.
        response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=604800"
    return response


@app.middleware("http")
async def _limit(request: Request, call_next):
    limit = LIMITS.get(request.url.path)
    if limit is not None:
        forwarded = request.headers.get("x-forwarded-for", "")
        address = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "")
        if not ratelimit.allow(address, limit):
            return PlainTextResponse("Too many requests from your connection in the last minute. Please wait a moment and try again.",
                                     status_code=429, headers={"Retry-After": "60"})
    return await call_next(request)

DISCLAIMER = ("Not affiliated with The Gazette, the Food Standards Agency, the Government or any council. This tool shows "
              "public information in plain English and does not give advice. Always check the original.")
_ID = re.compile(r"^\d{1,12}$")


def nice_date(s: str) -> str:
    try:
        return date.fromisoformat(s[:10]).strftime("%-d %B %Y")
    except (ValueError, TypeError):
        return s or ""


templates.env.filters["nice_date"] = nice_date


def _ctx(request: Request, **kw) -> dict:
    return {"request": request, "disclaimer": DISCLAIMER, "allowed": ALLOWED, "excluded": EXCLUDED,
            "group_name": groups.group_name, "group_colour": groups.group_colour, "icons": groups.ICONS, "units": geo.UNITS,
            "unit_choices": {u: spec["choices"] for u, spec in geo.UNITS.items()},
            "since_choices": config.SINCE_CHOICES, "since": config.DEFAULT_SINCE_DAYS, **kw}


def _get_ready() -> None:
    """Everything slow that the first page does not need: the summary writers, the restart warm-up (database reads on
    the file share), the model library (about ten seconds to import on half a processor) and the notice-kind model.
    Run in a thread, so the server answers the first visitor as soon as it is up, instead of after all of this."""
    for step in (worker.start, worker.warm_up, extract.preload, kinds.info):
        try:
            step()
        except Exception as e:  # noqa: BLE001 each step is retried on first real use; a failure here must not stop the others
            logging.getLogger("nearby_notices").warning("startup step %s failed: %s", step.__name__, type(e).__name__)


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_get_ready, name="get-ready", daemon=True).start()


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, "home.html", _ctx(request, distance=config.DEFAULT_DISTANCE_MILES, unit="mi"))


@app.get("/search", response_class=HTMLResponse)
def search_page(request: Request, place: str = "", distance: float | None = None, unit: str = "mi", view: str = "map",
                since: int | None = None):
    unit = geo.unit_key(unit)
    distance = geo.choose_distance(distance if distance is not None else config.DEFAULT_DISTANCE_MILES, unit)
    since = search.choose_since(since)
    try:
        found = search.find(place, distance, unit, report=progress.reporter(place), since_days=since)
    except (gazette.GazetteUnavailable, httpx.HTTPError):
        return templates.TemplateResponse(request, "home.html", _ctx(
            request, distance=distance, unit=unit, place_value=place, since=since,
            error="The Gazette or the place lookup is not answering just now, so the search could not finish. Please try again in a minute."),
            status_code=503)
    finally:
        progress.clear(place)
    if not found:
        return templates.TemplateResponse(request, "home.html", _ctx(
            request, distance=distance, unit=unit, since=since, place_value=place, error="I could not find that place. Try a full postcode or a town name."))
    if found.pending:
        worker.enqueue(found.pending[:config.FIRST_SUMMARIES])    # the rest are asked for as they come into view (/status)
    results, where = found.results, found.where
    counts = {g: sum(1 for r in results if r["group"] == g) for g in groups.ORDER}
    grouped = [(g, [r for r in results if r["group"] == g]) for g in groups.ORDER if counts[g]]
    points = [{"id": r["n"]["id"], "lat": r["near"]["lat"], "lon": r["near"]["lon"], "group": r["group"],
               "title": (r["x"]["what"] if r["x"] and r["x"].get("what") else r["n"]["title"]),
               "published": nice_date(r["n"]["published"]), "url": r["n"]["url"], "dist": r["dist"],
               "postcode": r["near"].get("postcode"), "outside": r["outside"]}
              for r in results if r["near"]]
    back = f"{request.url.path}?{request.url.query}"
    card_query = {"back": back, "unit": unit, "lat": where.lat, "lon": where.lon, "view": view}
    return templates.TemplateResponse(request, "results.html", _ctx(
        request, place=where, distance=found.distance, unit=unit, distance_label=geo.fmt(found.asked_m, unit), asked_m=found.asked_m,
        results=results, grouped=grouped, counts=counts, pending_ids=found.pending, order=groups.ORDER, points=points,
        since=found.since_days, since_label=config.SINCE_CHOICES[found.since_days], first_summaries=config.FIRST_SUMMARIES,
        view=view if view in ("all", "grouped", "map") else "map", back=back, card_query=card_query,
        names={g: groups.group_name(g) for g in groups.ORDER}))


@app.get("/food")
def food_near(lat: float, lon: float, distance: float = 3, unit: str = "mi"):
    """Rated food businesses around the search point, for the map's optional layer (see food.py)."""
    if not (49.5 <= lat <= 61.0 and -8.7 <= lon <= 2.0):
        raise HTTPException(400, "outside the UK")
    miles = min(geo.to_miles(geo.choose_distance(distance, unit), unit), 15)
    try:
        items = food.near(lat, lon, miles)
    except (httpx.HTTPError, ValueError):
        return JSONResponse({"items": [], "error": "The Food Standards Agency is not answering just now."}, status_code=503)
    return {"items": items, "count": len(items)}


@app.get("/floods")
def floods_near(lat: float, lon: float, distance: float = 3, unit: str = "mi", country: str = ""):
    """Flood alerts and warnings in force around the search point, from the place's own nation's flood warning
    service (see floods.py), for the banner and the map's outlines. Asked by the page after it has loaded."""
    if not (49.5 <= lat <= 61.0 and -8.7 <= lon <= 2.0):
        raise HTTPException(400, "outside the UK")
    miles = min(geo.to_miles(geo.choose_distance(distance, unit), unit), 15)
    try:
        return floods.near(lat, lon, miles, country or None)
    except (httpx.HTTPError, ValueError, KeyError):
        return JSONResponse({"items": [], "count": 0, "error": "The flood warning service is not answering just now."}, status_code=503)


@app.get("/progress")
def search_progress(place: str = ""):
    """How far the search for this place has got, polled by the page while /search is still working."""
    return progress.get(progress.key(place)) or {"stage": None}


@app.get("/status")
def status(ids: str = "", want: str = ""):
    """Which of these notices now have a summary. Polled by the results page instead of reloading it. `want` names
    notices now on the reader's screen (or whose pin was opened): they are written next, ahead of everything else."""
    asked_now = [i for i in want.split(",") if _ID.match(i)][:12]
    if asked_now:
        worker.enqueue(asked_now, worker.NOW)
    wanted = [i for i in ids.split(",") if _ID.match(i)][:60]
    ready = []
    with store.db() as con:
        for nid in wanted:
            if store.get_extraction(con, nid, config.MODEL) is not None:
                ready.append(nid)
    return {"ready": ready, "pending": [i for i in wanted if i not in ready]}


@app.get("/card/{notice_id}", response_class=HTMLResponse)
def card(request: Request, notice_id: str, back: str = "/", unit: str = "mi", lat: float | None = None, lon: float | None = None,
         view: str = ""):
    """One notice's card, rendered by the same template as the results page, for the page to swap in."""
    if not _ID.match(notice_id):
        raise HTTPException(404)
    with store.db() as con:
        row = store.get_notice(con, notice_id)
        if not row:
            raise HTTPException(404)
        where = places.Place("", "", "", lat, lon) if lat is not None and lon is not None else None
        r = search.describe(con, row, where, geo.unit_key(unit), None)
    return templates.TemplateResponse(request, "card.html", _ctx(request, r=r, back=back if back.startswith("/") else "/",
                                                                 view=view if view in ("all", "grouped", "map") else ""))


@app.post("/feedback")
def feedback(notice_id: str = Form(...), vote: str = Form(...), back: str = Form("/")):
    with store.db() as con:
        store.feedback(con, notice_id, vote == "up")
    return RedirectResponse(url=back if back.startswith("/") else "/", status_code=303)


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return templates.TemplateResponse(request, "privacy.html", _ctx(request))


@app.get("/about", response_class=HTMLResponse)
def about(request: Request):
    with store.db() as con:
        s = store.stats(con)
        k = kinds.status(con)
    return templates.TemplateResponse(request, "about.html", _ctx(request, stats=s, model=config.MODEL, kinds=k))


@app.get("/health")
def health():
    return {"ok": True}
