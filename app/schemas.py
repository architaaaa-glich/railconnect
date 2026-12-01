"""Request and response shapes (Pydantic). FastAPI uses these to validate input
and to produce clear 422 error messages automatically."""
from datetime import date, datetime, time
from typing import Annotated, Optional

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)


# ---------------------------------------------------------------- passwords
def _check_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters long")
    if len(value.encode("utf-8")) > 72:  # bcrypt limit
        raise ValueError("Password must be at most 72 bytes long")
    if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
        raise ValueError("Password must contain at least one letter and one number")
    return value


Password = Annotated[str, AfterValidator(_check_password)]


class MessageResponse(BaseModel):
    message: str


# ---------------------------------------------------------------- accounts
class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=100)
    password: Password


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    is_admin: bool
    created_at: datetime


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: Password


# ---------------------------------------------------------------- stations
class StationCreate(BaseModel):
    code: str = Field(min_length=2, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    name: str = Field(min_length=2, max_length=100)
    city: str = Field(min_length=2, max_length=100)

    @field_validator("code")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class StationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    city: str


# ---------------------------------------------------------------- trains
class StopIn(BaseModel):
    station_code: str = Field(min_length=2, max_length=10)
    arrival_time: Optional[time] = None
    departure_time: Optional[time] = None
    day: int = Field(default=1, ge=1, le=5, description="1 = start day, 2 = next day, ...")
    fare_from_origin: int = Field(
        default=0, ge=0, description="Cumulative fare in rupees from the first station"
    )

    @field_validator("station_code")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()


def _validate_stops(stops: list[StopIn]) -> list[StopIn]:
    if len(stops) < 2:
        raise ValueError("A route needs at least 2 stops")

    codes = [s.station_code for s in stops]
    if len(set(codes)) != len(codes):
        raise ValueError("A station can appear only once in a route")

    first, last = stops[0], stops[-1]
    if first.departure_time is None:
        raise ValueError("The first stop needs a departure_time")
    if last.arrival_time is None:
        raise ValueError("The last stop needs an arrival_time")
    if first.fare_from_origin != 0:
        raise ValueError("fare_from_origin of the first stop must be 0")

    previous_fare = 0
    previous_minutes = -1
    for index, stop in enumerate(stops):
        if stop.arrival_time is None and stop.departure_time is None:
            raise ValueError(f"Stop {stop.station_code} needs an arrival or departure time")
        if index > 0 and stop.fare_from_origin <= previous_fare:
            raise ValueError(
                f"fare_from_origin must keep increasing along the route (check {stop.station_code})"
            )
        previous_fare = stop.fare_from_origin
        for t in (stop.arrival_time, stop.departure_time):
            if t is None:
                continue
            minutes = (stop.day - 1) * 1440 + t.hour * 60 + t.minute
            if minutes < previous_minutes:
                raise ValueError(
                    f"Timings at {stop.station_code} go back in time; check the times and 'day'"
                )
            previous_minutes = minutes
    return stops


class TrainCreate(BaseModel):
    number: str = Field(pattern=r"^\d{4,5}$", description="4 or 5 digit train number")
    name: str = Field(min_length=2, max_length=100)
    stops: list[StopIn]

    @field_validator("stops")
    @classmethod
    def _check_stops(cls, v: list[StopIn]) -> list[StopIn]:
        return _validate_stops(v)


class StopsReplace(BaseModel):
    stops: list[StopIn]

    @field_validator("stops")
    @classmethod
    def _check_stops(cls, v: list[StopIn]) -> list[StopIn]:
        return _validate_stops(v)


class TrainUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    is_active: Optional[bool] = None


class StopRead(BaseModel):
    station_code: str
    station_name: str
    stop_order: int
    arrival_time: Optional[time]
    departure_time: Optional[time]
    day: int
    fare_from_origin: int


class ScheduleCreate(BaseModel):
    journey_date: date
    total_seats: int = Field(ge=1, le=2000)


class ScheduleUpdate(BaseModel):
    total_seats: int = Field(ge=1, le=2000)


class ScheduleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    train_id: int
    journey_date: date
    total_seats: int
    available_seats: int


class TrainDetail(BaseModel):
    id: int
    number: str
    name: str
    is_active: bool
    stops: list[StopRead]
    schedules: list[ScheduleRead]


class SearchResult(BaseModel):
    train_id: int
    train_number: str
    train_name: str
    schedule_id: int
    journey_date: date
    source_code: str
    source_name: str
    destination_code: str
    destination_name: str
    departure_time: Optional[time]
    arrival_time: Optional[time]
    arrival_day_offset: int  # 0 = same day, 1 = next day, ...
    fare_per_seat: int
    available_seats: int
    total_seats: int


# ---------------------------------------------------------------- bookings
class BookingCreate(BaseModel):
    schedule_id: int = Field(ge=1, description="schedule_id from the search results")
    source: str = Field(min_length=2, max_length=10, description="Station code, e.g. NDLS")
    destination: str = Field(min_length=2, max_length=10, description="Station code, e.g. CNB")
    passenger_name: str = Field(min_length=2, max_length=100)
    seats: int = Field(default=1, ge=1, le=6)
    payment_success: bool = Field(
        default=True, description="Simulated payment result. Send false to test a failed payment."
    )


class BookingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    pnr: str
    train_number: str
    train_name: str
    journey_date: date
    source_code: str
    destination_code: str
    passenger_name: str
    seats_booked: int
    fare_per_seat: int
    total_fare: int
    status: str
    payment_status: str
    booked_at: datetime
    cancelled_at: Optional[datetime]
