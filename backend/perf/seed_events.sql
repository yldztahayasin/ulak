-- Synthetic load data for performance measurement ONLY. Run against a separate database
-- (stratos_perf), never the live one. Every row is data_origin='demo' (CLAUDE.md: demo data is
-- labelled and excluded from the API by default); benchmarks pass include_demo=true.
-- psql -v n=100000 -f seed_events.sql
\if :{?n}
\else
  \set n 100000
\endif
INSERT INTO events (id, title, title_en, summary_en, category_id, published_at, event_date,
                    verification_status, review_status, data_origin, location_precision,
                    source_count, independent_source_count, status)
SELECT gen_random_uuid(),
       'Synthetic perf event ' || g || ' defence agreement exercise nato missile',
       'Synthetic perf event ' || g,
       'Synthetic summary for load testing only ' || g,
       (SELECT id FROM categories ORDER BY id OFFSET (g % 15) LIMIT 1),
       now() - (random() * interval '730 days'),
       (now() - (random() * interval '730 days'))::date,
       (ARRAY['unverified','single_source','multiple_sources','primary_source_supported','human_reviewed'])[1 + g % 5],
       (ARRAY['pending','approved','rejected'])[1 + g % 3],
       'demo', 'country', 1 + g % 4, 1 + g % 3, 'unknown'
FROM generate_series(1, :n) g;

WITH iso AS (SELECT array_agg(iso2 ORDER BY iso2) a FROM countries)
INSERT INTO event_countries (event_id, country_iso2)
SELECT e.id, (SELECT a[1 + (abs(hashtext(e.id::text)) % array_length(a, 1))] FROM iso)
FROM events e WHERE e.data_origin = 'demo'
ON CONFLICT DO NOTHING;

WITH iso AS (SELECT array_agg(iso2 ORDER BY iso2) a FROM countries)
INSERT INTO event_countries (event_id, country_iso2)
SELECT e.id, (SELECT a[1 + (abs(hashtext(e.id::text || 'x')) % array_length(a, 1))] FROM iso)
FROM events e WHERE e.data_origin = 'demo' AND random() < 0.5
ON CONFLICT DO NOTHING;

ANALYZE;
