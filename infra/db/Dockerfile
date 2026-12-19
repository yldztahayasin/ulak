# pgvector official image (Debian bookworm) + PostGIS 3 from the PGDG apt repo.
# (postgis/postgis:16-* images are bullseye-based; the bullseye PGDG repo is archived.)
FROM pgvector/pgvector:pg16

RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16-postgis-3 postgresql-16-postgis-3-scripts \
 && rm -rf /var/lib/apt/lists/*

COPY init/ /docker-entrypoint-initdb.d/
