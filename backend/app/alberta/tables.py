"""SQLite tables for the Alberta outputs (created by init_db with the others)."""
from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class AbCommunity(Base):
    __tablename__ = "ab_communities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[str] = mapped_column(String)          # Overture id
    name: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)               # city / town / village / hamlet / other
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    population: Mapped[int] = mapped_column(Integer)
    population_estimated: Mapped[bool] = mapped_column(Boolean)
    hospital_km: Mapped[float] = mapped_column(Float)
    nearest_hospital: Mapped[str | None] = mapped_column(String, nullable=True)
    road_exits: Mapped[int] = mapped_column(Integer)
    road_node: Mapped[int | None] = mapped_column(Integer, nullable=True)  # nearest road graph node
    road_node_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    row: Mapped[int] = mapped_column(Integer)
    col: Mapped[int] = mapped_column(Integer)


class AbCommunityDay(Base):
    __tablename__ = "ab_community_days"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("ab_communities.id"), index=True)
    date: Mapped[str] = mapped_column(String, index=True)  # YYYY-MM-DD
    risk_score: Mapped[float] = mapped_column(Float)       # 0-100
    factors: Mapped[dict] = mapped_column(JSON)            # each factor 0-1 plus raw values
    warning_level: Mapped[str] = mapped_column(String, index=True)  # order / alert / advisory / none
    warning_reason: Mapped[str] = mapped_column(String)
    nearest_fire_km: Mapped[float | None] = mapped_column(Float, nullable=True)  # None = no active fire
    nearest_fire: Mapped[str | None] = mapped_column(String, nullable=True)
