"""rescore_all's per-row cache (2026-12-17): a row whose inputs and scoring
code are unchanged reuses the previous pass's results. The cache must never
change a result, only skip recomputing it."""

import json

import db
import scoring
from scoring import rescore_all

COLS = (
    "uuid, description, description_borrowed_from, language, extent_percent, salary_text, salary_min, "
    "excluded, exclusion_reason, score, score_breakdown, score_it, score_it_breakdown, user_status"
)
LONG = (
    "<p>Vi søker en lagermedarbeider til vårt lager i Bergen. Du vil jobbe med plukk, pakking og "
    "varemottak. Lønn: 200 000 - 250 000 kr. Krav: truckførerbevis T4 er en fordel.</p>"
)


def _insert(conn, uuid, source, title, business_name="Lager AS", municipal="Bergen", description=LONG):
    db.upsert_vacancy_row(
        conn,
        {"uuid": uuid, "status": "ACTIVE", "title": title, "business_name": business_name,
         "municipal": municipal, "county": "VESTLAND", "description": description, "extent": "100%"},
        source=source,
    )


def _snapshot(conn):
    return [tuple(r) for r in conn.execute(f"SELECT {COLS} FROM vacancies ORDER BY uuid")]


def _corpus(conn):
    _insert(conn, "nav-1", "nav", "Lagermedarbeider")
    _insert(conn, "jobbnorge-1", "jobbnorge", "Lagermedarbeider")  # cross-source twin of nav-1
    _insert(conn, "nav-2", "nav", "Sykepleier", description="<p>Du må ha norsk autorisasjon som sykepleier.</p>")
    _insert(conn, "nav-3", "nav", "IT-support / brukerstøtte", "Firma AS", "Oslo",
            "<p>Brukerstøtte, feilsøking, Microsoft 365 og Windows. Du har fagbrev i IKT.</p>")
    _insert(conn, "finn-1", "finn", "Lagermedarbeider", description=None)  # borrows nav-1's text


def test_warm_pass_recomputes_nothing_and_matches_a_full_pass(tmp_path):
    cached = db.connect(tmp_path / "cached.db")
    full = db.connect(tmp_path / "full.db")
    for conn in (cached, full):
        _corpus(conn)

    first = rescore_all(cached)
    assert first["recomputed"] == first["scored"] == 5
    second = rescore_all(cached)
    assert second["recomputed"] == 0
    assert second["excluded"] == first["excluded"]

    rescore_all(full, use_cache=False)
    rescore_all(full, use_cache=False)
    assert _snapshot(cached) == _snapshot(full)


def test_changed_input_is_recomputed(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    _corpus(conn)
    rescore_all(conn)
    assert db.get_vacancy(conn, "nav-3")["excluded"] == 0

    conn.execute("UPDATE vacancies SET title = 'Sykepleier', description = ? WHERE uuid = 'nav-3'",
                 ("<p>Du må ha norsk autorisasjon som sykepleier.</p>",))
    conn.commit()
    result = rescore_all(conn)
    assert result["recomputed"] == 1
    assert db.get_vacancy(conn, "nav-3")["excluded"] == 1


def test_cached_own_verdict_survives_duplicate_propagation(tmp_path):
    """vacancies.excluded is overwritten by the dedup pass; the cache keeps the
    row's own verdict, so the hidden twin stays hidden as a duplicate, and the
    keeper stays visible, on a warm pass too."""
    conn = db.connect(tmp_path / "t.db")
    _corpus(conn)
    rescore_all(conn)
    before = {u: (r["excluded"], r["exclusion_reason"]) for u, r in
              ((u, db.get_vacancy(conn, u)) for u in ("nav-1", "jobbnorge-1", "finn-1"))}
    assert sum(e for e, _ in before.values()) == 2  # one keeper, two duplicates
    rescore_all(conn)
    after = {u: (r["excluded"], r["exclusion_reason"]) for u, r in
             ((u, db.get_vacancy(conn, u)) for u in ("nav-1", "jobbnorge-1", "finn-1"))}
    assert after == before


def test_scores_written_elsewhere_are_not_trusted(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    _corpus(conn)
    rescore_all(conn)
    good = db.get_vacancy(conn, "nav-2")["score"]
    db.set_score(conn, "nav-2", 99, {"bogus": {"points": 99, "matched": []}})
    result = rescore_all(conn)
    assert result["recomputed"] == 1
    assert db.get_vacancy(conn, "nav-2")["score"] == good


def test_code_change_invalidates_every_row(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    _corpus(conn)
    rescore_all(conn)
    monkeypatch.setattr(scoring, "_rescore_code_fingerprint", lambda: "some other code")
    assert rescore_all(conn)["recomputed"] == 5


def test_cache_drops_rows_that_are_no_longer_active(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    _corpus(conn)
    rescore_all(conn)
    conn.execute("UPDATE vacancies SET status = 'INACTIVE' WHERE uuid = 'nav-2'")
    conn.commit()
    rescore_all(conn)
    assert "nav-2" not in db.load_rescore_cache(conn)
    assert len(db.load_rescore_cache(conn)) == 4


def test_rescore_one_forgets_the_cached_verdict(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    _corpus(conn)
    rescore_all(conn)
    assert "nav-2" in db.load_rescore_cache(conn)
    scoring.rescore_one(conn, "nav-2")
    assert "nav-2" not in db.load_rescore_cache(conn)


def test_nav_upsert_reuses_language_of_unchanged_description(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    ad = {"title": "Lagermedarbeider", "description": LONG, "employer": {"name": "Lager AS"}}
    db.upsert_active_vacancy(conn, "nav-9", "ACTIVE", ad)
    language = db.get_vacancy(conn, "nav-9")["language"]
    assert language == "no"

    calls = []
    real = db.detect_language
    monkeypatch.setattr(db, "detect_language", lambda text: calls.append(text) or real(text))
    db.upsert_active_vacancy(conn, "nav-9", "ACTIVE", json.loads(json.dumps(ad)))
    assert calls == []
    assert db.get_vacancy(conn, "nav-9")["language"] == language

    english = "<p>We are looking for a warehouse worker for picking, packing and receiving goods.</p>"
    db.upsert_active_vacancy(conn, "nav-9", "ACTIVE", {**ad, "description": english})
    assert calls == [english]
    assert db.get_vacancy(conn, "nav-9")["language"] == "en"
