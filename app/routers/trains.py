"""Public APIs for passengers: stations, train details and search."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, select

from app.database import get_session
from app.models import Station, Train, TrainSchedule, TrainStop
from app.schemas import SearchResult, StationRead, TrainDetail
from app.services import require_station, train_detail

router = APIRouter(tags=["Find a train"])


@router.get("/stations", response_model=list[StationRead])
def list_stations(session: Session = Depends(get_session)):
    return session.exec(select(Station).order_by(Station.code)).all()


# NOTE: this route must stay ABOVE "/trains/{train_id}", otherwise FastAPI would try
# to read the word "search" as a train id.
@router.get("/trains/search", response_model=list[SearchResult])
def search_trains(
    source: str = Query(..., min_length=2, max_length=10, description="Station code, e.g. NDLS"),
    destination: str = Query(..., min_length=2, max_length=10, description="Station code, e.g. CNB"),
    journey_date: date = Query(..., alias="date", description="Journey date, YYYY-MM-DD"),
    session: Session = Depends(get_session),
):
    src_code = source.strip().upper()
    dst_code = destination.strip().upper()
    if src_code == dst_code:
        raise HTTPException(400, "Source and destination must be different")

    src = require_station(session, src_code)  # 404 if unknown
    dst = require_station(session, dst_code)

    if journey_date < date.today():
        raise HTTPException(400, "Journey date cannot be in the past")

    route_exists = False
    results: list[SearchResult] = []

    # Every train that stops at the source...
    for src_stop in session.exec(select(TrainStop).where(TrainStop.station_id == src.id)).all():
        # ...and also stops at the destination LATER on its route.
        dst_stop = session.exec(
            select(TrainStop).where(
                TrainStop.train_id == src_stop.train_id, TrainStop.station_id == dst.id
            )
        ).first()
        if dst_stop is None or dst_stop.stop_order <= src_stop.stop_order:
            continue

        train = session.get(Train, src_stop.train_id)
        if train is None or not train.is_active:
            continue
        route_exists = True

        schedule = session.exec(
            select(TrainSchedule).where(
                TrainSchedule.train_id == train.id, TrainSchedule.journey_date == journey_date
            )
        ).first()
        if schedule is None:
            continue

        results.append(
            SearchResult(
                train_id=train.id,
                train_number=train.number,
                train_name=train.name,
                schedule_id=schedule.id,
                journey_date=schedule.journey_date,
                source_code=src.code,
                source_name=src.name,
                destination_code=dst.code,
                destination_name=dst.name,
                departure_time=src_stop.departure_time or src_stop.arrival_time,
                arrival_time=dst_stop.arrival_time or dst_stop.departure_time,
                arrival_day_offset=dst_stop.day - src_stop.day,
                fare_per_seat=dst_stop.fare_from_origin - src_stop.fare_from_origin,
                available_seats=schedule.available_seats,
                total_seats=schedule.total_seats,
            )
        )

    if not route_exists:
        raise HTTPException(404, f"No train runs from {src.name} ({src.code}) to {dst.name} ({dst.code})")
    if not results:
        raise HTTPException(
            404, f"No trains from {src.code} to {dst.code} on {journey_date.isoformat()}"
        )

    results.sort(key=lambda r: (r.departure_time is None, r.departure_time))
    return results


@router.get("/trains/{train_id}", response_model=TrainDetail)
def get_train_details(train_id: int, session: Session = Depends(get_session)):
    """Route, timings, fares and dates of one active train."""
    train = session.get(Train, train_id)
    if train is None or not train.is_active:
        raise HTTPException(404, "Train not found")
    return train_detail(session, train)
