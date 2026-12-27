"""Cover the metadata, health, UI, auth and request-guard paths."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.api.convert as convert_mod
import app.main as main_mod
from app.config import Settings
from app.middleware.auth import AuthMiddleware

# --- health ----------------------------------------------------------------


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "calibre_version" in body
    assert "max_concurrent_jobs" in body


def test_ready(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


# --- formats ---------------------------------------------------------------


def test_list_formats(client):
    r = client.get("/formats")
    assert r.status_code == 200
    body = r.json()
    assert body["input_formats"] and body["output_formats"]


def test_format_options_success(client):
    r = client.get("/formats/epub/pdf/options")
    assert r.status_code == 200
    groups = r.json()
    assert isinstance(groups, list) and groups


def test_format_options_unknown_input(client):
    r = client.get("/formats/nope/pdf/options")
    assert r.status_code == 404
    assert "input format" in r.json()["detail"]


def test_format_options_unknown_output(client):
    r = client.get("/formats/epub/nope/options")
    assert r.status_code == 404
    assert "output format" in r.json()["detail"]


# --- UI --------------------------------------------------------------------


def test_index_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "ebook-convert" in r.text
    # HTML entry point is never cached so a redeploy is always visible.
    assert r.headers["cache-control"].startswith("no-store")


def test_index_page_does_not_ask_for_a_token_by_default(client):
    assert '"auth_required": false' in client.get("/").text


# --- token auth ------------------------------------------------------------

_TOKEN = "correct-horse-battery-staple"
_UPLOAD = {"file": ("book.txt", b"hello", "text/plain")}


@pytest.fixture
def authed(monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setattr(main_mod.settings, "api_token", _TOKEN)
    monkeypatch.setattr(
        convert_mod, "convert", lambda inp, outp, args, *_: Path(outp).write_bytes(b"x")
    )
    with TestClient(main_mod.create_app()) as c:
        yield c


def test_no_token_configured_means_open(client):
    assert client.get("/formats").status_code == 200


def test_token_required_on_the_api(authed):
    for method, path in (("GET", "/formats"), ("GET", "/formats/epub/pdf/options")):
        r = authed.request(method, path)
        assert r.status_code == 401, path
        assert r.headers["www-authenticate"] == "Bearer"
    r = authed.post("/convert", files=_UPLOAD, data={"output_format": "epub"})
    assert r.status_code == 401


@pytest.mark.parametrize(
    "header",
    [
        "Bearer wrong-token",
        "Bearer ",
        f"Basic {_TOKEN}",
        _TOKEN,
        f"Bearer {_TOKEN}x",
    ],
)
def test_wrong_credentials_are_refused(authed, header):
    r = authed.get("/formats", headers={"Authorization": header})
    assert r.status_code == 401


def test_right_token_is_accepted(authed):
    headers = {"Authorization": f"Bearer {_TOKEN}"}
    assert authed.get("/formats", headers=headers).status_code == 200
    r = authed.post("/convert", files=_UPLOAD, data={"output_format": "epub"}, headers=headers)
    assert r.status_code == 200, r.text


def test_probes_ui_and_docs_stay_open_with_a_token(authed):
    for path in ("/ready", "/health", "/", "/docs", "/openapi.json"):
        assert authed.get(path).status_code == 200, path
    # The page is told to ask for the token, but never given it.
    page = authed.get("/").text
    assert '"auth_required": true' in page
    assert _TOKEN not in page


def test_use_auth_without_a_token_refuses_to_start():
    with pytest.raises(ValueError, match="API_TOKEN"):
        Settings(use_auth=True, api_token="", _env_file=None)
    assert Settings(use_auth=True, api_token=" t ", _env_file=None).api_token == "t"


def test_auth_middleware_needs_a_token():
    with pytest.raises(ValueError):
        AuthMiddleware(lambda scope, receive, send: None, token="")  # type: ignore[arg-type]


# --- CORS and cross-site requests ------------------------------------------


def test_no_cors_headers_by_default(client):
    r = client.get("/formats", headers={"Origin": "https://elsewhere.example"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


def test_cors_only_for_configured_origins(monkeypatch):
    monkeypatch.setattr(main_mod.settings, "cors_origins", "https://app.example/, ")
    with TestClient(main_mod.create_app()) as c:
        ok = c.get("/formats", headers={"Origin": "https://app.example"})
        assert ok.headers["access-control-allow-origin"] == "https://app.example"
        other = c.get("/formats", headers={"Origin": "https://elsewhere.example"})
        assert "access-control-allow-origin" not in other.headers


def _cross_site_post(c: TestClient, origin: str):
    return c.post(
        "/convert",
        files=_UPLOAD,
        data={"output_format": "epub"},
        headers={"Sec-Fetch-Site": "cross-site", "Origin": origin},
    )


def test_cross_site_browser_post_is_refused(client, monkeypatch):
    monkeypatch.setattr(
        convert_mod, "convert", lambda inp, outp, args, *_: Path(outp).write_bytes(b"x")
    )
    assert _cross_site_post(client, "https://elsewhere.example").status_code == 403
    # The bundled UI (same-origin) and non-browser clients are unaffected.
    same = client.post(
        "/convert",
        files=_UPLOAD,
        data={"output_format": "epub"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert same.status_code == 200, same.text
    plain = client.post("/convert", files=_UPLOAD, data={"output_format": "epub"})
    assert plain.status_code == 200, plain.text


def test_cross_site_post_from_an_allowed_origin_passes(monkeypatch):
    monkeypatch.setattr(
        convert_mod, "convert", lambda inp, outp, args, *_: Path(outp).write_bytes(b"x")
    )
    monkeypatch.setattr(main_mod.settings, "cors_origins", "https://app.example")
    with TestClient(main_mod.create_app()) as c:
        assert _cross_site_post(c, "https://app.example").status_code == 200
        assert _cross_site_post(c, "https://elsewhere.example").status_code == 403


def test_wildcard_cors_allows_any_cross_site_post(monkeypatch):
    monkeypatch.setattr(
        convert_mod, "convert", lambda inp, outp, args, *_: Path(outp).write_bytes(b"x")
    )
    monkeypatch.setattr(main_mod.settings, "cors_origins", "*")
    with TestClient(main_mod.create_app()) as c:
        assert _cross_site_post(c, "https://elsewhere.example").status_code == 200


# --- request body limit ----------------------------------------------------


@pytest.fixture
def tiny_limit(monkeypatch) -> Iterator[TestClient]:
    # 1 MB upload limit: the whole request may be 1 MB plus the framing allowance.
    monkeypatch.setattr(main_mod.settings, "max_upload_mb", 1)
    monkeypatch.setattr(
        convert_mod, "convert", lambda inp, outp, args, *_: Path(outp).write_bytes(b"x")
    )
    with TestClient(main_mod.create_app()) as c:
        yield c


def test_request_over_the_body_limit_is_refused(tiny_limit):
    big = {"file": ("book.txt", b"x" * (3 * 1024 * 1024), "text/plain")}
    r = tiny_limit.post("/convert", files=big, data={"output_format": "epub"})
    assert r.status_code == 413
    assert "limit" in r.json()["detail"]


def test_body_limit_holds_without_a_content_length(tiny_limit):
    boundary = "xBOUNDARYx"
    head = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="output_format"\r\n\r\nepub\r\n'
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="book.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode()

    def chunks():
        yield head
        for _ in range(48):
            yield b"x" * (64 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    r = tiny_limit.post(
        "/convert",
        content=chunks(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert r.status_code == 413


def test_request_under_the_body_limit_passes(tiny_limit):
    r = tiny_limit.post("/convert", files=_UPLOAD, data={"output_format": "epub"})
    assert r.status_code == 200, r.text
