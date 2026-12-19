import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk

user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)

role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)


class Permission(UUIDPk, Base):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(80), unique=True)  # e.g. "sources:write"
    description: Mapped[str | None] = mapped_column(Text)


class Role(UUIDPk, Timestamps, Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(50), unique=True)  # admin, analyst, reviewer, viewer
    description: Mapped[str | None] = mapped_column(Text)
    permissions: Mapped[list[Permission]] = relationship(secondary=role_permissions, lazy="selectin")


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(255), unique=True)
    full_name: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_version: Mapped[int] = mapped_column(default=0, server_default="0")  # bump to revoke refresh tokens
    roles: Mapped[list[Role]] = relationship(secondary=user_roles, lazy="selectin")


class UserPreference(Timestamps, Base):
    __tablename__ = "user_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    locale: Mapped[str] = mapped_column(String(5), default="tr", server_default="tr")
    theme: Mapped[str] = mapped_column(String(10), default="dark", server_default="dark")
    map_style: Mapped[str | None] = mapped_column(String(50))
    layout: Mapped[dict | None] = mapped_column(JSONB)  # panel sizes etc.


class SavedFilter(UUIDPk, Timestamps, Base):
    __tablename__ = "saved_filters"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    filters: Mapped[dict] = mapped_column(JSONB)
    is_subscription: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    notify_channels: Mapped[list[str] | None] = mapped_column(JSONB)  # in_app, email, webhook
    # Phase 9: events created after this instant are "new" for the subscription
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(UUIDPk, Base):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONB)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WatchZone(UUIDPk, Timestamps, Base):
    """A user's own area of interest (Phase 2 safety): a province/district or a radius around a gazetteer place.

    Personal data (where a user cares about): never exported in data packs. No free coordinates: the centre is
    always a public gazetteer place, so no home address is ever stored."""

    __tablename__ = "watch_zones"
    __table_args__ = (
        CheckConstraint(
            "(area_id IS NOT NULL AND place_id IS NULL AND radius_km IS NULL) OR "
            "(area_id IS NULL AND place_id IS NOT NULL AND radius_km BETWEEN 1 AND 200)",
            name="kind",
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    area_id: Mapped[int | None] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="CASCADE"))
    place_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("geo_places.geonameid", ondelete="CASCADE"))
    radius_km: Mapped[int | None] = mapped_column(SmallInteger)
    category_slugs: Mapped[list[str] | None] = mapped_column(JSONB)  # None = safety categories
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WatchZoneHit(Base):
    """An event already notified for a zone (dedupe across runs and late geocoding)."""

    __tablename__ = "watch_zone_hits"
    zone_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("watch_zones.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    """Append-only user/system action history. Also stores entity change history (entity_type/entity_id/diff)."""

    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str | None] = mapped_column(String(60))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    diff: Mapped[dict | None] = mapped_column(JSONB)
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
