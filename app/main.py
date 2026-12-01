"""RailConnect: a mini railway booking backend.

Run with:  uvicorn app.main:app --reload
Docs at:   http://127.0.0.1:8000/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlmodel import Session, select

from app.config import settings
from app.database import create_db_and_tables, engine
from app.models import User
from app.routers import admin, auth, bookings, trains, users
from app.security import hash_password


def seed_admin() -> None:
    """Create the admin account from ADMIN_EMAIL / ADMIN_PASSWORD (in .env), if missing."""
    if not settings.ADMIN_EMAIL or not settings.ADMIN_PASSWORD:
        print("[RailConnect] ADMIN_EMAIL / ADMIN_PASSWORD not set: no admin account created.")
        return

    email = settings.ADMIN_EMAIL.strip().lower()
    with Session(engine) as session:
        user = session.exec(select(User).where(User.email == email)).first()
        if user is None:
            session.add(
                User(
                    email=email,
                    full_name=settings.ADMIN_NAME,
                    hashed_password=hash_password(settings.ADMIN_PASSWORD),
                    is_admin=True,
                )
            )
            session.commit()
            print(f"[RailConnect] Admin account created: {email}")
        elif not user.is_admin:
            user.is_admin = True
            session.add(user)
            session.commit()
            print(f"[RailConnect] Existing user promoted to admin: {email}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    seed_admin()
    yield


app = FastAPI(
    title="RailConnect",
    description="A mini railway booking backend: accounts, admin control, train search and ticket booking.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(admin.router)
app.include_router(trains.router)
app.include_router(bookings.router)


@app.get("/", tags=["Health"])
def root():
    return {"app": "RailConnect", "status": "running", "docs": "/docs"}
