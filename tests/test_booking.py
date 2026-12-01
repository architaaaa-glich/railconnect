"""Booking, cancellation, booking history, sold-out and concurrency."""
import re
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import booking_payload, search


def seats_left(client, source="NDLS", destination="CNB"):
    return search(client, source, destination).json()[0]["available_seats"]


# ------------------------------------------------------------------ booking
def test_booking_requires_login(client, train_factory):
    info = train_factory()
    response = client.post("/bookings", json=booking_payload(info["schedule_id"]))
    assert response.status_code == 401


def test_successful_booking_returns_pnr_and_reduces_seats(client, train_factory, user_headers):
    info = train_factory(seats=10)
    response = client.post(
        "/bookings", json=booking_payload(info["schedule_id"]), headers=user_headers
    )
    assert response.status_code == 201, response.text
    booking = response.json()
    assert re.fullmatch(r"\d{10}", booking["pnr"])
    assert booking["status"] == "CONFIRMED"
    assert booking["payment_status"] == "PAID"
    assert booking["train_number"] == "90001"
    assert booking["source_code"] == "NDLS" and booking["destination_code"] == "CNB"
    assert booking["fare_per_seat"] == 450
    assert booking["total_fare"] == 450
    assert seats_left(client) == 9


def test_booking_several_seats_calculates_total_fare(client, train_factory, user_headers):
    info = train_factory(seats=10)
    response = client.post(
        "/bookings", json=booking_payload(info["schedule_id"], seats=3), headers=user_headers
    )
    assert response.status_code == 201
    assert response.json()["total_fare"] == 1350
    assert seats_left(client) == 7


def test_booking_seat_limits_are_validated(client, train_factory, user_headers):
    info = train_factory()
    for seats in (0, 7):
        response = client.post(
            "/bookings", json=booking_payload(info["schedule_id"], seats=seats), headers=user_headers
        )
        assert response.status_code == 422


def test_pnrs_are_unique(client, train_factory, user_headers):
    info = train_factory(seats=20)
    pnrs = set()
    for _ in range(10):
        response = client.post(
            "/bookings", json=booking_payload(info["schedule_id"]), headers=user_headers
        )
        assert response.status_code == 201
        pnrs.add(response.json()["pnr"])
    assert len(pnrs) == 10


def test_booking_unknown_schedule(client, user_headers):
    response = client.post("/bookings", json=booking_payload(9999), headers=user_headers)
    assert response.status_code == 404


def test_booking_wrong_direction_or_unknown_station(client, train_factory, user_headers):
    info = train_factory()
    reverse = client.post(
        "/bookings",
        json=booking_payload(info["schedule_id"], source="CNB", destination="NDLS"),
        headers=user_headers,
    )
    assert reverse.status_code == 400
    unknown = client.post(
        "/bookings",
        json=booking_payload(info["schedule_id"], destination="ZZZZ"),
        headers=user_headers,
    )
    assert unknown.status_code == 404
    same = client.post(
        "/bookings",
        json=booking_payload(info["schedule_id"], source="CNB", destination="CNB"),
        headers=user_headers,
    )
    assert same.status_code == 400
    assert seats_left(client) == 10  # nothing was taken


def test_failed_payment_does_not_take_seats(client, train_factory, user_headers):
    info = train_factory(seats=10)
    response = client.post(
        "/bookings",
        json=booking_payload(info["schedule_id"], payment_success=False),
        headers=user_headers,
    )
    assert response.status_code == 402
    assert seats_left(client) == 10
    assert client.get("/bookings", headers=user_headers).json() == []


# ------------------------------------------------------------------ sold out
def test_sold_out_train_cannot_be_booked(client, train_factory, make_user):
    info = train_factory(seats=1)
    first = make_user(email="first@railconnect.com")
    second = make_user(email="second@railconnect.com")

    ok = client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=first)
    assert ok.status_code == 201
    assert seats_left(client) == 0

    sold_out = client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=second)
    assert sold_out.status_code == 409
    assert "Sold out" in sold_out.json()["detail"]
    assert client.get("/bookings", headers=second).json() == []


def test_cannot_book_more_seats_than_available(client, train_factory, user_headers):
    info = train_factory(seats=2)
    response = client.post(
        "/bookings", json=booking_payload(info["schedule_id"], seats=3), headers=user_headers
    )
    assert response.status_code == 409
    assert "Only 2 seat(s) left" in response.json()["detail"]
    assert seats_left(client) == 2


