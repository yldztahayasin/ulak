import uuid

from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, ForeignKey, Index, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk


class Region(Base):
    """Geographic / analytical regions (UN M49 macro/sub-regions + custom analytic regions)."""

    __tablename__ = "regions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)  # e.g. "m49:150" or "custom:black_sea"
    name_tr: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id", ondelete="SET NULL"))
    geom = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True), nullable=True)


class Country(Base):
    __tablename__ = "countries"
    iso2: Mapped[str] = mapped_column(String(2), primary_key=True)
    iso3: Mapped[str | None] = mapped_column(String(3), unique=True)
    numeric_code: Mapped[str | None] = mapped_column(String(3))
    name_tr: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    aliases: Mapped[list[str] | None] = mapped_column(ARRAY(Text))  # for entity normalization
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id", ondelete="SET NULL"), index=True)
    # Country-level display point (published centroid / label point of the boundary dataset), never an event location
    centroid = mapped_column(Geometry("POINT", srid=4326), nullable=True)
    boundary = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True), nullable=True)
    geo_source: Mapped[str | None] = mapped_column(String(200))  # provenance of geometry
    profile: Mapped[dict | None] = mapped_column(JSONB)  # stats with {value, source, as_of}

    region: Mapped[Region | None] = relationship(lazy="joined")

    __table_args__ = (
        Index(
            "ix_countries_name_en_trgm", "name_en", postgresql_using="gin", postgresql_ops={"name_en": "gin_trgm_ops"}
        ),
        Index(
            "ix_countries_name_tr_trgm", "name_tr", postgresql_using="gin", postgresql_ops={"name_tr": "gin_trgm_ops"}
        ),
    )


class Organization(UUIDPk, Timestamps, Base):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(300), index=True)
    name_tr: Mapped[str | None] = mapped_column(String(300))
    acronym: Mapped[str | None] = mapped_column(String(40), index=True)
    org_type: Mapped[str | None] = mapped_column(String(40))  # government, military_branch, company, intl_org, ngo
    country_iso2: Mapped[str | None] = mapped_column(ForeignKey("countries.iso2", ondelete="SET NULL"), index=True)
    aliases: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    website: Mapped[str | None] = mapped_column(String(500))
    wikidata_id: Mapped[str | None] = mapped_column(String(20))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL")
    )

    __table_args__ = (
        Index("ix_organizations_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
    )


class GeoAdminArea(Base):
    """geoBoundaries CGAZ admin areas (ADM1 = province/state, ADM2 = district). CC BY 4.0, attribution required.
    Reference data: re-importable, not part of data packages."""

    __tablename__ = "geo_admin_areas"
    __table_args__ = (
        Index("ix_geo_admin_areas_name_prefix", "name_norm", postgresql_ops={"name_norm": "varchar_pattern_ops"}),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[int] = mapped_column(SmallInteger, index=True)  # 1 | 2
    shape_id: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    name_norm: Mapped[str] = mapped_column(String(200), index=True)
    country_iso3: Mapped[str | None] = mapped_column(String(3), index=True)
    country_iso2: Mapped[str | None] = mapped_column(String(2), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), index=True)
    geom = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True))
    # display anchor of the AREA, not an event location
    label_point = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))


class GeoPlace(Base):
    """GeoNames populated places (cities500: population >= 500 or seat of an admin area). CC BY 4.0."""

    __tablename__ = "geo_places"
    geonameid: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(200))
    country_iso2: Mapped[str | None] = mapped_column(String(2), index=True)
    feature_code: Mapped[str | None] = mapped_column(String(10))
    population: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    admin1_code: Mapped[str | None] = mapped_column(String(20))
    admin1_name: Mapped[str | None] = mapped_column(String(200))  # GeoNames admin1CodesASCII
    admin2_name: Mapped[str | None] = mapped_column(String(200))  # GeoNames admin2Codes
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))
    admin1_id: Mapped[int | None] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), index=True)
    admin2_id: Mapped[int | None] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), index=True)


class GeoPlaceName(Base):
    """Every name of a place (name, ASCII name, alternate names incl. Turkish), normalized for lookup."""

    __tablename__ = "geo_place_names"
    __table_args__ = (
        Index("ix_geo_place_names_prefix", "name_norm", postgresql_ops={"name_norm": "varchar_pattern_ops"}),
    )
    name_norm: Mapped[str] = mapped_column(String(200), primary_key=True)
    geonameid: Mapped[int] = mapped_column(
        ForeignKey("geo_places.geonameid", ondelete="CASCADE"), primary_key=True, index=True
    )


class GeoAdminAreaName(Base):
    """Other names of a province / district (CGAZ stores local names: "Sardegna"; GeoNames says "Sardinia").
    Derived: the GeoNames admin name of the places that mostly fall inside the area."""

    __tablename__ = "geo_admin_area_names"
    __table_args__ = (
        Index("ix_geo_admin_area_names_prefix", "name_norm", postgresql_ops={"name_norm": "varchar_pattern_ops"}),
    )
    name_norm: Mapped[str] = mapped_column(String(200), primary_key=True)
    area_id: Mapped[int] = mapped_column(
        ForeignKey("geo_admin_areas.id", ondelete="CASCADE"), primary_key=True, index=True
    )
