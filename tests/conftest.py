"""Shared test setup.

Every test gets its own brand-new temporary SQLite database, so tests never
affect each other or your real railconnect.db.
"""
import os

# Must be set BEFORE the app is imported (settings are read at import time).
os.environ["BCRYPT_ROUNDS"] = "4"  # fast hashing for tests only
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-not-used-anywhere-else-12345")

from datetime import date, timedelta  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine  # noqa: E402

from app.database import get_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402

ADMIN_EMAIL = "admin@railconnect.com"
ADMIN_PASSWORD = "AdminPass123"
JOURNEY_DATE = (date.today() + timedelta(days=10)).isoformat()


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def engine(tmp_path):
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    SQLModel.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture()
def client(engine):
    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    # An admin account for the tests that need one.
    with Session(engine) as session:
        session.add(
            User(
                email=ADMIN_EMAIL,
                full_name="Test Admin",
                hashed_password=hash_password(ADMIN_PASSWORD),
                is_admin=True,
            )
        )
        session.commit()

    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture()
def admin_headers(client):
    response = client.post("/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


@pytest.fixture()
def make_user(client):
    """Factory: registers a user, logs in, returns the auth headers."""

    def _make(email="alice@railconnect.com", name="Alice Sharma", password="Secret123"):
        response = client.post(
            "/auth/register", json={"email": email, "full_name": name, "password": password}
        )
        assert response.status_code == 201, response.text
        response = client.post("/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        return bearer(response.json()["access_token"])

    return _make


@pytest.fixture()
def user_headers(make_user):
    return make_user()


@pytest.fixture()
def train_factory(client, admin_headers):
    """Factory: creates 3 stations, one train (NDLS -> CNB -> PRYJ) and one schedule.

    Fares from origin:  NDLS 0,  CNB 450,  PRYJ 800
    So NDLS->CNB = 450, CNB->PRYJ = 350, NDLS->PRYJ = 800.
    """

    def _make(seats=10, journey_date=JOURNEY_DATE):
        stations = [
            ("NDLS", "New Delhi", "Delhi"),
            ("CNB", "Kanpur Central", "Kanpur"),
            ("PRYJ", "Prayagraj Junction", "Prayagraj"),
        ]
        for code, name, city in stations:
            response = client.post(
                "/admin/stations",
                json={"code": code, "name": name, "city": city},
                headers=admin_headers,
            )
            assert response.status_code in (201, 409), response.text

        response = client.post(
            "/admin/trains",
            json={
                "number": "90001",
                "name": "RailConnect Express",
                "stops": [
                    {"station_code": "NDLS", "departure_time": "06:00", "fare_from_origin": 0},
                    {
                        "station_code": "CNB",
                        "arrival_time": "10:30",
                        "departure_time": "10:35",
                        "fare_from_origin": 450,
                    },
                    {"station_code": "PRYJ", "arrival_time": "13:15", "fare_from_origin": 800},
                ],
            },
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text
        train = response.json()

        response = client.post(
            f"/admin/trains/{train['id']}/schedules",
            json={"journey_date": journey_date, "total_seats": seats},
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text
        schedule = response.json()
        return {"train": train, "schedule_id": schedule["id"], "date": journey_date}

    return _make


def search(client, source="NDLS", destination="CNB", journey_date=JOURNEY_DATE):
    return client.get(
        "/trains/search",
        params={"source": source, "destination": destination, "date": journey_date},
    )


def booking_payload(schedule_id, source="NDLS", destination="CNB", seats=1, **extra):
    payload = {
        "schedule_id": schedule_id,
        "source": source,
        "destination": destination,
        "passenger_name": "Alice Sharma",
        "seats": seats,
    }
    payload.update(extra)
    return payload
