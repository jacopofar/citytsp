from __future__ import annotations

from dataclasses import dataclass
from math import inf

import duckdb as ddb

from .graph import (
    Adjacency,
    dijkstra,
    get_graph,
    get_node_coordinates,
    get_path_segments,
    shortest_path,
)

__all__ = [
    "TspResult",
    "build_distance_matrix",
    "nearest_neighbor_tsp",
    "solve_tsp",
    "solve_tsp_on_nodes",
    "tour_to_geojson",
    "two_opt_improve",
]


def nearest_neighbor_tsp(
    distance_matrix: list[list[float]], start_idx: int = 0
) -> list[int]:
    """Build a tour with the nearest neighbor heuristic."""
    n = len(distance_matrix)
    unvisited = set(range(n))
    tour = [start_idx]
    unvisited.remove(start_idx)

    current = start_idx
    while unvisited:
        nearest = min(unvisited, key=lambda x: distance_matrix[current][x])
        tour.append(nearest)
        unvisited.remove(nearest)
        current = nearest

    return tour


def _tour_cost(tour: list[int], distance_matrix: list[list[float]]) -> float:
    n = len(tour)
    if n < 2:
        return 0.0
    return sum(
        distance_matrix[tour[i]][tour[(i + 1) % n]] for i in range(n)
    )


def two_opt_improve(
    tour: list[int], distance_matrix: list[list[float]]
) -> list[int]:
    """Improve a tour with 2-opt local search, keeping the first stop fixed.

    Reversing a segment can change the cost of its interior edges on directed
    graphs, so the full affected cost is accounted for (not only the two
    boundary edges).
    """
    best_tour = tour[:]
    n = len(best_tour)
    if n < 3:
        return best_tour

    current_cost = _tour_cost(best_tour, distance_matrix)
    improved = True
    while improved:
        improved = False
        # Prefix sums of forward and reverse costs of interior edges.
        forward = [0.0] * n
        backward = [0.0] * n
        for k in range(n - 1):
            forward[k + 1] = (
                forward[k]
                + distance_matrix[best_tour[k]][best_tour[k + 1]]
            )
            backward[k + 1] = (
                backward[k]
                + distance_matrix[best_tour[k + 1]][best_tour[k]]
            )

        for i in range(1, n - 1):
            for j in range(i + 1, n):
                next_node = best_tour[(j + 1) % n]
                removed = (
                    distance_matrix[best_tour[i - 1]][best_tour[i]]
                    + forward[j]
                    - forward[i]
                    + distance_matrix[best_tour[j]][next_node]
                )
                added = (
                    distance_matrix[best_tour[i - 1]][best_tour[j]]
                    + backward[j]
                    - backward[i]
                    + distance_matrix[best_tour[i]][next_node]
                )
                if current_cost - removed + added < current_cost:
                    best_tour[i : j + 1] = reversed(best_tour[i : j + 1])
                    current_cost = _tour_cost(best_tour, distance_matrix)
                    improved = True
                    break
            if improved:
                break

    return best_tour


def solve_tsp(
    distance_matrix: list[list[float]], start_idx: int = 0
) -> list[int]:
    """Solve TSP approximately using nearest neighbor plus 2-opt."""
    tour = nearest_neighbor_tsp(distance_matrix, start_idx=start_idx)
    return two_opt_improve(tour, distance_matrix)


def build_distance_matrix(
    nodes: list[int], edges: Adjacency
) -> list[list[float]]:
    """Compute all-pairs shortest travel times between ``nodes``."""
    n = len(nodes)
    distance_matrix = [[0.0 for _ in range(n)] for _ in range(n)]
    distances_from: dict[int, dict[int, float]] = {}

    for i, source in enumerate(nodes):
        if source not in distances_from:
            distances_from[source], _ = dijkstra(edges, source)
        distances = distances_from[source]
        for j, target in enumerate(nodes):
            if i != j:
                distance_matrix[i][j] = distances.get(target, inf)

    return distance_matrix


@dataclass
class TspResult:
    """Result of solving TSP over a list of graph nodes."""

    nodes: list[int]
    tour: list[int]
    total_cost: float
    distance_matrix: list[list[float]]

    @property
    def ordered_nodes(self) -> list[int]:
        return [self.nodes[i] for i in self.tour]


def solve_tsp_on_nodes(
    conn: ddb.DuckDBPyConnection,
    nodes: list[int],
    *,
    start_idx: int = 0,
    edges: Adjacency | None = None,
) -> TspResult:
    """Solve the TSP over graph nodes using shortest travel times."""
    if not nodes:
        return TspResult(nodes=[], tour=[], total_cost=0.0, distance_matrix=[])

    graph_edges = edges if edges is not None else get_graph(conn)
    distance_matrix = build_distance_matrix(nodes, graph_edges)
    tour = solve_tsp(distance_matrix, start_idx=start_idx)
    if len(tour) < 2:
        total_cost = 0.0
    else:
        total_cost = sum(
            distance_matrix[tour[i]][tour[i + 1]]
            for i in range(len(tour) - 1)
        )
        total_cost += distance_matrix[tour[-1]][tour[0]]

    return TspResult(
        nodes=list(nodes),
        tour=tour,
        total_cost=total_cost,
        distance_matrix=distance_matrix,
    )


def tour_to_geojson(
    conn: ddb.DuckDBPyConnection,
    result: TspResult,
    *,
    addresses: list[str] | None = None,
    edges: Adjacency | None = None,
) -> dict:
    """Build a GeoJSON FeatureCollection for a TSP tour.

    The collection contains Point features for the tour stops followed by
    LineString features for the road path between consecutive stops (including
    the return to the first stop). Each LineString feature has a ``time_s``
    property with the edge travel time in seconds.
    """
    if addresses is not None and len(addresses) != len(result.nodes):
        raise ValueError("addresses must have the same length as result.nodes")

    graph_edges = edges if edges is not None else get_graph(conn)
    features: list[dict] = []

    for stop_number, node_idx in enumerate(result.tour, start=1):
        node_id = result.nodes[node_idx]
        coords = get_node_coordinates(conn, node_id)
        if coords is None:
            continue
        lon, lat = coords
        properties = {"node_id": node_id, "stop": stop_number}
        if addresses is not None:
            properties["address"] = addresses[node_idx]
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": properties,
            }
        )

    n_stops = len(result.tour)
    for tour_segment in range(n_stops if n_stops > 1 else 0):
        from_idx = result.tour[tour_segment]
        to_idx = result.tour[(tour_segment + 1) % n_stops]
        from_node = result.nodes[from_idx]
        to_node = result.nodes[to_idx]
        shortest = shortest_path(
            conn, from_node, to_node, edges=graph_edges
        )
        if shortest is None:
            continue
        path, _ = shortest
        for edge_index, segment in enumerate(get_path_segments(conn, path)):
            properties = {
                "from_id": segment.from_id,
                "to_id": segment.to_id,
                "time_s": segment.time_s,
                "segment": edge_index,
                "tour_segment": tour_segment,
                "segment_from_node": from_node,
                "segment_to_node": to_node,
            }
            if addresses is not None:
                properties["from_address"] = addresses[from_idx]
                properties["to_address"] = addresses[to_idx]
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [segment.from_lon, segment.from_lat],
                            [segment.to_lon, segment.to_lat],
                        ],
                    },
                    "properties": properties,
                }
            )

    return {"type": "FeatureCollection", "features": features}
