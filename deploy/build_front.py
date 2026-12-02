"""Build the always-on copy of the front pages (02/12/2026).

The app sleeps when nobody uses it, and waking it takes Azure about half a minute, during which the server cannot show a
page at all. The landing page and the Privacy page are the same for everyone, so they are also published as plain pages on
a host that never sleeps (GitHub Pages at nearbynotices.co.uk). They appear at once; opening one nudges the app awake, so it
wakes while the visitor types a postcode, and the search bar covers whatever is left. Searches, results and About (which
shows live figures) stay on the app at app.nearbynotices.co.uk.

The pages are rendered by the app's own templates, so they always match it; then:
  - the search box and the About link point at the app;
  - window.NN_APP tells static/progress.js where to ask how a search is going;
  - 404.html sends any other address (an old shared results link, for one) on to the app.

Usage: python deploy/build_front.py OUTPUT_DIR   (NN_APP_URL overrides the app address)
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = os.environ.get("NN_APP_URL", "https://app.nearbynotices.co.uk").rstrip("/")
SITE = "https://nearbynotices.co.uk"
DOMAIN = "nearbynotices.co.uk"
PAGES = {"/": "index.html", "/privacy": "privacy.html"}


def rewrite(html: str) -> str:
    """Point a rendered front page at the app for everything that needs the app."""
    html = html.replace('action="/search"', f'action="{APP}/search"')
    html = html.replace('href="/about"', f'href="{APP}/about"')
    html = html.replace("http://testserver", SITE)
    tag = '<script src="/static/progress.js'
    if tag not in html:
        raise SystemExit("the page no longer loads progress.js; the always-on copy cannot nudge the app awake")
    return html.replace(tag, f'<script>window.NN_APP = "{APP}";</script>\n{tag}', 1)


def not_found() -> str:
    return f"""<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Nearby Notices</title>
<script>
  // Searches, results and About live on the app: send any other address there, keeping what came after the name.
  (function () {{
    var p = location.pathname;
    if (p !== '/' && p !== '/privacy' && p.indexOf('/static/') !== 0) {{ location.replace('{APP}' + p + location.search + location.hash); }}
  }})();
</script>
<style>body{{font-family:system-ui,sans-serif;background:#122528;color:#fff;margin:0;padding:3rem 1.5rem}}a{{color:#9fd9d4}}</style>
</head><body><p>Taking you to Nearby Notices. If nothing happens, <a href="/">open the home page</a>.</p></body></html>
"""


def build(out: Path) -> list:
    tmp = tempfile.mkdtemp()
    os.environ.setdefault("NN_DB_PATH", os.path.join(tmp, "front.sqlite"))
    sys.path.insert(0, str(ROOT))
    from fastapi.testclient import TestClient

    from nearby_notices import app as webapp

    client = TestClient(webapp.app)           # no start-up events: nothing is fetched or warmed while building
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for path, name in PAGES.items():
        page = client.get(path)
        if page.status_code != 200:
            raise SystemExit(f"{path} answered {page.status_code}")
        (out / name).write_text(rewrite(page.text), encoding="utf-8")
        written.append(name)
    (out / "404.html").write_text(not_found(), encoding="utf-8")
    if (out / "static").exists():
        shutil.rmtree(out / "static")
    shutil.copytree(ROOT / "static", out / "static", ignore=shutil.ignore_patterns("dev"))
    (out / "CNAME").write_text(DOMAIN + "\n", encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    return written + ["404.html", "static/", "CNAME", ".nojekyll"]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print("built", ", ".join(build(Path(sys.argv[1]))), "for", APP)
