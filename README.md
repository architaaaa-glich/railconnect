# RailConnect 🚆

A mini railway booking backend built with **FastAPI**. Railway administrators add trains, routes, fares and seats; passengers sign up, search trains, book tickets (and get a PNR), view their bookings and cancel them. All railway data is fictional. There is no frontend and no real payment: payment is simulated.

## Features

**Accounts**
- Register and log in (passwords hashed with **bcrypt**, never stored in plain text)
- **JWT** access tokens (python-jose) protect all private APIs
- **Logout** with server-side token revocation, **forgot password** and **reset password**
- Users can view only their own profile and bookings

**Admin control** (admin accounts only)
- Add stations, add trains with a route, timings and fares
- Update, deactivate and re-activate trains
- Create journeys for a date and set / change seat availability

**Find a train**
- Search by source station, destination station and journey date
- Shows train details, timings, fare and available seats
- Clear errors for unknown stations, same source and destination, past dates, wrong-direction routes and dates with no trains

**Book a ticket**
- Book 1 to 6 seats, get a unique 10-digit **PNR**, booking confirmation and booking history
- Cancel a confirmed ticket (simulated refund); seats go back to the train
- No overbooking, even when many people book at the same moment
- No double seat release, even if cancel is pressed twice

**Reliability**
- SQLite database through SQLModel
- Input validation with helpful error messages
- Booking and cancellation run inside database transactions
- Automated tests for successful and failed requests

## How the important rules work

| Problem | Solution |
|---|---|
| Two people book the last seat | One atomic SQL statement: `UPDATE ... SET available_seats = available_seats - n WHERE available_seats >= n`. If it changes 0 rows, the seats were already taken and the user gets `409`. |
| Cancelling twice releases seats twice | `UPDATE booking SET status='CANCELLED' WHERE status='CONFIRMED'` changes a row only once; seats are returned only if it did. |
| Half-finished booking | Seat update and booking insert are one transaction: both are saved or neither. |
| Logout | JWTs are stateless, so on logout the token's unique id (`jti`) is saved in a `revokedtoken` table. Every protected request checks this table, so a logged-out token stops working immediately. Expired entries are cleaned up automatically. |
| Reset tokens | Random, stored only as a SHA-256 hash, expire after 15 minutes, work once (atomic update), and a new request cancels older ones. Resetting the password also invalidates all older JWTs. |
| Forgot password email | Simulated: the token is printed in the terminal running the server. The API answers the same way for registered and unregistered emails. |

## Tech stack

Python 3.11+, FastAPI, Uvicorn, SQLModel, SQLite, Pydantic, pydantic-settings, python-jose (JWT), bcrypt, pytest, httpx.

## Installation

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 2. Install packages
pip install -r requirements.txt

# 3. Create your settings file
cp .env.example .env
```

Open `.env` and set:
- `SECRET_KEY` to a long random string (generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`)
- `ADMIN_EMAIL` and `ADMIN_PASSWORD` for the admin account (created automatically on start-up)

## Run the server

```bash
uvicorn app.main:app --reload
```

Open the interactive docs at **http://127.0.0.1:8000/docs**. Log in through `POST /auth/login`, copy the `access_token`, click the **Authorize** button and paste it.

## Run the tests

```bash
pytest -v
```

Tests use a temporary database, so they never touch your real data.

## Project structure

```
app/
  main.py          app creation, router registration, admin seeding
  config.py        settings from environment variables
  database.py      engine and session
  models.py        database tables
  schemas.py       request / response validation
  security.py      bcrypt + JWT helpers
  deps.py          login and admin protection
  services.py      shared helpers
  email_dev.py     development email simulation
  routers/         auth, users, admin, trains (search), bookings
tests/             pytest tests
```

## Important API endpoints

| Method | Endpoint | Who | Purpose |
|---|---|---|---|
| POST | `/auth/register` | public | Create account |
| POST | `/auth/login` | public | Get JWT token |
| POST | `/auth/logout` | user | Revoke current token |
| POST | `/auth/forgot-password` | public | Request reset token (printed in terminal) |
| POST | `/auth/reset-password` | public | Set new password with the token |
| GET | `/users/me` | user | Own profile |
| POST | `/admin/stations` | admin | Add station |
| POST | `/admin/trains` | admin | Add train with route, timings, fares |
| PATCH | `/admin/trains/{id}` | admin | Rename / activate / deactivate |
| POST | `/admin/trains/{id}/deactivate` | admin | Deactivate train |
| PUT | `/admin/trains/{id}/stops` | admin | Change route, timings, fares |
| POST | `/admin/trains/{id}/schedules` | admin | Run train on a date with N seats |
| PATCH | `/admin/schedules/{id}` | admin | Change seat count |
| GET | `/stations` | public | List stations |
| GET | `/trains/search?source=&destination=&date=` | public | Search trains |
| GET | `/trains/{id}` | public | Train details |
| POST | `/bookings` | user | Book ticket, returns PNR |
| GET | `/bookings` | user | My booking history |
| GET | `/bookings/{pnr}` | user | One of my bookings |
| POST | `/bookings/{pnr}/cancel` | user | Cancel booking |

## Sample data (fictional)

Log in as admin, then add these through `/docs`:

```json
POST /admin/stations
{ "code": "NDLS", "name": "New Delhi", "city": "Delhi" }
{ "code": "CNB", "name": "Kanpur Central", "city": "Kanpur" }
{ "code": "PRYJ", "name": "Prayagraj Junction", "city": "Prayagraj" }
```

```json
POST /admin/trains
{
  "number": "90001",
  "name": "RailConnect Express",
  "stops": [
    { "station_code": "NDLS", "departure_time": "06:00", "fare_from_origin": 0 },
    { "station_code": "CNB", "arrival_time": "10:30", "departure_time": "10:35", "fare_from_origin": 450 },
    { "station_code": "PRYJ", "arrival_time": "13:15", "fare_from_origin": 800 }
  ]
}
```

```json
POST /admin/trains/1/schedules
{ "journey_date": "2026-12-20", "total_seats": 5 }
```

## Screenshots

All screenshots are from my own running application (secrets are hidden).

### 1. Signup and login
![Signup and login](screenshots/signup_login.png)

### 2. Reset password
![Forgot and reset password](screenshots/reset_pswrd.png)

### 3. Admin adding a train
![Admin adds train](screenshots/admin_add_train.png)

### 4. Searching for a train and checking seats
![Search train](screenshots/search_train.png)

### 5. Booking a ticket and receiving a PNR
![Book ticket](screenshots/book_ticket_pnr.png)

### 6. Viewing and cancelling a booking
![View and cancel booking](screenshots/view_cancel_booking.png)

### 7. Tests running successfully
![Tests passing](screenshots/tests_passing.png)
