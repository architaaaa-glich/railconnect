"""Admin control and train search."""
from datetime import date, timedelta

from tests.conftest import JOURNEY_DATE, booking_payload, search


# ------------------------------------------------------------------ admin security
def test_admin_api_needs_login(client):
    response = client.post("/admin/stations", json={"code": "NDLS", "name": "New Delhi", "city": "Delhi"})
    assert response.status_code == 401


def test_normal_user_cannot_use_admin_api(client, user_headers):
    response = client.post(
        "/admin/stations",
        json={"code": "NDLS", "name": "New Delhi", "city": "Delhi"},
        headers=user_headers,
    )
    assert response.status_code == 403
    assert client.get("/admin/trains", headers=user_headers).status_code == 403


# ------------------------------------------------------------------ stations
def test_admin_adds_station_and_duplicate_is_rejected(client, admin_headers):
    payload = {"code": "ndls", "name": "New Delhi", "city": "Delhi"}
    first = client.post("/admin/stations", json=payload, headers=admin_headers)
    assert first.status_code == 201
    assert first.json()["code"] == "NDLS"  # upper-cased

    second = client.post("/admin/stations", json=payload, headers=admin_headers)
    assert second.status_code == 409

    stations = client.get("/stations").json()
    assert [s["code"] for s in stations] == ["NDLS"]


# ------------------------------------------------------------------ trains
def test_admin_adds_train_with_route(client, train_factory):
    info = train_factory(seats=10)
    train = info["train"]
    assert train["number"] == "90001"
    assert train["is_active"] is True
    assert [s["station_code"] for s in train["stops"]] == ["NDLS", "CNB", "PRYJ"]
    assert [s["stop_order"] for s in train["stops"]] == [1, 2, 3]


def test_admin_cannot_add_train_with_unknown_station(client, admin_headers):
    response = client.post(
        "/admin/trains",
        json={
            "number": "90002",
            "name": "Ghost Express",
            "stops": [
                {"station_code": "AAAA", "departure_time": "06:00", "fare_from_origin": 0},
                {"station_code": "BBBB", "arrival_time": "09:00", "fare_from_origin": 300},
            ],
        },
        headers=admin_headers,
    )
    assert response.status_code == 404
    assert "AAAA" in response.json()["detail"]
    # Nothing half-saved:
    assert client.get("/admin/trains", headers=admin_headers).json() == []


def test_admin_cannot_add_duplicate_train_number(client, train_factory, admin_headers):
    train_factory()
    response = client.post(
        "/admin/trains",
        json={
            "number": "90001",
            "name": "Copycat",
            "stops": [
                {"station_code": "NDLS", "departure_time": "06:00", "fare_from_origin": 0},
                {"station_code": "CNB", "arrival_time": "10:30", "fare_from_origin": 450},
            ],
        },
        headers=admin_headers,
    )
    assert response.status_code == 409


