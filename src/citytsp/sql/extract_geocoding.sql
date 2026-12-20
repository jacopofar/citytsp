CREATE TABLE address AS
SELECT
    tags['addr:street']     AS street,
    tags['addr:housenumber'] AS housenumber,
    ST_Centroid(geometry)   AS geometry
FROM raw
WHERE tags['addr:street'] IS NOT NULL;

CREATE TABLE street_name AS
SELECT
    tags['name']            AS name,
    tags['alt_name']        AS alt_name,
    ST_Centroid(geometry)   AS geometry
FROM raw
WHERE tags['highway'] IS NOT NULL
  AND (tags['name'] IS NOT NULL OR tags['alt_name'] IS NOT NULL);
