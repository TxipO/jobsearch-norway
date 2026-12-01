"""POST /vacancy/{uuid}/notes and /vacancy/{uuid}/flag — direct route calls
(same pattern as test_web_index_filters.py, no TestClient)."""

import db
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from tests.test_web_index_filters import _insert, _setup
from web import app as web_app


def _request(path):
    return Request({"type": "http", "method": "POST", "path": path, "headers": [], "query_string": b""})


def test_notes_are_saved_trimmed_and_rendered(tmp_path, monkeypatch):
    conn = _setup(tmp_path, monkeypatch)
    _insert(conn, "job-1")

    resp = web_app.update_notes(_request("/vacancy/job-1/notes"), "job-1", notes="  sendt via referral  ")

    assert db.get_vacancy(conn, "job-1")["notes"] == "sendt via referral"
    assert "sendt via referral" in resp.body.decode()


def test_blank_notes_clear_the_field_to_null(tmp_path, monkeypatch):
    conn = _setup(tmp_path, monkeypatch)
    _insert(conn, "job-1")
    db.set_notes(conn, "job-1", "old")

    web_app.update_notes(_request("/vacancy/job-1/notes"), "job-1", notes="   ")

    assert db.get_vacancy(conn, "job-1")["notes"] is None


def test_notes_on_unknown_vacancy_is_404(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as e:
        web_app.update_notes(_request("/vacancy/nope/notes"), "nope", notes="x")
    assert e.value.status_code == 404


def test_flag_route_toggles_on_and_off(tmp_path, monkeypatch):
    conn = _setup(tmp_path, monkeypatch)
    _insert(conn, "job-1")

    web_app.toggle_flag(_request("/vacancy/job-1/flag"), "job-1")
    assert db.get_vacancy(conn, "job-1")["flagged_at"] is not None

    web_app.toggle_flag(_request("/vacancy/job-1/flag"), "job-1")
    assert db.get_vacancy(conn, "job-1")["flagged_at"] is None


def test_flag_on_unknown_vacancy_is_404(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as e:
        web_app.toggle_flag(_request("/vacancy/nope/flag"), "nope")
    assert e.value.status_code == 404
