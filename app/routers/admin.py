"""Admin APIs: stations, trains, routes, timings, fares and seats.

Every route here needs a valid admin token (see the router-level dependency).
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import require_admin
from app.models import BOOKING_CONFIRMED, Booking, Station, Train, TrainSchedule
from app.schemas import (
    ScheduleCreate,
    ScheduleRead,
    ScheduleUpdate,
    StationCreate,
    StationRead,
    StopsReplace,
    TrainCreate,
    TrainDetail,
    TrainUpdate,
)
from app.services import replace_stops, train_detail

router = APIRouter(prefix="/admin", tags=["Admin"], dependencies=[Depends(require_admin)])


def _get_train(session: Session, train_id: int) -> Train:
    train = session.get(Train, train_id)
    if train is None:
        raise HTTPException(404, "Train not found")
    return train


# ------------------------------------------------------------------ stations
@router.post("/stations", response_model=StationRead, status_code=201)
def add_station(data: StationCreate, session: Session = Depends(get_session)):
    if session.exec(select(Station).where(Station.code == data.code)).first():
        raise HTTPException(409, f"Station code '{data.code}' already exists")
    station = Station(code=data.code, name=data.name.strip(), city=data.city.strip())
    session.add(station)
    session.commit()
    session.refresh(station)
    return station


# -------------------------------------------------------------------- trains
@router.get("/trains", response_model=list[TrainDetail])
def list_all_trains(session: Session = Depends(get_session)):
    """All trains, including deactivated ones."""
    trains = session.exec(select(Train).order_by(Train.number)).all()
    return [train_detail(session, t) for t in trains]


@router.post("/trains", response_model=TrainDetail, status_code=201)
def add_train(data: TrainCreate, session: Session = Depends(get_session)):
    """Create a train together with its route: stations, timings and fares."""
    if session.exec(select(Train).where(Train.number == data.number)).first():
        raise HTTPException(409, f"Train number {data.number} already exists")

    train = Train(number=data.number, name=data.name.strip())
    session.add(train)
    session.flush()  # gives the train an id; nothing is saved until commit
    replace_stops(session, train.id, data.stops)  # raises 404 if a station code is unknown
    session.commit()
    session.refresh(train)
    return train_detail(session, train)


@router.get("/trains/{train_id}", response_model=TrainDetail)
def get_train(train_id: int, session: Session = Depends(get_session)):
    return train_detail(session, _get_train(session, train_id))


@router.patch("/trains/{train_id}", response_model=TrainDetail)
def update_train(train_id: int, data: TrainUpdate, session: Session = Depends(get_session)):
    train = _get_train(session, train_id)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "Nothing to update. Send 'name' and/or 'is_active'.")
    if "name" in changes and changes["name"] is not None:
        train.name = changes["name"].strip()
    if "is_active" in changes and changes["is_active"] is not None:
        train.is_active = changes["is_active"]
    session.add(train)
    session.commit()
    session.refresh(train)
    return train_detail(session, train)


@router.post("/trains/{train_id}/deactivate", response_model=TrainDetail)
def deactivate_train(train_id: int, session: Session = Depends(get_session)):
    """Soft delete: the train disappears from search and cannot be booked,
    but its data and old bookings stay in the database."""
    train = _get_train(session, train_id)
    train.is_active = False
    session.add(train)
    session.commit()
    session.refresh(train)
    return train_detail(session, train)


@router.put("/trains/{train_id}/stops", response_model=TrainDetail)
def replace_train_route(
    train_id: int, data: StopsReplace, session: Session = Depends(get_session)
):
    """Replace the route, timings and fares of a train."""
    train = _get_train(session, train_id)

    schedule_ids = [
        s.id
        for s in session.exec(select(TrainSchedule).where(TrainSchedule.train_id == train.id)).all()
    ]
    if schedule_ids:
        has_live_booking = session.exec(
            select(Booking).where(
                col(Booking.schedule_id).in_(schedule_ids),
                Booking.status == BOOKING_CONFIRMED,
            )
        ).first()
        if has_live_booking:
            raise HTTPException(
                409, "This train has confirmed bookings, so its route cannot be changed"
            )

    replace_stops(session, train.id, data.stops)
    session.commit()
    session.refresh(train)
    return train_detail(session, train)


# ----------------------------------------------------------------- schedules
@router.post("/trains/{train_id}/schedules", response_model=ScheduleRead, status_code=201)
def add_schedule(
    train_id: int, data: ScheduleCreate, session: Session = Depends(get_session)
):
    """Make a train run on a date, with a number of seats."""
    train = _get_train(session, train_id)
    if data.journey_date < date.today():
        raise HTTPException(400, "Journey date cannot be in the past")
    existing = session.exec(
        select(TrainSchedule).where(
            TrainSchedule.train_id == train.id, TrainSchedule.journey_date == data.journey_date
        )
    ).first()
    if existing:
        raise HTTPException(
            409,
            f"Train {train.number} already has a schedule on {data.journey_date} "
            f"(schedule_id {existing.id}). Use PATCH /admin/schedules/{existing.id} to change seats.",
        )

    schedule = TrainSchedule(
        train_id=train.id,
        journey_date=data.journey_date,
        total_seats=data.total_seats,
        available_seats=data.total_seats,
    )
    session.add(schedule)
    session.commit()
    session.refresh(schedule)
    return schedule


@router.patch("/schedules/{schedule_id}", response_model=ScheduleRead)
def update_seats(
    schedule_id: int, data: ScheduleUpdate, session: Session = Depends(get_session)
):
    """Change the total seats. Seats already booked stay booked:
    available = new_total - already_booked."""
    schedule = session.get(TrainSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")

    new_total = data.total_seats
    booked = TrainSchedule.total_seats - TrainSchedule.available_seats

    # One atomic UPDATE, so a booking happening at the same moment cannot be lost.
    result = session.exec(
        update(TrainSchedule)
        .where(TrainSchedule.id == schedule_id, booked <= new_total)
        .values(total_seats=new_total, available_seats=new_total - booked)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        session.rollback()
        session.refresh(schedule)
        already = schedule.total_seats - schedule.available_seats
        raise HTTPException(
            409, f"{already} seats are already booked, so total seats cannot be less than {already}"
        )
    session.commit()
    session.refresh(schedule)
    return schedule
