from __future__ import annotations

import time
from importlib import resources
from pathlib import Path

import duckdb as ddb
from shapely import segmentize, wkb

__all__ = ["build_database", "connect"]


def _sql_text(name: str) -> str:
    return resources.files("citytsp").joinpath("sql", name).read_text()


_EXTENSION_REPOSITORIES = {
    "rapidfuzz": (
        "query_farm",
        "https://duckdb-extensions.query.farm",
    ),
}


def _ensure_extension(
    conn: ddb.DuckDBPyConnection, name: str, *, community: bool = False
) -> None:
    repository_info = _EXTENSION_REPOSITORIES.get(name)
    if repository_info is not None:
        repository, prefix = repository_info
        conn.execute("SET allow_extension_repositories = 'allowed';")
        conn.execute(
            f"CREATE EXTENSION REPOSITORY IF NOT EXISTS {repository} "
            f"WITH PREFIX '{prefix}';"
        )
        try:
            conn.execute(f"LOAD {name} FROM {repository};")
        except ddb.Error:
            conn.execute(f"INSTALL {name} FROM {repository};")
            conn.execute(f"LOAD {name} FROM {repository};")
        return

    try:
        conn.execute(f"LOAD {name};")
    except ddb.Error:
        source = " FROM community" if community else ""
        conn.execute(f"INSTALL {name}{source};")
        conn.execute(f"LOAD {name};")


def connect(
    db_path: str | Path = "data.ddb",
    *,
    reset: bool = False,
    read_only: bool = False,
) -> ddb.DuckDBPyConnection:
    """Open a citytsp DuckDB database with the required extensions loaded."""
    db_str = str(db_path)
    if db_str != ":memory:":
        path = Path(db_path)
        if path.exists() and reset:
            path.unlink()
    conn = ddb.connect(db_str, read_only=read_only)
    _ensure_extension(conn, "spatial")
    _ensure_extension(conn, "rapidfuzz", community=True)
    return conn


def _run_sql_file(
    conn: ddb.DuckDBPyConnection, name: str, *, verbose: bool = False
) -> None:
    t0 = time.time()
    conn.execute(_sql_text(name))
    if verbose:
        print(f"{name} took {time.time() - t0:.2f}s")


def _segmentize_streets(
    conn: ddb.DuckDBPyConnection,
    max_segment_length: float,
    *,
    verbose: bool = False,
) -> None:
    t0 = time.time()
    streets = conn.execute(
        "SELECT id, ST_AsWKB(geometry) AS geom_wkb FROM street"
    ).fetchall()
    if verbose:
        print(f"Segmentizing {len(streets)} street geometries...")

    updated = 0
    for street_id, geom_wkb_bytes in streets:
        geom = wkb.loads(bytes(geom_wkb_bytes))
        segmentized_geom = segmentize(geom, max_segment_length=max_segment_length)
        if segmentized_geom != geom:
            conn.execute(
                "UPDATE street SET geometry = ST_GeomFromWKB(?) WHERE id = ?",
                [segmentized_geom.wkb, street_id],
            )
            updated += 1

    if verbose:
        print(
            f"Re-segmentized {updated} streets in {time.time() - t0:.2f}s"
        )


def _build_into_connection(
    conn: ddb.DuckDBPyConnection,
    pbf_path: Path,
    max_segment_length: float,
    *,
    verbose: bool = False,
) -> None:
    _ensure_extension(conn, "osmium", community=True)

    conn.execute(
        """
        CREATE TABLE raw AS
        SELECT id, kind, type, tags, geometry, refs, ref_roles, ref_types
        FROM osmium_read(?)
        """,
        [str(pbf_path)],
    )
    _run_sql_file(conn, "extract_streets.sql", verbose=verbose)
    _segmentize_streets(conn, max_segment_length, verbose=verbose)

    for name in (
        "extract_nodes.sql",
        "extract_raw_waypoints.sql",
        "list_nodes_without_id.sql",
        "assign_fake_node_id.sql",
    ):
        _run_sql_file(conn, name, verbose=verbose)
    conn.execute("DROP TABLE node_no_id;")

    _run_sql_file(conn, "extract_edges.sql", verbose=verbose)
    _run_sql_file(conn, "extract_geocoding.sql", verbose=verbose)

    # Keep only the compact geocoding tables and the routing graph.
    for table in ("raw", "node", "raw_waypoint", "street"):
        conn.execute(f"DROP TABLE {table}")
    conn.commit()


def build_database(
    pbf_file: str | Path,
    db_name: str | Path = "data.ddb",
    *,
    max_segment_length: float = 0.0005,
    verbose: bool = False,
) -> Path:
    """Build a compact DuckDB database from an OSM PBF extract.

    The resulting database contains only the ``address`` and ``street_name``
    tables used for geocoding and the ``edge`` table with the routing graph.
    Any existing file at ``db_name`` is replaced.
    """
    if str(db_name) == ":memory:":
        raise ValueError("build_database requires a file path, not :memory:")
    pbf_path = Path(pbf_file).resolve()
    db_path = Path(db_name)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    work_path = db_path.with_name(db_path.name + ".work")
    if work_path.exists():
        work_path.unlink()

    conn = ddb.connect(str(work_path))
    try:
        _ensure_extension(conn, "spatial")
        _ensure_extension(conn, "rapidfuzz", community=True)
        _build_into_connection(
            conn, pbf_path, max_segment_length, verbose=verbose
        )
        conn.execute("CHECKPOINT;")

        if db_path.exists():
            db_path.unlink()
        target = str(db_path.resolve()).replace("'", "''")
        conn.execute(f"ATTACH '{target}' AS final_db;")
        for table in ("address", "street_name", "edge"):
            conn.execute(f"CREATE TABLE final_db.{table} AS SELECT * FROM {table};")
        conn.execute("DETACH final_db;")
    finally:
        conn.close()
        if work_path.exists():
            work_path.unlink()

    return db_path
