CREATE TABLE edge AS
SELECT
    p0.node_id              AS from_id,
    p1.node_id              AS to_id,
    st_distance(
        ST_Transform(p0.point_geom, 'EPSG:4326', 'EPSG:3857', true),
        ST_Transform(p1.point_geom, 'EPSG:4326', 'EPSG:3857', true)
    ) / (s.speed_kmh * 0.2778)
    +
    (case when p0.has_traffic_light then 15.0 else 0.0 end)
                            AS time_s,

    p0.point_geom           AS from_geom,
    p1.point_geom           AS to_geom

FROM raw_waypoint p0
JOIN raw_waypoint p1
    ON p0.street_id = p1.street_id
    AND (
        (p0.idx = p1.idx - 1)
        OR
        (p0.idx = p1.idx + 1 AND NOT p0.is_oneway)
    )
JOIN street s
    ON p0.street_id = s.id;
