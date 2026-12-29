-- Converts the PostGIS columns of a WebODM 3.x database to GeoJSON (jsonb), as WebODM 4.x expects.
-- Only needed with an external PostgreSQL: the webodm_db container does this by itself
-- (same logic as drop_postgis in db-upgrade-9-to-18). One-way: run it on a copy of the database.
-- Usage: psql -v ON_ERROR_STOP=1 -1 -d <copy> -f convert-postgis-columns.sql
DO $$
DECLARE
	c record;
	i record;
BEGIN
	FOR c IN
		SELECT n.nspname, t.relname, a.attname, ty.typname
		FROM pg_attribute a
		JOIN pg_class t ON t.oid = a.attrelid
		JOIN pg_namespace n ON n.oid = t.relnamespace
		JOIN pg_type ty ON ty.oid = a.atttypid
		WHERE t.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
		  AND ty.typname IN ('geometry', 'geography', 'raster')
		  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
	LOOP
		FOR i IN
			SELECT ic.relname AS idx
			FROM pg_index x
			JOIN pg_class ic ON ic.oid = x.indexrelid
			JOIN pg_class tc ON tc.oid = x.indrelid
			JOIN pg_namespace n ON n.oid = tc.relnamespace
			JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = ANY(x.indkey)
			WHERE n.nspname = c.nspname AND tc.relname = c.relname AND a.attname = c.attname
		LOOP
			EXECUTE format('DROP INDEX %I.%I', c.nspname, i.idx);
		END LOOP;

		RAISE NOTICE 'Converting %.%.% (%)', c.nspname, c.relname, c.attname, c.typname;
		IF c.typname = 'raster' THEN
			EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I TYPE text USING NULL', c.nspname, c.relname, c.attname);
		ELSE
			EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I TYPE jsonb USING ST_AsGeoJSON(%I)::jsonb', c.nspname, c.relname, c.attname, c.attname);
		END IF;
	END LOOP;
END
$$;
DROP EXTENSION IF EXISTS postgis_raster;
DROP EXTENSION IF EXISTS postgis;
