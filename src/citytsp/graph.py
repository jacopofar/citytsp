from __future__ import annotations

import itertools
from dataclasses import dataclass
from heapq import heappop, heappush

import duckdb as ddb

__all__ = [
    "Adjacency",
    "PathSegment",
    "dijkstra",
    "find_nearest_node",
    "find_nodes_within_distance",
    "get_graph",
    "get_node_coordinates",
    "get_path_segments",
    "reconstruct_path",
    "shortest_path",
]

Adjacency = dict[int, list[tuple[int, float]]]


@dataclass(frozen=True)
class PathSegment:
    """One edge of a route, with coordinates in GeoJSON (lon, lat) order."""

    from_id: int
    to_id: int
    time_s: float
    from_lon: float
    from_lat: float
    to_lon: float
    to_lat: float


def get_graph(conn: ddb.DuckDBPyConnection) -> Adjacency:
    """Load the weighted adjacency list from the ``edge`` table."""
    rows = conn.execute("SELECT from_id, to_id, time_s FROM edge").fetchall()
    edges: Adjacency = {}
    for from_id, to_id, time_s in rows:
        edges.setdefault(from_id, []).append((to_id, time_s))
    return edges


def dijkstra(
    edges: Adjacency,
    start_node: int,
    end_node: int | None = None,
) -> tuple[dict[int, float], dict[int, int]]:
    """Compute shortest path distances from ``start_node`` using Dijkstra.

    Returns ``(distances, predecessors)``. If ``end_node`` is given, the search
    stops as soon as the destination is finalized.
    """
    distances: dict[int, float] = {start_node: 0.0}
    predecessors: dict[int, int] = {}
    heap: list[tuple[float, int]] = [(0.0, start_node)]
    visited: set[int] = set()

    while heap:
        current_distance, current_node = heappop(heap)
        if current_node in visited:
            continue
        visited.add(current_node)

        if end_node is not None and current_node == end_node:
            break

        for neighbor, weight in edges.get(current_node, ()):
            new_distance = current_distance + weight
            if neighbor not in distances or new_distance < distances[neighbor]:
                distances[neighbor] = new_distance
                predecessors[neighbor] = current_node
                heappush(heap, (new_distance, neighbor))

    return distances, predecessors


def find_nodes_within_distance(
    edges: Adjacency, start_node: int, max_weight: float
) -> list[tuple[int, float]]:
    """Return nodes reachable within ``max_weight``, sorted by distance."""
    distances, _ = dijkstra(edges, start_node, end_node=None)
    reachable_nodes = [
        (node_id, distance)
        for node_id, distance in distances.items()
        if distance <= max_weight
    ]
    reachable_nodes.sort(key=lambda x: x[1])
    return reachable_nodes


def reconstruct_path(
    start_node: int, end_node: int, predecessors: dict[int, int]
) -> list[int] | None:
    """Reconstruct the node sequence from ``start_node`` to ``end_node``."""
    if end_node not in predecessors and end_node != start_node:
        return None

    path = []
    current = end_node
    while current != start_node:
        path.append(current)
        if current not in predecessors:
            return None
        current = predecessors[current]
    path.append(start_node)
    return path[::-1]


def shortest_path(
    conn: ddb.DuckDBPyConnection,
    from_id: int,
    to_id: int,
    *,
    edges: Adjacency | None = None,
) -> tuple[list[int], float] | None:
    """Return ``(path_nodes, travel_time_s)`` or ``None`` if unreachable."""
    graph_edges = edges if edges is not None else get_graph(conn)
    distances, predecessors = dijkstra(graph_edges, from_id, to_id)
    path = reconstruct_path(from_id, to_id, predecessors)
    if path is None:
        return None
    return path, distances.get(to_id, float("inf"))


def find_nearest_node(
    conn: ddb.DuckDBPyConnection, *, lon: float, lat: float
) -> int:
    """Return the graph node closest to the given WGS84 coordinate."""
    row = conn.execute(
        """
        SELECT from_id
        FROM edge
        ORDER BY ST_Distance(from_geom, ST_Point(?, ?))
        LIMIT 1
        """,
        [lon, lat],
    ).fetchone()
    if row is None:
        raise ValueError("The graph is empty")
    return int(row[0])


def get_node_coordinates(
    conn: ddb.DuckDBPyConnection, node_id: int
) -> tuple[float, float] | None:
    """Return ``(lon, lat)`` for a node, or ``None`` if it is not in the graph."""
    row = conn.execute(
        """
        SELECT ST_X(geom), ST_Y(geom)
        FROM (
            SELECT from_geom AS geom FROM edge WHERE from_id = ?
            UNION ALL
            SELECT to_geom AS geom FROM edge WHERE to_id = ?
        )
        LIMIT 1
        """,
        [node_id, node_id],
    ).fetchone()
    if row is None:
        return None
    return float(row[0]), float(row[1])


def get_path_segments(
    conn: ddb.DuckDBPyConnection, path: list[int]
) -> list[PathSegment]:
    """Fetch edge geometries for each consecutive node pair in ``path``."""
    segments: list[PathSegment] = []
    for from_node, to_node in itertools.pairwise(path):
        row = conn.execute(
            """
            SELECT
                time_s,
                ST_X(from_geom), ST_Y(from_geom),
                ST_X(to_geom), ST_Y(to_geom)
            FROM edge
            WHERE from_id = ? AND to_id = ?
            LIMIT 1
            """,
            [from_node, to_node],
        ).fetchone()
        if row is None:
            continue
        segments.append(
            PathSegment(
                from_id=from_node,
                to_id=to_node,
                time_s=float(row[0]),
                from_lon=float(row[1]),
                from_lat=float(row[2]),
                to_lon=float(row[3]),
                to_lat=float(row[4]),
            )
        )
    return segments