def test_train_validation_errors(client, admin_headers):
    base = {"number": "90003", "name": "Bad Train"}

    # fare that does not increase
    response = client.post(
        "/admin/trains",
        json={
            **base,
            "stops": [
                {"station_code": "NDLS", "departure_time": "06:00", "fare_from_origin": 0},
                {"station_code": "CNB", "arrival_time": "10:30", "fare_from_origin": 0},
            ],
        },
        headers=admin_headers,
    )
    assert response.status_code == 422

    # arrives before it departs
    response = client.post(
        "/admin/trains",
        json={
            **base,
            "stops": [
                {"station_code": "NDLS", "departure_time": "10:00", "fare_from_origin": 0},
                {"station_code": "CNB", "arrival_time": "08:00", "fare_from_origin": 300},
            ],
        },
        headers=admin_headers,
    )
    assert response.status_code == 422

    # only one stop
    response = client.post(
        "/admin/trains",
        json={**base, "stops": [{"station_code": "NDLS", "departure_time": "06:00"}]},
        headers=admin_headers,
    )
    assert response.status_code == 422

    # bad train number
    response = client.post(
        "/admin/trains",
        json={"number": "ABC", "name": "Bad Number", "stops": []},
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_overnight_train_with_day_field_is_accepted(client, admin_headers):
    for code, name in [("NDLS", "New Delhi"), ("HWH", "Howrah Junction")]:
        client.post(
            "/admin/stations", json={"code": code, "name": name, "city": name}, headers=admin_headers
        )
    response = client.post(
        "/admin/trains",
        json={
            "number": "90010",
            "name": "Night Mail",
            "stops": [
                {"station_code": "NDLS", "departure_time": "22:00", "fare_from_origin": 0},
                {"station_code": "HWH", "arrival_time": "08:00", "day": 2, "fare_from_origin": 1200},
            ],
        },
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text


def test_admin_updates_train_name(client, train_factory, admin_headers):
    train = train_factory()["train"]
    response = client.patch(
        f"/admin/trains/{train['id']}", json={"name": "Renamed Express"}, headers=admin_headers
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Express"

    empty = client.patch(f"/admin/trains/{train['id']}", json={}, headers=admin_headers)
    assert empty.status_code == 400


def test_admin_changes_fares_by_replacing_route(client, train_factory, admin_headers):
    info = train_factory()
    response = client.put(
        f"/admin/trains/{info['train']['id']}/stops",
        json={
            "stops": [
                {"station_code": "NDLS", "departure_time": "06:00", "fare_from_origin": 0},
                {"station_code": "CNB", "arrival_time": "10:30", "fare_from_origin": 500},
            ]
        },
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert search(client).json()[0]["fare_per_seat"] == 500


def test_route_cannot_change_when_confirmed_bookings_exist(
    client, train_factory, admin_headers, user_headers
):
    info = train_factory()
    client.post("/bookings", json=booking_payload(info["schedule_id"]), headers=user_headers)
    response = client.put(
        f"/admin/trains/{info['train']['id']}/stops",
        json={
            "stops": [
                {"station_code": "NDLS", "departure_time": "06:00", "fare_from_origin": 0},
                {"station_code": "CNB", "arrival_time": "10:30", "fare_from_origin": 500},
            ]
        },
        headers=admin_headers,
    )
    assert response.status_code == 409


# ------------------------------------------------------------------ schedules / seats
def test_admin_cannot_schedule_in_the_past_or_twice(client, train_factory, admin_headers):
    info = train_factory()
    train_id = info["train"]["id"]

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    past = client.post(
        f"/admin/trains/{train_id}/schedules",
        json={"journey_date": yesterday, "total_seats": 10},
        headers=admin_headers,
    )
    assert past.status_code == 400

    duplicate = client.post(
        f"/admin/trains/{train_id}/schedules",
        json={"journey_date": JOURNEY_DATE, "total_seats": 10},
        headers=admin_headers,
    )
    assert duplicate.status_code == 409


def test_admin_updates_seat_count(client, train_factory, admin_headers, user_headers):
    info = train_factory(seats=10)
    url = f"/admin/schedules/{info['schedule_id']}"

    response = client.patch(url, json={"total_seats": 20}, headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["total_seats"] == 20
    assert response.json()["available_seats"] == 20

    # 4 seats get booked...
    client.post("/bookings", json=booking_payload(info["schedule_id"], seats=4), headers=user_headers)

    # ...so total cannot drop below 4
    too_low = client.patch(url, json={"total_seats": 3}, headers=admin_headers)
    assert too_low.status_code == 409

    # but 6 is fine and leaves 2 available
    ok = client.patch(url, json={"total_seats": 6}, headers=admin_headers)
    assert ok.status_code == 200
    assert ok.json()["available_seats"] == 2


def test_deactivated_train_disappears_from_search_and_cannot_be_booked(
    client, train_factory, admin_headers, user_headers
):
    info = train_factory()
    assert search(client).status_code == 200

    response = client.post(f"/admin/trains/{info['train']['id']}/deactivate", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["is_active"] is False

    assert search(client).status_code == 404
    booking = client.post(
        "/bookings", json=booking_payload(info["schedule_id"]), headers=user_headers
    )
    assert booking.status_code == 400
    assert client.get(f"/trains/{info['train']['id']}").status_code == 404

    # Admin can still see it, and can switch it back on.
    assert len(client.get("/admin/trains", headers=admin_headers).json()) == 1
    client.patch(
        f"/admin/trains/{info['train']['id']}", json={"is_active": True}, headers=admin_headers
    )
    assert search(client).status_code == 200


# ------------------------------------------------------------------ search
def test_search_shows_details_fare_timings_and_seats(client, train_factory):
    train_factory(seats=10)
    response = search(client, "NDLS", "CNB")
    assert response.status_code == 200
    results = response.json()
    assert len(results) == 1

    result = results[0]
    assert result["train_number"] == "90001"
    assert result["train_name"] == "RailConnect Express"
    assert result["source_code"] == "NDLS"
    assert result["destination_code"] == "CNB"
    assert result["departure_time"] == "06:00:00"
    assert result["arrival_time"] == "10:30:00"
    assert result["fare_per_seat"] == 450
    assert result["available_seats"] == 10
    assert result["total_seats"] == 10
    assert result["journey_date"] == JOURNEY_DATE


def test_search_between_intermediate_stations_uses_the_fare_difference(client, train_factory):
    train_factory()
    result = search(client, "CNB", "PRYJ").json()[0]
    assert result["fare_per_seat"] == 350  # 800 - 450
    assert result["departure_time"] == "10:35:00"
    assert result["arrival_time"] == "13:15:00"


def test_search_is_case_insensitive(client, train_factory):
    train_factory()
    assert search(client, "ndls", "cnb").status_code == 200


def test_search_wrong_direction_means_no_such_route(client, train_factory):
    train_factory()
    response = search(client, "CNB", "NDLS")  # the train only runs NDLS -> CNB
    assert response.status_code == 404
    assert "No train runs" in response.json()["detail"]


def test_search_same_source_and_destination(client, train_factory):
    train_factory()
    response = search(client, "NDLS", "NDLS")
    assert response.status_code == 400


def test_search_unknown_station(client, train_factory):
    train_factory()
    response = search(client, "NDLS", "ZZZZ")
    assert response.status_code == 404
    assert "ZZZZ" in response.json()["detail"]


def test_search_past_date(client, train_factory):
    train_factory()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assert search(client, journey_date=yesterday).status_code == 400


def test_search_date_with_no_trains(client, train_factory):
    train_factory()
    other_day = (date.today() + timedelta(days=30)).isoformat()
    response = search(client, journey_date=other_day)
    assert response.status_code == 404
    assert "No trains" in response.json()["detail"]


def test_search_missing_or_bad_parameters(client, train_factory):
    train_factory()
    assert client.get("/trains/search", params={"source": "NDLS"}).status_code == 422
    bad_date = client.get(
        "/trains/search", params={"source": "NDLS", "destination": "CNB", "date": "31-12-2030"}
    )
    assert bad_date.status_code == 422


def test_train_details_endpoint(client, train_factory):
    train = train_factory()["train"]
    response = client.get(f"/trains/{train['id']}")
    assert response.status_code == 200
    assert len(response.json()["stops"]) == 3
    assert client.get("/trains/99999").status_code == 404
