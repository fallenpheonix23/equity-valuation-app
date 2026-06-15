"""The local dashboard is served at / as HTML."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_serves_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert "<title>Equity Valuation</title>" in body
    assert 'id="ticker"' in body          # the input box
    assert "/valuation/" in body          # JS calls the valuation endpoint
