update raw_waypoint rw
SET node_id = -vid.rowid
from node_no_id vid
where rw.point_geom = vid.point_geom
AND node_id IS null;
