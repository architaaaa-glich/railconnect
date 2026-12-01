"""Accounts: register, login, protected APIs, logout, forgot/reset password."""
from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.models import PasswordResetToken, User, utcnow
from tests.conftest import bearer


# ------------------------------------------------------------ register / login
def test_register_and_login_success(client):
    response = client.post(
        "/auth/register",
        json={"email": "Bob@RailConnect.com", "full_name": "Bob Verma", "password": "Secret123"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "bob@railconnect.com"  # stored in lowercase
    assert body["is_admin"] is False
    assert "password" not in body and "hashed_password" not in body

    response = client.post(
        "/auth/login", json={"email": "bob@railconnect.com", "password": "Secret123"}
    )
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert response.json()["access_token"]


def test_register_duplicate_email_is_rejected(client, make_user):
    make_user(email="alice@railconnect.com")
    response = client.post(
        "/auth/register",
        json={"email": "alice@railconnect.com", "full_name": "Alice Two", "password": "Secret123"},
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


@pytest.mark.parametrize(
    "password", ["short1", "onlyletters", "12345678", "x" * 80 + "1"]
)
def test_register_rejects_weak_or_invalid_password(client, password):
    response = client.post(
        "/auth/register",
        json={"email": "weak@railconnect.com", "full_name": "Weak Pass", "password": password},
    )
    assert response.status_code == 422


def test_register_rejects_invalid_email(client):
    response = client.post(
        "/auth/register",
        json={"email": "not-an-email", "full_name": "No Email", "password": "Secret123"},
    )
    assert response.status_code == 422


def test_password_is_stored_hashed_with_bcrypt(client, engine, make_user):
    make_user(email="alice@railconnect.com", password="Secret123")
    with Session(engine) as session:
        user = session.exec(select(User).where(User.email == "alice@railconnect.com")).first()
    assert user.hashed_password != "Secret123"
    assert user.hashed_password.startswith("$2")  # bcrypt hashes start with $2


def test_login_wrong_password_fails(client, make_user):
    make_user(email="alice@railconnect.com", password="Secret123")
    response = client.post(
        "/auth/login", json={"email": "alice@railconnect.com", "password": "WrongPass999"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


def test_login_unknown_email_fails_with_same_message(client):
    response = client.post(
        "/auth/login", json={"email": "ghost@railconnect.com", "password": "Secret123"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


# ------------------------------------------------------------ protected APIs
def test_profile_requires_token(client):
    response = client.get("/users/me")
    assert response.status_code == 401


def test_profile_rejects_garbage_token(client):
    response = client.get("/users/me", headers=bearer("this.is.not-a-real-token"))
    assert response.status_code == 401


def test_profile_returns_only_own_data(client, make_user):
    alice = make_user(email="alice@railconnect.com", name="Alice Sharma")
    bob = make_user(email="bob@railconnect.com", name="Bob Verma")
    assert client.get("/users/me", headers=alice).json()["email"] == "alice@railconnect.com"
    assert client.get("/users/me", headers=bob).json()["email"] == "bob@railconnect.com"


# ------------------------------------------------------------ logout
def test_logout_revokes_the_token(client, user_headers):
    assert client.get("/users/me", headers=user_headers).status_code == 200

    response = client.post("/auth/logout", headers=user_headers)
    assert response.status_code == 200

    # The same token must not work any more.
    response = client.get("/users/me", headers=user_headers)
    assert response.status_code == 401
    assert "logged out" in response.json()["detail"]


def test_logout_requires_token(client):
    assert client.post("/auth/logout").status_code == 401


def test_logout_only_revokes_that_token(client, make_user):
    make_user(email="alice@railconnect.com", password="Secret123")
    second_login = client.post(
        "/auth/login", json={"email": "alice@railconnect.com", "password": "Secret123"}
    )
    other_headers = bearer(second_login.json()["access_token"])
    first_headers = bearer(
        client.post(
            "/auth/login", json={"email": "alice@railconnect.com", "password": "Secret123"}
        ).json()["access_token"]
    )

    client.post("/auth/logout", headers=first_headers)
    assert client.get("/users/me", headers=first_headers).status_code == 401
    assert client.get("/users/me", headers=other_headers).status_code == 200


# ------------------------------------------------------------ forgot / reset
@pytest.fixture()
def sent_emails(monkeypatch):
    """Replaces the dev 'email' with a list, so tests can read the reset token."""
    sent = []
    monkeypatch.setattr(
        "app.routers.auth.send_reset_email", lambda to, token: sent.append((to, token))
    )
    return sent


def test_forgot_password_gives_same_answer_for_unknown_email(client, make_user, sent_emails):
    make_user(email="alice@railconnect.com")
    known = client.post("/auth/forgot-password", json={"email": "alice@railconnect.com"})
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@railconnect.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert len(sent_emails) == 1  # only the real account got an "email"


def test_reset_password_full_flow_and_token_works_once(client, make_user, sent_emails):
    old_headers = make_user(email="alice@railconnect.com", password="Secret123")
    client.post("/auth/forgot-password", json={"email": "alice@railconnect.com"})
    _, token = sent_emails[0]

    response = client.post(
        "/auth/reset-password", json={"token": token, "new_password": "BrandNew456"}
    )
    assert response.status_code == 200

    # New password works, old one does not.
    ok = client.post("/auth/login", json={"email": "alice@railconnect.com", "password": "BrandNew456"})
    assert ok.status_code == 200
    bad = client.post("/auth/login", json={"email": "alice@railconnect.com", "password": "Secret123"})
    assert bad.status_code == 401

    # Tokens issued before the reset are no longer valid.
    assert client.get("/users/me", headers=old_headers).status_code == 401

    # The reset token cannot be used a second time.
    again = client.post(
        "/auth/reset-password", json={"token": token, "new_password": "AnotherOne789"}
    )
    assert again.status_code == 400


def test_reset_password_with_unknown_token_fails(client):
    response = client.post(
        "/auth/reset-password",
        json={"token": "a-token-that-never-existed-1234567890", "new_password": "BrandNew456"},
    )
    assert response.status_code == 400


def test_reset_password_with_expired_token_fails(client, engine, make_user, sent_emails):
    make_user(email="alice@railconnect.com")
    client.post("/auth/forgot-password", json={"email": "alice@railconnect.com"})
    _, token = sent_emails[0]

    with Session(engine) as session:  # pretend 20 minutes passed
        row = session.exec(select(PasswordResetToken)).first()
        row.expires_at = utcnow() - timedelta(minutes=20)
        session.add(row)
        session.commit()

    response = client.post(
        "/auth/reset-password", json={"token": token, "new_password": "BrandNew456"}
    )
    assert response.status_code == 400


def test_new_reset_link_cancels_the_older_one(client, make_user, sent_emails):
    make_user(email="alice@railconnect.com")
    client.post("/auth/forgot-password", json={"email": "alice@railconnect.com"})
    client.post("/auth/forgot-password", json={"email": "alice@railconnect.com"})
    (_, first_token), (_, second_token) = sent_emails

    old = client.post("/auth/reset-password", json={"token": first_token, "new_password": "BrandNew456"})
    assert old.status_code == 400
    new = client.post("/auth/reset-password", json={"token": second_token, "new_password": "BrandNew456"})
    assert new.status_code == 200


def test_reset_password_rejects_weak_new_password(client, make_user, sent_emails):
    make_user(email="alice@railconnect.com")
    client.post("/auth/forgot-password", json={"email": "alice@railconnect.com"})
    _, token = sent_emails[0]
    response = client.post("/auth/reset-password", json={"token": token, "new_password": "weak"})
    assert response.status_code == 422
