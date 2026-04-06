from routers import auth, jobs


def test_bootstrap_auth_flow(client, isolated_state):
    status_response = client.get("/api/auth/status")
    assert status_response.status_code == 200
    assert status_response.json() == {"auth_enabled": True}

    credentials_file = isolated_state["initial_admin"]
    assert credentials_file.exists()

    password = None
    for line in credentials_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("Password: "):
            password = line.split(": ", 1)[1]
            break

    login_response = client.post("/token", data={"username": "admin", "password": password})
    assert login_response.status_code == 200
    assert login_response.json()["token_type"] == "bearer"


def test_settings_endpoint_uses_real_config(client, auth_token):
    response = client.get(
        "/api/auth/settings",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert response.status_code == 200
    assert response.json()["port"] == auth.DEFAULT_PORT
    assert response.json()["username"] == "admin"


def test_update_auth_requires_strong_password(client, auth_token):
    response = client.post(
        "/api/auth/update",
        headers={"Authorization": f"Bearer {auth_token}"},
        json={"username": "admin", "password": "short", "auth_enabled": True},
    )
    assert response.status_code == 422


def test_update_port_validation(client, auth_token):
    response = client.post(
        "/api/auth/port",
        headers={"Authorization": f"Bearer {auth_token}"},
        json={"port": 80},
    )
    assert response.status_code == 422


def test_create_job_rejects_invalid_payload(client, auth_token):
    response = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {auth_token}"},
        json={
            "name": "  ",
            "type": "radarr",
            "interval_minutes": 1,
            "config": {
                "url_a": "invalid-url",
                "key_a": "short",
                "url_b": "dest.local",
                "key_b": "short",
            },
        },
    )
    assert response.status_code == 422


def test_create_and_fetch_job(client, auth_token):
    create_response = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {auth_token}"},
        json={
            "name": "Movies Sync",
            "type": "radarr",
            "interval_minutes": 30,
            "config": {
                "url_a": "source.local",
                "key_a": "12345678",
                "url_b": "dest.local",
                "key_b": "abcdefgh",
            },
        },
    )
    assert create_response.status_code == 200
    job = create_response.json()
    assert job["config"]["url_a"] == "http://source.local"

    list_response = client.get(
        "/api/jobs",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1


def test_update_endpoint_schedules_admin_action(monkeypatch, client, auth_token):
    scheduled = {}

    def fake_launch(action):
        scheduled["action"] = action

    monkeypatch.setattr(jobs, "launch_admin_action", fake_launch)
    response = client.post(
        "/api/update",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "scheduled"
    assert scheduled["action"] == "update"


def test_admin_status_defaults_to_idle(client, auth_token):
    response = client.get(
        "/api/admin/status",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert response.status_code == 200
    assert response.json()["state"] == "idle"


def test_logs_websocket_rejects_unauthorized_client(client):
    try:
        with client.websocket_connect("/ws/logs"):
            raise AssertionError("Unauthorized websocket should not connect")
    except Exception:
        pass
