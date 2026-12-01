"""Booking, cancellation, booking history.

The two important rules:
  * Booking:      UPDATE ... SET available_seats = available_seats - n WHERE available_seats >= n
                  If that changes 0 rows, the seats were taken first -> 409. Two people can never
                  get the same seat, because the database applies the UPDATE one at a time.
  * Cancellation: UPDATE booking SET status='CANCELLED' WHERE status='CONFIRMED'
                  Only the first cancel changes a row, so seats are released exactly once.
Both happen inside ONE transaction: either everything is saved or nothing is.
"""
import secrets
import string
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.database import get_session
from app.deps import get_current_user
from app.models import (
    BOOKING_CANCELLED,
    BOOKING_CONFIRMED,
    PAYMENT_REFUNDED,
    Booking,
    Train,
    TrainSchedule,
    TrainStop,
    User,
    utcnow,
)
from app.schemas import BookingCreate, BookingRead
from app.services import require_station

router = APIRouter(prefix="/bookings", tags=["Bookings"])


def _generate_pnr(session: Session) -> str:
    """A unique 10-digit PNR (the database also enforces uniqueness)."""
    for _ in range(10):
        pnr = "".join(secrets.choice(string.digits) for _ in range(10))
        if session.exec(select(Booking).where(Booking.pnr == pnr)).first() is None:
            return pnr
    raise HTTPException(500, "Could not generate a PNR, please try again")


def _get_own_booking(session: Session, user: User, pnr: str) -> Booking:
    # Filtering by user_id means other people's bookings look like "not found".
    booking = session.exec(
        select(Booking).where(Booking.pnr == pnr.strip(), Booking.user_id == user.id)
    ).first()
    if booking is None:
        raise HTTPException(404, "Booking not found")
    return booking


@router.post("", response_model=BookingRead, status_code=201)
def book_ticket(
    data: BookingCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    # Simulated payment: nothing is touched if it fails.
    if not data.payment_success:
        raise HTTPException(402, "Payment failed (simulated). No seats were reserved.")

    schedule = session.get(TrainSchedule, data.schedule_id)
    if schedule is None:
        raise HTTPException(404, "Schedule not found. Use the schedule_id from the search results.")

    train = session.get(Train, schedule.train_id)
    if train is None or not train.is_active:
        raise HTTPException(400, "This train is not available for booking")
    if schedule.journey_date < date.today():
        raise HTTPException(400, "This journey date has already passed")

    src = require_station(session, data.source)
    dst = require_station(session, data.destination)
    if src.id == dst.id:
        raise HTTPException(400, "Source and destination must be different")

    src_stop = session.exec(
        select(TrainStop).where(TrainStop.train_id == train.id, TrainStop.station_id == src.id)
    ).first()
    dst_stop = session.exec(
        select(TrainStop).where(TrainStop.train_id == train.id, TrainStop.station_id == dst.id)
    ).first()
    if src_stop is None or dst_stop is None or src_stop.stop_order >= dst_stop.stop_order:
        raise HTTPException(
            400, f"Train {train.number} does not run from {src.code} to {dst.code}"
        )

    fare_per_seat = dst_stop.fare_from_origin - src_stop.fare_from_origin
    pnr = _generate_pnr(session)

    try:
        # Step 1: take the seats, but only if enough are still free (atomic).
        result = session.exec(
            update(TrainSchedule)
            .where(
                TrainSchedule.id == schedule.id,
                TrainSchedule.available_seats >= data.seats,
            )
            .values(available_seats=TrainSchedule.available_seats - data.seats)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            session.rollback()
            session.refresh(schedule)
            if schedule.available_seats == 0:
                raise HTTPException(409, "Sold out: no seats are left on this train for that date")
            raise HTTPException(
                409,
                f"Only {schedule.available_seats} seat(s) left, but you asked for {data.seats}",
            )

        # Step 2: create the booking. Same transaction as step 1.
        booking = Booking(
            pnr=pnr,
            user_id=user.id,
            schedule_id=schedule.id,
            train_number=train.number,
            train_name=train.name,
            journey_date=schedule.journey_date,
            source_code=src.code,
            destination_code=dst.code,
            passenger_name=data.passenger_name.strip(),
            seats_booked=data.seats,
            fare_per_seat=fare_per_seat,
            total_fare=fare_per_seat * data.seats,
        )
        session.add(booking)
        session.commit()  # seats taken + booking saved together
    except IntegrityError:
        session.rollback()  # undo everything, including the seat count
        raise HTTPException(409, "Could not complete the booking. Please try again.")

    session.refresh(booking)
    return booking


@router.get("", response_model=list[BookingRead])
def my_bookings(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Booking history of the logged-in user only, newest first."""
    return session.exec(
        select(Booking).where(Booking.user_id == user.id).order_by(Booking.id.desc())
    ).all()


@router.get("/{pnr}", response_model=BookingRead)
def get_booking(
    pnr: str, user: User = Depends(get_current_user), session: Session = Depends(get_session)
):
    return _get_own_booking(session, user, pnr)


@router.post("/{pnr}/cancel", response_model=BookingRead)
def cancel_booking(
    pnr: str, user: User = Depends(get_current_user), session: Session = Depends(get_session)
):
    booking = _get_own_booking(session, user, pnr)

    if booking.status != BOOKING_CONFIRMED:
        raise HTTPException(409, "This booking is already cancelled")
    if booking.journey_date < date.today():
        raise HTTPException(400, "This ticket cannot be cancelled because the journey date has passed")

    booking_id = booking.id
    schedule_id = booking.schedule_id
    seats = booking.seats_booked

    try:
        # Step 1: flip CONFIRMED -> CANCELLED. If two cancel requests arrive together,
        # only one of them changes a row, so seats can't be released twice.
        result = session.exec(
            update(Booking)
            .where(Booking.id == booking_id, Booking.status == BOOKING_CONFIRMED)
            .values(
                status=BOOKING_CANCELLED,
                payment_status=PAYMENT_REFUNDED,  # simulated refund
                cancelled_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            session.rollback()
            raise HTTPException(409, "This booking is already cancelled")

        # Step 2: give the seats back. Same transaction as step 1.
        session.exec(
            update(TrainSchedule)
            .where(TrainSchedule.id == schedule_id)
            .values(available_seats=TrainSchedule.available_seats + seats)
            .execution_options(synchronize_session=False)
        )
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise

    session.refresh(booking)
    return booking
