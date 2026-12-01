"""Helper functions shared by several routers."""
from typing import Optional

from fastapi import HTTPException
from sqlmodel import Session, select

from app.models import Station, Train, TrainSchedule, TrainStop
from app.schemas import ScheduleRead, StopIn, StopRead, TrainDetail


def get_station_by_code(session: Session, code: str) -> Optional[Station]:
    return session.exec(select(Station).where(Station.code == code.strip().upper())).first()


def require_station(session: Session, code: str) -> Station:
    station = get_station_by_code(session, code)
    if station is None:
        raise HTTPException(404, f"Station '{code.strip().upper()}' does not exist")
    return station


def get_stops(session: Session, train_id: int) -> list[TrainStop]:
    return list(
        session.exec(
            select(TrainStop).where(TrainStop.train_id == train_id).order_by(TrainStop.stop_order)
        ).all()
    )


def replace_stops(session: Session, train_id: int, stops_in: list[StopIn]) -> None:
    """Replace a train's whole route. The caller commits (so it is one transaction)."""
    # Resolve every station first, so a typo fails before anything is deleted.
    resolved = [(stop, require_station(session, stop.station_code)) for stop in stops_in]

    for old_stop in get_stops(session, train_id):
        session.delete(old_stop)
    session.flush()  # run the deletes now, so the new rows don't clash with old ones

    for order, (stop, station) in enumerate(resolved, start=1):
        session.add(
            TrainStop(
                train_id=train_id,
                station_id=station.id,
                stop_order=order,
                arrival_time=stop.arrival_time,
                departure_time=stop.departure_time,
                day=stop.day,
                fare_from_origin=stop.fare_from_origin,
            )
        )


def train_detail(session: Session, train: Train) -> TrainDetail:
    stops = []
    for stop in get_stops(session, train.id):
        station = session.get(Station, stop.station_id)
        stops.append(
            StopRead(
                station_code=station.code,
                station_name=station.name,
                stop_order=stop.stop_order,
                arrival_time=stop.arrival_time,
                departure_time=stop.departure_time,
                day=stop.day,
                fare_from_origin=stop.fare_from_origin,
            )
        )
    schedules = session.exec(
        select(TrainSchedule)
        .where(TrainSchedule.train_id == train.id)
        .order_by(TrainSchedule.journey_date)
    ).all()
    return TrainDetail(
        id=train.id,
        number=train.number,
        name=train.name,
        is_active=train.is_active,
        stops=stops,
        schedules=[ScheduleRead.model_validate(s) for s in schedules],
    )
