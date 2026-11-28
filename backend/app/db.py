"""SQLAlchemy models and session setup (SQLite)."""
import os
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import DATA_DIR

DB_URL = os.environ.get("WILDFIRE_DB_URL", f"sqlite:///{DATA_DIR / 'wildfire.db'}")

engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Community(Base):
    __tablename__ = "communities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    region: Mapped[str] = mapped_column(String, index=True)  # bc / ab / sk / yt / nt
    name: Mapped[str] = mapped_column(String)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    population: Mapped[int] = mapped_column(Integer)
    pct_over_65: Mapped[float] = mapped_column(Float)


class Facility(Base):
    __tablename__ = "facilities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    region: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String)  # food_water / healthcare / road / power / farming
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    material: Mapped[str] = mapped_column(String)


class Weather(Base):
    __tablename__ = "weather"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    region: Mapped[str] = mapped_column(String, index=True)
    station: Mapped[str | None] = mapped_column(String, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime)
    wind_speed: Mapped[float] = mapped_column(Float)
    wind_dir: Mapped[float] = mapped_column(Float)
    temp: Mapped[float] = mapped_column(Float)
    rh: Mapped[float] = mapped_column(Float)
    fwi: Mapped[float] = mapped_column(Float)


class BurnHistory(Base):
    __tablename__ = "burn_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    region: Mapped[str] = mapped_column(String, index=True)
    year: Mapped[int] = mapped_column(Integer)
    geometry: Mapped[str] = mapped_column(String)  # WKT polygon


class Scenario(Base):
    __tablename__ = "scenarios"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    region: Mapped[str] = mapped_column(String)
    inputs: Mapped[dict] = mapped_column(JSON)
    plan_type: Mapped[str] = mapped_column(String)


class Result(Base):
    __tablename__ = "results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id"))
    entity_id: Mapped[str] = mapped_column(String)  # e.g. "community:1", "facility:4"
    burn_prob: Mapped[float] = mapped_column(Float)
    arrival_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    severity: Mapped[float] = mapped_column(Float)
    impact_type: Mapped[str] = mapped_column(String)  # direct / indirect / none
    assigned_resources: Mapped[dict] = mapped_column(JSON, default=dict)


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
