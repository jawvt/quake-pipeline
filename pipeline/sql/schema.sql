-- The table the dashboard and QGIS read. Safe to run on every load: nothing is
-- created twice. Works the same on local PostGIS and on Neon.
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS quake_buffers (
    id           text PRIMARY KEY,              -- USGS event id, e.g. nc75478421
    ids          text,                          -- every id USGS links to this event
    mag          double precision,
    mag_type     text,
    place        text,
    time         timestamptz NOT NULL,          -- when the quake happened
    updated      timestamptz NOT NULL,          -- when USGS last revised it
    status       text,                          -- automatic or reviewed
    net          text,
    url          text,
    buffer_m     double precision NOT NULL,
    area_km2     double precision NOT NULL,
    geom         geometry(Polygon, 3310) NOT NULL,
    first_seen   timestamptz NOT NULL DEFAULT now(),  -- first run that loaded it
    last_changed timestamptz NOT NULL DEFAULT now()   -- last run that changed it
);

CREATE INDEX IF NOT EXISTS quake_buffers_geom_gix ON quake_buffers USING gist (geom);
