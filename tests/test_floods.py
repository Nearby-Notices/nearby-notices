"""Flood alerts and warnings: the outline simplifier, England and Scotland answers read correctly, Wales and Northern
Ireland say plainly what they lack, and the page's endpoint keeps to the UK."""
import httpx
from fastapi.testclient import TestClient

from nearby_notices import floods


def ring(n=400):
    import math
    return [[-2 + 0.01 * math.cos(2 * math.pi * i / n), 51 + 0.01 * math.sin(2 * math.pi * i / n)] for i in range(n)] + [[-1.99, 51.0]]


def test_simplify_keeps_a_closed_ring_and_cuts_it_down():
    shape = floods.simplify({"type": "Polygon", "coordinates": [ring(2000)]}, max_points=120)
    pts = sum(len(r) for p in shape["coordinates"] for r in p)
    assert shape["type"] == "MultiPolygon" and 4 <= pts <= 120


def test_simplify_refuses_what_is_not_an_area():
    assert floods.simplify({"type": "Point", "coordinates": [0, 0]}) is None
    assert floods.simplify(None) is None


EA_ANSWER = {"items": [
    {"description": "Upper Bristol Avon area", "severity": "Flood alert", "severityLevel": 3, "message": "River levels are rising.",
     "timeRaised": "2026-12-01T08:47:54", "floodAreaID": "112WAFTUBA",
     "floodArea": {"riverOrSea": "Bristol River Avon", "polygon": "http://example.invalid/polygon"}},
    {"description": "Old warning", "severityLevel": 4, "floodAreaID": "X", "floodArea": {}},
]}
SEPA_FEED = b"""<?xml version="1.0"?><rss><channel>
<item><title>A FLOOD ALERT has been issued for Tayside</title><link>https://floodline.sepa.org.uk/x/1/</link><description>Alert text.</description></item>
<item><title>A FLOOD WARNING has been issued for Crieff to Innerpeffray</title><link>https://floodline.sepa.org.uk/x/2/</link><description>Warning text.</description></item>
</channel></rss>"""


def fake(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_england_reads_alerts_and_drops_those_no_longer_in_force():
    floods._cache.clear(); floods._outlines.clear()

    def handler(request):
        if "polygon" in str(request.url):
            return httpx.Response(200, json={"features": [{"geometry": {"type": "Polygon", "coordinates": [ring()]}}]})
        return httpx.Response(200, json=EA_ANSWER)
    r = floods.near(51.46, -2.12, 3, "England", client=fake(handler))
    assert r["count"] == 1 and r["source"] == "Environment Agency"
    item = r["items"][0]
    assert item["label"] == "Flood alert" and item["area"] == "Upper Bristol Avon area"
    assert item["url"].endswith("/target-area/112WAFTUBA") and item["outline"]["type"] == "MultiPolygon"


def test_scotland_matches_local_warnings_and_the_regional_alert():
    floods._cache.clear(); floods._feed[:] = [0.0, []]

    def handler(request):
        url = str(request.url)
        if url.startswith(floods.SEPA_FEED):
            return httpx.Response(200, content=SEPA_FEED)
        if "Flood_Warning_Areas" in url:
            return httpx.Response(200, json={"features": [{"properties": {"fwa_name": "Crieff to Innerpeffray", "severity": "Warning",
                                                                          "message": "Warning text.", "startTime": "2026-12-01T15:00"},
                                                           "geometry": {"type": "Polygon", "coordinates": [ring()]}}]})
        if "Floodline" in url:
            return httpx.Response(200, json={"features": [{"properties": {"NAME": "Tayside"}}]})
        return httpx.Response(404)
    r = floods.near(56.37, -3.84, 3, "Scotland", client=fake(handler))
    labels = [(i["label"], i["area"]) for i in r["items"]]
    assert labels == [("Flood warning", "Crieff to Innerpeffray"), ("Flood alert", "Tayside")]
    assert r["items"][0]["url"] == "https://floodline.sepa.org.uk/x/2/"


def test_wales_reads_warnings_near_the_place_with_a_key(monkeypatch):
    floods._cache.clear(); floods._wales[:] = [0.0, []]; floods._outlines.clear()
    monkeypatch.setattr(floods, "NRW_KEY", "k")

    def handler(request):
        if str(request.url).startswith(floods.NRW_ALL):
            assert request.headers["Ocp-Apim-Subscription-Key"] == "k"
            return httpx.Response(200, json={"features": [
                {"geometry": {"type": "Point", "coordinates": [-3.2313, 51.4840]},
                 "properties": {"FWACODE": "103FWF074", "DESCRIPTION": "River Ely at Ely Bridge", "SEVERITYVALUE": "2",
                                "TIMERAISED": "1796141463310", "RIM_ENGLISH": "Flooding to property is expected."}},
                {"geometry": {"type": "Point", "coordinates": [-4.0, 53.2]},
                 "properties": {"FWACODE": "101FWF001", "DESCRIPTION": "Far away", "SEVERITYVALUE": "2"}}]})
        return httpx.Response(200, json={"features": [{"geometry": {"type": "Polygon", "coordinates": [ring()]}}]})
    r = floods.near(51.4816, -3.1791, 3, "Wales", client=fake(handler))
    assert [i["area"] for i in r["items"]] == ["River Ely at Ely Bridge"]
    assert r["items"][0]["label"] == "Flood warning" and r["items"][0]["outline"] and r["items"][0]["raised"].startswith("2026")


def test_wales_and_northern_ireland_say_what_they_lack(monkeypatch):
    floods._cache.clear()
    monkeypatch.setattr(floods, "NRW_KEY", "")
    assert floods.near(51.48, -3.18, 3, "Wales")["note"].startswith("Live flood warnings for Wales")
    assert "no public flood warning" in floods.near(54.6, -5.93, 3, "Northern Ireland")["note"]


def test_endpoint_keeps_to_the_uk(monkeypatch):
    from nearby_notices import app as webapp
    c = TestClient(webapp.app)
    assert c.get("/floods?lat=40.7&lon=-74.0").status_code == 400
    monkeypatch.setattr(floods, "near", lambda *a, **k: {"items": [], "count": 0, "source": "Environment Agency", "note": ""})
    assert c.get("/floods?lat=51.46&lon=-2.12&distance=3&unit=mi&country=England").json()["count"] == 0
