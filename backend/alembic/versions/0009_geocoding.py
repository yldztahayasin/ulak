"""geocoding: gazetteer tables (GeoNames places, geoBoundaries admin areas) + event_locations role/status/admin

Revision ID: 0009_geocoding
Revises: 0008_local_videos
"""

import geoalchemy2
import sqlalchemy as sa

from alembic import op

revision = "0009_geocoding"
down_revision = "0008_local_videos"
branch_labels = None
depends_on = None

OLD_PRECISION = ["global", "region", "country", "admin1", "city", "unknown"]
NEW_PRECISION = ["global", "region", "country", "admin1", "admin2", "city", "point", "unknown"]
PRECISION_COLUMNS = {"events": "location_precision", "event_locations": "precision"}


def _swap_precision(values: list[str]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, col in PRECISION_COLUMNS.items():
        name = f"ck_{table}_location_precision"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({col} IN ({allowed}))")


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=40)


def upgrade() -> None:
    op.create_table(
        "geo_admin_areas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("level", sa.SmallInteger(), nullable=False),
        sa.Column("shape_id", sa.String(length=80), nullable=False, unique=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("name_norm", sa.String(length=200), nullable=False),
        sa.Column("country_iso3", sa.String(length=3), nullable=True),
        sa.Column("country_iso2", sa.String(length=2), nullable=True),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=False),
            nullable=True,
        ),
        sa.Column(
            "label_point",
            geoalchemy2.types.Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=True,
        ),
    )
    op.create_index("ix_geo_admin_areas_level", "geo_admin_areas", ["level"])
    op.create_index("ix_geo_admin_areas_name_norm", "geo_admin_areas", ["name_norm"])
    op.create_index("ix_geo_admin_areas_country_iso3", "geo_admin_areas", ["country_iso3"])
    op.create_index("ix_geo_admin_areas_country_iso2", "geo_admin_areas", ["country_iso2"])
    op.create_index("idx_geo_admin_areas_geom", "geo_admin_areas", ["geom"], postgresql_using="gist")

    op.create_table(
        "geo_places",
        sa.Column("geonameid", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("country_iso2", sa.String(length=2), nullable=True),
        sa.Column("feature_code", sa.String(length=10), nullable=True),
        sa.Column("population", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("admin1_code", sa.String(length=20), nullable=True),
        sa.Column("admin1_name", sa.String(length=200), nullable=True),
        sa.Column("admin2_name", sa.String(length=200), nullable=True),
        sa.Column(
            "geom", geoalchemy2.types.Geometry(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True
        ),
        sa.Column("admin1_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), nullable=True),
        sa.Column("admin2_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_geo_places_country_iso2", "geo_places", ["country_iso2"])
    op.create_index("ix_geo_places_admin1_id", "geo_places", ["admin1_id"])
    op.create_index("ix_geo_places_admin2_id", "geo_places", ["admin2_id"])
    op.create_index("idx_geo_places_geom", "geo_places", ["geom"], postgresql_using="gist")

    op.create_table(
        "geo_place_names",
        sa.Column("name_norm", sa.String(length=200), primary_key=True),
        sa.Column(
            "geonameid",
            sa.Integer(),
            sa.ForeignKey("geo_places.geonameid", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_geo_place_names_geonameid", "geo_place_names", ["geonameid"])

    _swap_precision(NEW_PRECISION)
    op.add_column(
        "event_locations",
        sa.Column("role", _enum("location_role", "event_site", "mentioned", "reported_origin", "force_position")),
    )
    op.add_column(
        "event_locations",
        sa.Column(
            "geocode_status",
            _enum("geocode_status", "resolved", "ambiguous", "not_found", "country_only", "sublocal", "pending"),
        ),
    )
    op.add_column("event_locations", sa.Column("geocode_note", sa.Text(), nullable=True))
    op.add_column(
        "event_locations",
        sa.Column("admin1_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column(
        "event_locations",
        sa.Column("admin2_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_event_locations_geocode_status", "event_locations", ["geocode_status"])
    op.create_index("ix_event_locations_admin1_id", "event_locations", ["admin1_id"])
    op.create_index("ix_event_locations_admin2_id", "event_locations", ["admin2_id"])


def downgrade() -> None:
    for ix in ("ix_event_locations_admin2_id", "ix_event_locations_admin1_id", "ix_event_locations_geocode_status"):
        op.drop_index(ix, table_name="event_locations")
    for col in ("admin2_id", "admin1_id", "geocode_note", "geocode_status", "role"):
        op.drop_column("event_locations", col)
    op.execute("UPDATE event_locations SET precision = 'unknown', geom = NULL WHERE precision IN ('admin2', 'point')")
    op.execute("UPDATE events SET location_precision = 'unknown' WHERE location_precision IN ('admin2', 'point')")
    _swap_precision(OLD_PRECISION)
    op.drop_table("geo_place_names")
    op.drop_table("geo_places")
    op.drop_table("geo_admin_areas")
