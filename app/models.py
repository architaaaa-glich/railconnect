"""Database tables.

Money is stored as whole rupees (int) so there are no rounding problems.
All datetimes are naive UTC (NaiveDatetime tells SQLModel not to require a timezone).
"""
from datetime import date, datetime, time, timezone
from typing import Optional

from pydantic import NaiveDatetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

BOOKING_CONFIRMED = "CONFIRMED"
BOOKING_CANCELLED = "CANCELLED"
PAYMENT_PAID = "PAID"
PAYMENT_REFUNDED = "REFUNDED"


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    full_name: str
    hashed_password: str
    is_admin: bool = False
    is_active: bool = True
    # Bumped on password reset; JWTs carrying an older number stop working.
    token_version: int = 0
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class RevokedToken(SQLModel, table=True):
    """JWTs that were logged out. We store only the token id (jti)."""

    jti: str = Field(primary_key=True)
    expires_at: NaiveDatetime = Field(index=True)


class PasswordResetToken(SQLModel, table=True):
    """We store only a SHA-256 hash of the token, never the token itself."""

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    token_hash: str = Field(index=True, unique=True)
    expires_at: NaiveDatetime
    used: bool = False
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class Station(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(index=True, unique=True)  # e.g. NDLS
    name: str
    city: str


class Train(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    number: str = Field(index=True, unique=True)
    name: str
    is_active: bool = True
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class TrainStop(SQLModel, table=True):
    """One station on a train's route, with timings and fare.

    fare_from_origin is the cumulative fare from the first station, so the fare
    between two stops is simply:  destination.fare_from_origin - source.fare_from_origin
    """

    __table_args__ = (
        UniqueConstraint("train_id", "station_id"),
        UniqueConstraint("train_id", "stop_order"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    train_id: int = Field(foreign_key="train.id", index=True)
    station_id: int = Field(foreign_key="station.id", index=True)
    stop_order: int
    arrival_time: Optional[time] = None
    departure_time: Optional[time] = None
    day: int = 1  # 1 = day the train starts, 2 = after midnight, ...
    fare_from_origin: int = 0


class TrainSchedule(SQLModel, table=True):
    """A train running on one date, with its seat counts."""

    __table_args__ = (UniqueConstraint("train_id", "journey_date"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    train_id: int = Field(foreign_key="train.id", index=True)
    journey_date: date = Field(index=True)
    total_seats: int
    available_seats: int


class Booking(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    pnr: str = Field(index=True, unique=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    schedule_id: int = Field(foreign_key="trainschedule.id", index=True)

    # Copied at booking time so the ticket never changes if an admin edits the train.
    train_number: str
    train_name: str
    journey_date: date
    source_code: str
    destination_code: str

    passenger_name: str
    seats_booked: int
    fare_per_seat: int
    total_fare: int

    status: str = BOOKING_CONFIRMED
    payment_status: str = PAYMENT_PAID  # simulated
    booked_at: NaiveDatetime = Field(default_factory=utcnow)
    cancelled_at: Optional[NaiveDatetime] = None