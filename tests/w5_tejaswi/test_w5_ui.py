import os
import tempfile
import time
from pathlib import Path

import pytest

os.environ["FAKE_MODE"] = "1"
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "w5ui.db"))

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "app" / "ui"


@pytest.fixture()
def jinja():
    from jinja2 import Environment, FileSystemLoader

    return Environment(loader=FileSystemLoader(str(UI / "templates")))


def test_templates_render_with_hooks(jinja):
    for name in ("index.html", "session.html", "report.html"):
        html = jinja.get_template(name).render(session_id="s-test123")
        assert "<html" in html and "/static/style.css" in html


def test_session_template_ids_match_js(jinja):
    html = jinja.get_template("session.html").render(session_id="s-x")
    js = (UI / "static" / "live.js").read_text(encoding="utf-8")
    for el in (
        "feed",
        "sources",
        "btn-pause",
        "btn-resume",
        "btn-stop",
        "instr-form",
        "report-body",
        "pdf-link",
        "questions",
        "status",
    ):
        assert f'id="{el}"' in html and f"#{el}" in js, el
    assert 'data-session="s-x"' in html


def test_templates_work_without_session_id(jinja):
    assert 'data-session=""' in jinja.get_template("session.html").render()


def test_static_files_exist():
    for name in ("style.css", "live.js", "md.js"):
        assert (UI / "static" / name).stat().st_size > 500, name


def test_harness_end_to_end_fake_mode():
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        assert c.get("/").status_code == 200
        sid = c.post(
            "/api/sessions",
            json={
                "topic": "What licence do I need to sell online as a freelancer in Dubai",
                "constraints": [],
            },
        ).json()["session_id"]
        assert c.get(f"/sessions/{sid}").status_code == 200
        assert c.post(f"/api/sessions/{sid}/start").status_code == 202
        status = ""
        for _ in range(90):
            status = c.get(f"/api/sessions/{sid}").json()["session"]["status"]
            if status in ("completed", "failed"):
                break
            time.sleep(1)
        assert status == "completed"
        assert c.get(f"/api/sessions/{sid}/report").status_code == 200
        assert c.get(f"/api/sessions/{sid}").json()["sources"]
