\set ON_ERROR_STOP on

BEGIN;

CREATE TABLE IF NOT EXISTS public.ner_schema_migrations (
    version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.ner_schema_migrations(version) VALUES (1);

DROP VIEW public.pgr_effective_edges;
DROP VIEW public.effective_road_segments;

ALTER TABLE public.road_segments
    ALTER COLUMN slope_deg DROP NOT NULL,
    ALTER COLUMN elevation_m DROP NOT NULL,
    ALTER COLUMN risk_score TYPE double precision USING risk_score::double precision,
    ADD COLUMN terrain_coverage real NOT NULL DEFAULT 0 CHECK (terrain_coverage BETWEEN 0 AND 1),
    ADD COLUMN weather_requested_at timestamptz,
    ADD COLUMN hazard_model_sha256 text CHECK (hazard_model_sha256 ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT road_metric_geometry CHECK (
        NOT ST_IsEmpty(geom) AND ST_IsValid(geom)
        AND length_m < 'Infinity'::double precision
    ),
    ADD CONSTRAINT road_metrics_finite CHECK (
        (elevation_m IS NULL OR (elevation_m > '-Infinity'::real AND elevation_m < 'Infinity'::real))
        AND (rainfall_mm_24h IS NULL OR rainfall_mm_24h < 'Infinity'::real)
        AND (forecast_mm_24h IS NULL OR forecast_mm_24h < 'Infinity'::real)
    );

ALTER TABLE public.incidents
    ADD COLUMN routing_valid_until timestamptz,
    ADD COLUMN needs_road_review boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT incident_point_not_empty CHECK (NOT ST_IsEmpty(geom));

ALTER TABLE public.fleet_vehicles
    ADD CONSTRAINT fleet_point_not_empty CHECK (NOT ST_IsEmpty(current_geom));

-- Existing scores have no generation or model provenance.
UPDATE public.road_segments SET risk_score = NULL, weather_at = NULL,
    soil_saturation_index = NULL, forecast_mm_24h = NULL, rainfall_mm_24h = NULL;

CREATE INDEX IF NOT EXISTS incidents_active_recent_idx
    ON incidents(received_at DESC) WHERE NOT resolved;

CREATE TABLE IF NOT EXISTS orphaned_road_closures (
    physical_key text PRIMARY KEY,
    geom geometry(LineString,4326) NOT NULL CHECK (NOT ST_IsEmpty(geom)),
    detected_at timestamptz NOT NULL DEFAULT now(),
    reconciled_at timestamptz
);

CREATE TABLE IF NOT EXISTS geography_generation (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    value bigint NOT NULL DEFAULT 0 CHECK (value >= 0)
);
INSERT INTO geography_generation(singleton) VALUES(true) ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION public.bump_graph_revision() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE public.graph_revision SET revision=revision+1 WHERE singleton;
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS road_revision ON road_segments;
CREATE TRIGGER road_revision AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON road_segments
FOR EACH STATEMENT EXECUTE FUNCTION bump_graph_revision();
DROP TRIGGER IF EXISTS incident_revision ON incidents;
CREATE TRIGGER incident_revision AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON incidents
FOR EACH STATEMENT EXECUTE FUNCTION bump_graph_revision();

REVOKE ALL ON FUNCTION public.bump_graph_revision() FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.set_incident_routing_validity() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.needs_road_review THEN
        NEW.verified := false;
    END IF;
    IF NEW.resolved OR NOT NEW.verified OR NEW.physical_key IS NULL THEN
        NEW.routing_valid_until := NULL;
    ELSIF TG_OP = 'UPDATE' THEN
        NEW.routing_valid_until := transaction_timestamp() + interval '6 hours';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS incident_routing_validity ON incidents;
CREATE TRIGGER incident_routing_validity
BEFORE INSERT OR UPDATE OF verified, resolved, physical_key, needs_road_review ON incidents
FOR EACH ROW EXECUTE FUNCTION public.set_incident_routing_validity();

CREATE OR REPLACE VIEW effective_road_segments AS
SELECT r.*, d.name AS district,
       r.is_blocked OR coalesce(i.blocked,false) AS blocked,
       coalesce(i.single_lane,false) AS single_lane
FROM road_segments r LEFT JOIN districts d ON d.id=r.district_id
LEFT JOIN (
    SELECT physical_key, bool_or(passability='blocked') AS blocked,
           bool_or(passability='single_lane') AS single_lane
    FROM incidents
    WHERE NOT resolved AND verified AND NOT needs_road_review
      AND physical_key IS NOT NULL AND routing_valid_until > transaction_timestamp()
    GROUP BY physical_key
) i ON i.physical_key=r.physical_key;

CREATE OR REPLACE VIEW pgr_effective_edges AS
SELECT id, source, target,
       CASE WHEN blocked THEN -1 ELSE length_m*3.6/base_speed_kmh
            * CASE WHEN single_lane THEN 2 ELSE 1 END END AS cost,
       -1::double precision AS reverse_cost
FROM effective_road_segments;

COMMIT;
