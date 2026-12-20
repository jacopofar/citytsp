CREATE TABLE raw_waypoint AS
with unnest_point AS (
    select
    id,
    is_oneway,
    unnest(ST_Dump(st_points(geometry)), recursive := true)
    from street
)
select
    up.id                                   AS street_id,
    is_oneway                               AS is_oneway,
    geom                                    AS point_geom,
    path[1]                                 AS idx,
    n.id                                    AS node_id,
    coalesce(n.is_traffic_light, false)     AS has_traffic_light
from unnest_point up
LEFT JOIN node n
    ON n.geometry = up.geom;
