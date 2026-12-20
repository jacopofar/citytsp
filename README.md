# CityTSP

This package does __geocoding__ and finds an approximate solution to the
Traveling Salesman Problem on a small area __by car__ (a city or a bit more)
considering maximum speeds, road surfaces and traffic lights.

It was built for a [practical case](https://github.com/jacopofar/milanotsp)
on the city of Milan, Italy, but should work pretty much everywhere.
Geocoding is done internally in Italian, English and German assuming clear
street names.
You can use an external geocoder for other languages, or open a PR.

It builds a compact road graph from an OpenStreetMap PBF extract, geocode
addresses against it, and solve approximate TSP routes over the graph.

The library is backed by DuckDB and exposes three main pieces:

- `build_database` turns a `.osm.pbf` extract into a small DuckDB file with
  `address`, `street_name` and `edge` tables.
- `geocode_address` (or `Geocoder`) resolves an address string to coordinates;
  `geocode_to_node` snaps it to the nearest graph node.
- `solve_tsp_on_nodes` computes shortest-path travel times between nodes and
  solves the TSP with nearest neighbor plus 2-opt; `tour_to_geojson` turns the
  result into a GeoJSON FeatureCollection with stop points and road paths.

Example output GeoJSON:

![Rendered output path as GeoJSON](output_example.png)

## Usage

```python
import json
from pathlib import Path

from citytsp import (
    build_database,
    connect,
    find_nearest_node,
    geocode_address,
    solve_tsp_on_nodes,
    tour_to_geojson,
)

build_database("city.osm.pbf", "city.ddb")
conn = connect("city.ddb")

addresses = [
    "Via Roma 10",
    "Corso Buenos Aires 5",
    "Piazza del Duomo",
    "Via Inesistente 999",
]

stops = []
nodes = []
failed = []

for address in addresses:
    coords = geocode_address(conn, address, language="it")
    if coords is None:
        failed.append(address)
        continue

    lon, lat = coords
    node_id = find_nearest_node(conn, lon=lon, lat=lat)
    stops.append(address)
    nodes.append(node_id)

for address in failed:
    print(f"Not found: {address}")

result = solve_tsp_on_nodes(conn, nodes)
route_geojson = tour_to_geojson(conn, result, addresses=stops)
Path("route.geojson").write_text(json.dumps(route_geojson, indent=2))

print("Route:")
for step, stop_idx in enumerate(result.tour, start=1):
    print(f"{step:2d}. {stops[stop_idx]} (node {result.nodes[stop_idx]})")

print(f"Total travel time: {result.total_cost / 60:.1f} minutes")
```

The mandatory `language` argument selects the street qualifiers: `"it"`,
`"de"` and `"en"` are supported (an unsupported value raises `ValueError`).
`geocode_address` returns `(longitude, latitude)` or `None` when no match is
found, so failed addresses can be collected and skipped.

`route_geojson` is a GeoJSON FeatureCollection ready to serialize: it contains
a Point feature for each stop plus LineString features for the road path between
consecutive stops (including the return to the first stop). Each LineString
feature has a `time_s` property with the travel duration in seconds, along with
`from_id`, `to_id`, `tour_segment`, `from_address` and `to_address`.

`result.tour` contains indices into the input node list, so the caller maps them
back to the original address names for printing. `result.total_cost` is in
seconds and includes the return to the first stop; divide by 60 for minutes.
`result.ordered_nodes` gives the node IDs directly in visit order.

Example output:

```text
Not found: Via Inesistente 999
Route:
 1. Via Roma 10 (node 123456)
 2. Corso Buenos Aires 5 (node 789012)
 3. Piazza del Duomo (node 345678)
Total travel time: 17.3 minutes
```

Node IDs and travel times depend on the OSM extract and chosen addresses.

All coordinates use GeoJSON order `(longitude, latitude)`.
