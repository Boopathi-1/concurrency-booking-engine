import pytest


@pytest.mark.asyncio
async def test_user_registration_and_login(client):
    # Register
    reg_payload = {
        "email": "newuser@example.com",
        "password": "SecurePassword123!",
        "full_name": "Test User",
        "role": "user",
    }
    reg_resp = await client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_resp.status_code == 201
    assert reg_resp.json()["email"] == "newuser@example.com"

    # Login
    login_data = {
        "username": "newuser@example.com",
        "password": "SecurePassword123!",
    }
    login_resp = await client.post("/api/v1/auth/login", data=login_data)
    assert login_resp.status_code == 200
    token_json = login_resp.json()
    assert "access_token" in token_json

    # Profile
    auth_headers = {"Authorization": f"Bearer {token_json['access_token']}"}
    me_resp = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "newuser@example.com"


@pytest.mark.asyncio
async def test_rbac_admin_only_endpoints(client, user_token, admin_token):
    event_payload = {
        "title": "Restricted Conference",
        "category": "event",
        "location": "Hall A",
    }

    # Regular user attempting admin action -> 403 Forbidden
    user_headers = {"Authorization": f"Bearer {user_token}"}
    resp_user = await client.post("/api/v1/admin/events", json=event_payload, headers=user_headers)
    assert resp_user.status_code == 403

    # Admin user attempting admin action -> 201 Created
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    resp_admin = await client.post("/api/v1/admin/events", json=event_payload, headers=admin_headers)
    assert resp_admin.status_code == 201
    assert resp_admin.json()["title"] == "Restricted Conference"
