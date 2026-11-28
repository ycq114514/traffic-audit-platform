from conftest import audit_input, imported, record, run_all
from fastapi.testclient import TestClient


def test_unauthenticated_and_csrf_protected(env):
    client, _, site = env
    with TestClient(client.app) as other:
        assert other.get("/api/v1/sites").status_code == 401
    response = client.post(
        "/api/v1/sites", json={"name": "x", "domain": "x"}, headers={"X-CSRF-Token": "invalid"}
    )
    assert response.status_code == 403
    assert client.get(f"/api/v1/sites/{site}/logs").status_code == 200


def test_cross_site_resource_ids_do_not_grant_access(env):
    client, runtime, site = env
    imported(env, [record()])
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    run_all(runtime)
    evidence_id = client.get(f"/api/v1/audits/{audit['id']}").json()["report"]["findings"][0]["evidence_ids"][
        0
    ]
    log_id = client.get(f"/api/v1/sites/{site}/logs").json()["items"][0]["id"]
    user = client.post("/api/v1/users", json={"username": "other", "password": "other-user-password"})
    assert user.status_code == 201
    with TestClient(client.app) as other:
        login = other.post(
            "/api/v1/auth/login", json={"username": "other", "password": "other-user-password"}
        )
        other.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        assert other.get("/api/v1/sites").json()["items"] == []
        for url in [
            f"/api/v1/sites/{site}/logs",
            f"/api/v1/logs/{log_id}",
            f"/api/v1/audits/{audit['id']}",
            f"/api/v1/evidence/{evidence_id}",
        ]:
            assert other.get(url).status_code == 404
        assert other.post(f"/api/v1/audits/{audit['id']}/cancel").status_code == 404


def test_origin_check_and_logout(env):
    client, _, _ = env
    response = client.post(
        "/api/v1/sites", json={"name": "x", "domain": "x"}, headers={"Origin": "https://untrusted.example"}
    )
    assert response.status_code == 403
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_validation_errors_do_not_echo_password(env):
    client, _, _ = env
    response = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "SECRET", "extra": "PRIVATE"}
    )
    assert response.status_code == 422
    assert "SECRET" not in response.text and "PRIVATE" not in response.text
    assert response.json()["error"]["request_id"]


def test_csrf_header_is_exposed_in_openapi_for_frontend_and_swagger(env):
    client, _, _ = env
    parameters = client.app.openapi()["paths"]["/api/v1/audits"]["post"]["parameters"]
    assert any(item["in"] == "header" and item["name"] == "X-CSRF-Token" for item in parameters)
