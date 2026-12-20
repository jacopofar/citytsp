import unittest
from math import isinf

import duckdb as ddb
from citytsp import (
    TspResult,
    build_distance_matrix,
    connect,
    dijkstra,
    geocode_address,
    geocode_to_node,
    reconstruct_path,
    solve_tsp,
    solve_tsp_on_nodes,
    tour_to_geojson,
    two_opt_improve,
)


class TspTests(unittest.TestCase):
    def test_nearest_neighbor_and_two_opt_keep_start(self):
        matrix = [
            [0.0, 1.0, 5.0, 6.0],
            [1.0, 0.0, 2.0, 8.0],
            [5.0, 2.0, 0.0, 1.0],
            [6.0, 8.0, 1.0, 0.0],
        ]
        tour = solve_tsp(matrix, start_idx=0)
        self.assertEqual(tour[0], 0)
        self.assertEqual(set(tour), {0, 1, 2, 3})

    def test_distance_matrix_handles_unreachable_nodes(self):
        edges = {1: [(2, 3.0)], 2: []}
        matrix = build_distance_matrix([1, 2, 3], edges)
        self.assertEqual(matrix[0][1], 3.0)
        self.assertTrue(isinf(matrix[0][2]))

    def test_solve_tsp_on_nodes_uses_graph(self):
        edges = {1: [(2, 2.0), (3, 9.0)], 2: [(3, 1.0)], 3: [(1, 1.0)]}
        result = solve_tsp_on_nodes(
            ddb.connect(), [1, 2, 3], edges=edges, start_idx=0
        )
        self.assertEqual(result.tour[0], 0)
        self.assertEqual(set(result.tour), {0, 1, 2})
        self.assertEqual(result.total_cost, 4.0)

    def test_two_opt_handles_asymmetric_matrix(self):
        matrix = [
            [0.0, 1.0, 9.0, 2.0, 9.0],
            [9.0, 0.0, 1.0, 8.0, 9.0],
            [9.0, 9.0, 0.0, 1.0, 8.0],
            [8.0, 9.0, 9.0, 0.0, 1.0],
            [1.0, 8.0, 9.0, 9.0, 0.0],
        ]
        tour = [0, 1, 2, 3, 4]
        before = sum(matrix[tour[i]][tour[(i + 1) % 5]] for i in range(5))
        result = two_opt_improve(tour, matrix)
        after = sum(matrix[result[i]][result[(i + 1) % 5]] for i in range(5))
        self.assertEqual(result[0], 0)
        self.assertEqual(set(result), set(tour))
        self.assertLessEqual(after, before)

    def test_tour_to_geojson_includes_points_and_paths(self):
        conn = connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute(
            """
            CREATE TABLE edge (
                from_id BIGINT, to_id BIGINT, time_s DOUBLE,
                from_geom GEOMETRY, to_geom GEOMETRY
            )
            """
        )
        conn.execute(
            """
            INSERT INTO edge VALUES
                (1, 2, 1.5, ST_Point(9.0, 45.0), ST_Point(9.1, 45.1)),
                (2, 1, 2.5, ST_Point(9.1, 45.1), ST_Point(9.0, 45.0))
            """
        )
        result = TspResult(
            nodes=[1, 2],
            tour=[0, 1],
            total_cost=4.0,
            distance_matrix=[[0.0, 1.5], [2.5, 0.0]],
        )
        geojson = tour_to_geojson(conn, result, addresses=["A", "B"])
        points = [
            f for f in geojson["features"] if f["geometry"]["type"] == "Point"
        ]
        lines = [
            f
            for f in geojson["features"]
            if f["geometry"]["type"] == "LineString"
        ]
        self.assertEqual(len(points), 2)
        self.assertEqual(
            [p["properties"]["address"] for p in points], ["A", "B"]
        )
        self.assertEqual(points[0]["geometry"]["coordinates"], [9.0, 45.0])
        self.assertEqual(len(lines), 2)
        self.assertEqual(
            [line["properties"]["time_s"] for line in lines], [1.5, 2.5]
        )
        self.assertEqual(lines[0]["properties"]["from_address"], "A")
        self.assertEqual(lines[0]["properties"]["to_address"], "B")