def test_two_people_racing_for_the_last_seat_only_one_wins(client, train_factory, make_user):
    """Many requests at the same moment for 3 seats: exactly 3 succeed, never more."""
    info = train_factory(seats=3)
    users = [make_user(email=f"user{i}@railconnect.com") for i in range(8)]

    def attempt(headers):
        return client.post(
            "/bookings", json=booking_payload(info["schedule_id"]), headers=headers
        ).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(attempt, users))

    assert codes.count(201) == 3, codes
    assert codes.count(409) == 5, codes
    assert seats_left(client) == 0


# ------------------------------------------------------------------ cancellation
def test_cancel_restores_seats_and_marks_refund(client, train_factory, user_headers):
    info = train_factory(seats=10)
    pnr = client.post(
        "/bookings", json=booking_payload(info["schedule_id"], seats=2), headers=user_headers
    ).json()["pnr"]
    assert seats_left(client) == 8

    response = client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "CANCELLED"
    assert body["payment_status"] == "REFUNDED"
    assert body["cancelled_at"] is not None
    assert seats_left(client) == 10


def test_cancelling_twice_does_not_release_seats_twice(client, train_factory, user_headers):
    info = train_factory(seats=10)
    pnr = client.post(
        "/bookings", json=booking_payload(info["schedule_id"], seats=2), headers=user_headers
    ).json()["pnr"]

    first = client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    second = client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    assert first.status_code == 200
    assert second.status_code == 409
    assert "already cancelled" in second.json()["detail"]
    assert seats_left(client) == 10  # not 12


def test_cancelled_seat_can_be_booked_by_someone_else(client, train_factory, make_user):
    info = train_factory(seats=1)
    first = make_user(email="first@railconnect.com")
    second = make_user(email="second@railconnect.com")

    pnr = client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=first).json()["pnr"]
    assert client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=second).status_code == 409

    client.post(f"/bookings/{pnr}/cancel", headers=first)
    assert client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=second).status_code == 201


def test_cancel_unknown_pnr(client, user_headers):
    assert client.post("/bookings/0000000000/cancel", headers=user_headers).status_code == 404


def test_cancel_requires_login(client):
    assert client.post("/bookings/1234567890/cancel").status_code == 401


def test_cannot_cancel_someone_elses_booking(client, train_factory, make_user):
    info = train_factory(seats=5)
    alice = make_user(email="alice@railconnect.com")
    mallory = make_user(email="mallory@railconnect.com")
    pnr = client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=alice).json()["pnr"]

    response = client.post(f"/bookings/{pnr}/cancel", headers=mallory)
    assert response.status_code == 404
    assert seats_left(client) == 4  # Alice's booking is still active


def test_two_simultaneous_cancels_release_seats_once(client, train_factory, user_headers):
    info = train_factory(seats=10)
    pnr = client.post(
        "/bookings", json=booking_payload(info["schedule_id"], seats=2), headers=user_headers
    ).json()["pnr"]

    def cancel(_):
        return client.post(f"/bookings/{pnr}/cancel", headers=user_headers).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(cancel, range(4)))

    assert codes.count(200) == 1, codes
    assert codes.count(409) == 3, codes
    assert seats_left(client) == 10


# ------------------------------------------------------------------ history / privacy
def test_booking_history_shows_only_own_bookings(client, train_factory, make_user):
    info = train_factory(seats=10)
    alice = make_user(email="alice@railconnect.com")
    bob = make_user(email="bob@railconnect.com")

    client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=alice)
    client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=alice)
    client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=bob)

    assert len(client.get("/bookings", headers=alice).json()) == 2
    assert len(client.get("/bookings", headers=bob).json()) == 1


def test_booking_history_requires_login(client):
    assert client.get("/bookings").status_code == 401


def test_view_single_booking_only_if_it_is_yours(client, train_factory, make_user):
    info = train_factory(seats=10)
    alice = make_user(email="alice@railconnect.com")
    bob = make_user(email="bob@railconnect.com")
    pnr = client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=alice).json()["pnr"]

    assert client.get(f"/bookings/{pnr}", headers=alice).status_code == 200
    assert client.get(f"/bookings/{pnr}", headers=bob).status_code == 404
    assert client.get(f"/bookings/{pnr}").status_code == 401
