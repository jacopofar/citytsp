CREATE TABLE node AS
SELECT
    id,
    geometry,
    coalesce(tags['highway'], 'nope') = 'traffic_signals' AS is_traffic_light
FROM raw WHERE
    kind='node';
