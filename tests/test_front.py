"""The always-on copy of the front pages (deploy/build_front.py) points everything that needs the app at the app."""
import importlib.util
from pathlib import Path


def test_the_front_copy_sends_searches_and_about_to_the_app(tmp_path, monkeypatch):
    monkeypatch.setenv("NN_DB_PATH", str(tmp_path / "front.sqlite"))
    spec = importlib.util.spec_from_file_location("build_front", Path(__file__).resolve().parent.parent / "deploy" / "build_front.py")
    front = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(front)
    out = tmp_path / "site"
    front.build(out)
    home = (out / "index.html").read_text()
    assert f'action="{front.APP}/search"' in home and 'action="/search"' not in home
    assert f'href="{front.APP}/about"' in home and f'window.NN_APP = "{front.APP}"' in home
    assert "testserver" not in home and (out / "privacy.html").exists()
    assert (out / "CNAME").read_text().strip() == "nearbynotices.co.uk"
    assert (out / "static" / "style.css").exists() and not (out / "static" / "dev").exists()
    assert front.APP in (out / "404.html").read_text()
