from pathlib import Path
import sys
import threading

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import web_app
from routers import auth
from utils import config_manager


@pytest.fixture()
def isolated_state(tmp_path, monkeypatch):
    gui_config = tmp_path / "gui_config.json"
    initial_admin = tmp_path / "initial_admin_credentials.txt"
    jobs_file = tmp_path / "jobs.json"
    backup_file = tmp_path / "jobs.json.bak"

    monkeypatch.setattr(auth, "GUI_CONFIG_FILE", str(gui_config))
    monkeypatch.setattr(auth, "INITIAL_ADMIN_FILE", str(initial_admin))
    monkeypatch.setattr(auth, "_config_lock", threading.Lock())

    monkeypatch.setattr(config_manager, "JOBS_FILE", str(jobs_file))
    monkeypatch.setattr(config_manager, "BACKUP_FILE", str(backup_file))

    return {
        "gui_config": gui_config,
        "initial_admin": initial_admin,
        "jobs_file": jobs_file,
        "backup_file": backup_file,
    }


@pytest.fixture()
def client(isolated_state):
    return TestClient(web_app.app)


def read_bootstrap_password(credentials_file: Path) -> str:
    for line in credentials_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("Password: "):
            return line.split(": ", 1)[1]
    raise AssertionError("Bootstrap password missing")


@pytest.fixture()
def auth_token(client, isolated_state):
    auth.load_gui_config()
    password = read_bootstrap_password(isolated_state["initial_admin"])
    response = client.post("/token", data={"username": "admin", "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]
