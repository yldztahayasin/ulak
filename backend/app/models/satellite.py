import uuid
from datetime import UTC, date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPk


class SatelliteSearch(UUIDPk, Base):
    """One search for the ground shown in an uploaded satellite / aerial image (services/satellite.py). With a
    region: inside that place, on a Sentinel-2 scene. Without: world-wide, on the EarthLoc archive. Results are
    private to the uploader and never become an event location. Not part of data packages."""

    __tablename__ = "satellite_searches"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'done', 'failed')", name="status"),
        CheckConstraint("num_nonnulls(lat, lon, radius_km) IN (0, 3)", name="region"),
    )
    analyst_image_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analyst_images.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    place: Mapped[str | None] = mapped_column(String(200))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    radius_km: Mapped[float | None] = mapped_column(Float)
    scene: Mapped[str | None] = mapped_column(String(80))
    scene_date: Mapped[date | None] = mapped_column(Date)
    # [{"footprint": [[lon, lat] x4: image corners tl, tr, br, bl], "inliers", "agreeing"}]; [] = not found
    matches: Mapped[list | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    # clock time, not the transaction start: "the newest search" must be well defined
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
