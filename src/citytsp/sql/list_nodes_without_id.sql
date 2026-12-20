create table node_no_id as
select distinct point_geom
from raw_waypoint
where node_id is null;
