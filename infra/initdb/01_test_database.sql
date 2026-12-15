-- Runs once, the first time the database container starts.
-- A separate database for pytest, so tests never touch your real data.
CREATE DATABASE quakes_test;
\connect quakes_test
CREATE EXTENSION IF NOT EXISTS postgis;