class GraphTests(unittest.TestCase):
    def test_shortest_path(self):
        edges = {1: [(2, 5.0), (3, 1.0)], 3: [(2, 1.0)], 2: []}
        distances, predecessors = dijkstra(edges, 1, 2)
        self.assertEqual(distances[2], 2.0)
        self.assertEqual(reconstruct_path(1, 2, predecessors), [1, 3, 2])


class GeocodeTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        self.conn.execute(
            "CREATE TABLE address (street VARCHAR, housenumber VARCHAR, geometry GEOMETRY)"
        )
        self.conn.execute(
            "CREATE TABLE street_name (name VARCHAR, alt_name VARCHAR, geometry GEOMETRY)"
        )
        self.conn.execute(
            """
            INSERT INTO address VALUES
                ('Via Roma', '10', ST_Point(9.0, 45.0)),
                ('Via Roma', '99', ST_Point(9.1, 45.1)),
                ('Hauptstraße', '10', ST_Point(9.4, 45.4))
            """
        )
        self.conn.execute(
            """
            INSERT INTO street_name VALUES
                ('Corso Buenos Aires', NULL, ST_Point(9.2, 45.2)),
                (NULL, 'Piazza XXV Aprile', ST_Point(9.3, 45.3)),
                ('Berliner Straße', NULL, ST_Point(9.5, 45.5)),
                ('Baker Street', NULL, ST_Point(9.6, 45.6)),
                ('Abbey Road', NULL, ST_Point(9.7, 45.7))
            """
        )

    def tearDown(self):
        self.conn.close()

    def test_geocode_address_with_housenumber(self):
        self.assertEqual(
            geocode_address(self.conn, "Via Roma 10", language="it"),
            (9.0, 45.0),
        )

    def test_geocode_falls_back_to_street_name(self):
        self.assertEqual(
            geocode_address(self.conn, "Corso Buenos Aires", language="it"),
            (9.2, 45.2),
        )

    def test_geocode_uses_alt_name(self):
        self.assertEqual(
            geocode_address(self.conn, "Piazza XXV Aprile", language="it"),
            (9.3, 45.3),
        )

    def test_geocode_uses_default_qualifier(self):
        self.assertEqual(
            geocode_address(self.conn, "Roma 10", language="it"),
            (9.0, 45.0),
        )

    def test_geocode_german(self):
        self.assertEqual(
            geocode_address(self.conn, "Hauptstraße 10", language="de"),
            (9.4, 45.4),
        )
        self.assertEqual(
            geocode_address(self.conn, "Berliner Straße", language="de"),
            (9.5, 45.5),
        )

    def test_geocode_english(self):
        self.assertEqual(
            geocode_address(self.conn, "Baker Street 10", language="en"),
            (9.6, 45.6),
        )
        self.assertEqual(
            geocode_address(self.conn, "Abbey Road", language="en"),
            (9.7, 45.7),
        )

    def test_geocode_rejects_unsupported_language(self):
        with self.assertRaises(ValueError):
            geocode_address(self.conn, "Via Roma 10", language="fr")

    def test_geocode_respects_area_filter(self):
        area = {
            "type": "Polygon",
            "coordinates": [[[8.0, 44.0], [10.0, 44.0], [10.0, 46.0], [8.0, 46.0], [8.0, 44.0]]],
        }
        self.assertEqual(
            geocode_address(self.conn, "Via Roma 10", area, language="it"),
            (9.0, 45.0),
        )

        other_area = {
            "type": "Polygon",
            "coordinates": [[[10.0, 44.0], [11.0, 44.0], [11.0, 46.0], [10.0, 46.0], [10.0, 44.0]]],
        }
        self.assertIsNone(
            geocode_address(self.conn, "Via Roma 10", other_area, language="it")
        )

    def test_geocode_to_node(self):
        self.conn.execute(
            "CREATE TABLE edge (from_id BIGINT, to_id BIGINT, time_s DOUBLE, from_geom GEOMETRY, to_geom GEOMETRY)"
        )
        self.conn.execute(
            "INSERT INTO edge VALUES (7, 8, 1.0, ST_Point(9.0, 45.0), ST_Point(9.1, 45.1))"
        )
        self.assertEqual(
            geocode_to_node(self.conn, "Via Roma 10", language="it"), 7
        )
        self.assertIsNone(
            geocode_to_node(
                self.conn, "Nonexistent Street 1", language="it"
            )
        )


if __name__ == "__main__":
    unittest.main()
