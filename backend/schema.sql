BEGIN;

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgrouting;

CREATE TABLE IF NOT EXISTS districts (
    id text PRIMARY KEY, name text NOT NULL,
    geom geometry(MultiPolygon,4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS districts_geom ON districts USING gist(geom);

CREATE TABLE IF NOT EXISTS road_segments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    osm_id bigint[] NOT NULL, source bigint NOT NULL, target bigint NOT NULL,
    edge_key integer NOT NULL, physical_key text NOT NULL,
    name text, highway_type text NOT NULL, highway_ref text,
    district_id text REFERENCES districts(id),
    geom geometry(LineString,4326) NOT NULL
        CHECK (NOT ST_IsEmpty(geom) AND ST_IsValid(geom)),
    length_m double precision NOT NULL CHECK(length_m > 0 AND length_m < 'Infinity'::double precision),
    slope_deg real CHECK(slope_deg BETWEEN 0 AND 90),
    elevation_m real CHECK(elevation_m > '-Infinity'::real AND elevation_m < 'Infinity'::real),
    terrain_coverage real NOT NULL DEFAULT 0 CHECK(terrain_coverage BETWEEN 0 AND 1),
    base_speed_kmh real NOT NULL CHECK(base_speed_kmh > 0 AND base_speed_kmh <= 130),
    rainfall_mm_24h real CHECK(rainfall_mm_24h >= 0 AND rainfall_mm_24h < 'Infinity'::real),
    forecast_mm_24h real CHECK(forecast_mm_24h >= 0 AND forecast_mm_24h < 'Infinity'::real),
    soil_saturation_index real CHECK(soil_saturation_index BETWEEN 0 AND 1),
    risk_score double precision CHECK(risk_score BETWEEN 0 AND 1),
    weather_requested_at timestamptz,
    hazard_model_sha256 text CHECK(hazard_model_sha256 ~ '^[0-9a-f]{64}$'),
    weather_at timestamptz, is_blocked boolean NOT NULL DEFAULT false,
    UNIQUE(source,target,edge_key)
);
CREATE INDEX IF NOT EXISTS road_geom ON road_segments USING gist(geom);
CREATE INDEX IF NOT EXISTS road_geography ON road_segments USING gist((geom::geography));
CREATE INDEX IF NOT EXISTS road_physical ON road_segments(physical_key);

CREATE TABLE IF NOT EXISTS incidents (
    id uuid PRIMARY KEY,
    geom geometry(Point,4326) NOT NULL CHECK (NOT ST_IsEmpty(geom)),
    physical_key text,
    incident_type text NOT NULL CHECK(incident_type IN
      ('landslide','flash_flood','road_washout','road_subsidence')),
    severity smallint NOT NULL CHECK(severity BETWEEN 1 AND 5),
    passability text NOT NULL CHECK(passability IN ('blocked','single_lane')),
    reported_at timestamptz NOT NULL, received_at timestamptz NOT NULL DEFAULT now(),
    verified boolean NOT NULL DEFAULT false,
    resolved boolean NOT NULL DEFAULT false,
    routing_valid_until timestamptz,
    needs_road_review boolean NOT NULL DEFAULT false,
    photo bytea, payload_hash text NOT NULL
);
CREATE INDEX IF NOT EXISTS incident_geom ON incidents USING gist(geom);
CREATE INDEX IF NOT EXISTS incident_active ON incidents(physical_key) WHERE NOT resolved;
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

CREATE TABLE IF NOT EXISTS fleet_vehicles (
    id uuid PRIMARY KEY, vehicle_code text NOT NULL UNIQUE,
    cargo_type text NOT NULL CHECK(cargo_type IN ('Medical','Fuel','Food Grains')),
    current_geom geometry(Point,4326) NOT NULL CHECK (NOT ST_IsEmpty(current_geom)),
    status text NOT NULL CHECK(status IN ('moving','rerouting','waiting')),
    assigned_route jsonb NOT NULL, updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS graph_revision (
    singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
    revision bigint NOT NULL DEFAULT 0
);
INSERT INTO graph_revision(singleton) VALUES(true) ON CONFLICT DO NOTHING;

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
