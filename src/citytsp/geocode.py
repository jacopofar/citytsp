from __future__ import annotations

import json
from dataclasses import dataclass

import duckdb as ddb

from .graph import find_nearest_node

__all__ = [
    "SUPPORTED_LANGUAGES",
    "Geocoder",
    "geocode_address",
    "geocode_to_node",
]


@dataclass(frozen=True)
class _LanguageConfig:
    qualifiers: frozenset[str]
    default_qualifier: str | None


_LANGUAGES: dict[str, _LanguageConfig] = {
    "it": _LanguageConfig(
        frozenset({"via", "viale", "largo", "corso", "piazza", "piazzale"}),
        "via",
    ),
    "de": _LanguageConfig(
        frozenset(
            {
                "straße",
                "strasse",
                "str.",
                "weg",
                "allee",
                "platz",
                "gasse",
                "ring",
                "damm",
                "ufer",
                "chaussee",
                "steig",
                "pfad",
                "hof",
            }
        ),
        None,
    ),
    "en": _LanguageConfig(
        frozenset(
            {
                "street",
                "st",
                "road",
                "rd",
                "avenue",
                "ave",
                "lane",
                "ln",
                "drive",
                "dr",
                "boulevard",
                "blvd",
                "place",
                "pl",
                "square",
                "sq",
                "way",
                "court",
                "ct",
                "terrace",
                "grove",
                "close",
                "crescent",
                "parkway",
            }
        ),
        None,
    ),
}

SUPPORTED_LANGUAGES = frozenset(_LANGUAGES)


def _language_config(language: str) -> _LanguageConfig:
    try:
        return _LANGUAGES[language.lower()]
    except KeyError:
        supported = ", ".join(sorted(_LANGUAGES))
        raise ValueError(
            f"Unsupported language {language!r}; supported languages: {supported}"
        ) from None


def _parse_address(
    address: str, config: _LanguageConfig
) -> tuple[str | None, str, str | None]:
    parts = address.strip().rsplit(maxsplit=1)
    street_name = address.strip()
    house_number = None

    if len(parts) == 2 and parts[1][0].isdigit():
        street_name = parts[0]
        house_number = parts[1]
        if "-" in house_number:
            house_number = house_number.split("-")[0]

    qual = config.default_qualifier
    tokens = street_name.lower().split()
    search_tokens = tokens
    qual_candidate = tokens[0] if tokens else ""
    if qual_candidate in config.qualifiers:
        qual = qual_candidate
        search_tokens = tokens[1:]
    elif len(tokens) > 1 and tokens[-1] in config.qualifiers:
        qual = tokens[-1]
        search_tokens = tokens[:-1]
    search_name = " ".join(search_tokens)

    return qual, search_name, house_number


def _area_sql_and_params(
    filter_area_geojson: str | dict | None,
) -> tuple[str, dict]:
    if filter_area_geojson is None:
        return "", {}
    if isinstance(filter_area_geojson, dict):
        zone_gj = json.dumps(filter_area_geojson)
    else:
        zone_gj = filter_area_geojson
    return (
        " AND ST_Intersects(geometry, ST_GeomFromGeoJSON($zone_gj))",
        {"zone_gj": zone_gj},
    )


def geocode_address(
    conn: ddb.DuckDBPyConnection,
    address: str,
    filter_area_geojson: str | dict | None = None,
    *,
    language: str,
) -> tuple[float, float] | None:
    """Geocode an address string to ``(longitude, latitude)``.

    Handles street names and street + house number combinations, using fuzzy
    matching for street names. ``language`` selects the street qualifiers
    (currently ``"it"``, ``"de"`` or ``"en"``). ``filter_area_geojson``
    optionally restricts the search to a GeoJSON polygon (given as a string or
    a dict).
    """
    config = _language_config(language)
    qual, search_name, house_number = _parse_address(address, config)
    area_sql, area_params = _area_sql_and_params(filter_area_geojson)

    qualifier_sql = ""
    qualifier_params: dict = {}
    if qual is not None:
        qualifier_sql = (
            " AND LOWER(street) LIKE LOWER('%' || $qualifier || '%')"
        )
        qualifier_params = {"qualifier": qual}

    result = conn.execute(
        f"""
        SELECT ST_X(geometry), ST_Y(geometry)
        FROM address
        WHERE rapidfuzz_partial_ratio(LOWER(street), $search_name) > 90
          {qualifier_sql}
          AND (housenumber = $number OR $number IS NULL)
          {area_sql}
        ORDER BY rapidfuzz_partial_ratio(LOWER(street), $search_name) DESC
        LIMIT 1
        """,
        {
            "search_name": search_name,
            "number": house_number,
            **qualifier_params,
            **area_params,
        },
    ).fetchone()
    if result:
        return (float(result[0]), float(result[1]))

    if qual is not None:
        qualifier_sql = " AND LOWER(name) LIKE LOWER('%' || $qualifier || '%')"
    else:
        qualifier_sql = ""
    result = conn.execute(
        f"""
        SELECT ST_X(geometry), ST_Y(geometry)
        FROM street_name
        WHERE name IS NOT NULL
          AND rapidfuzz_partial_ratio(LOWER(name), $search_name) > 90
          {qualifier_sql}
          {area_sql}
        ORDER BY rapidfuzz_partial_ratio(LOWER(name), $search_name) DESC
        LIMIT 1
        """,
        {"search_name": search_name, **qualifier_params, **area_params},
    ).fetchone()
    if result:
        return (float(result[0]), float(result[1]))

    if qual is not None:
        qualifier_sql = (
            " AND LOWER(alt_name) LIKE LOWER('%' || $qualifier || '%')"
        )
    else:
        qualifier_sql = ""
    result = conn.execute(
        f"""
        SELECT ST_X(geometry), ST_Y(geometry)
        FROM street_name
        WHERE alt_name IS NOT NULL
          AND rapidfuzz_partial_ratio(LOWER(alt_name), $search_name) > 90
          {qualifier_sql}
          {area_sql}
        ORDER BY rapidfuzz_partial_ratio(LOWER(alt_name), $search_name) DESC
        LIMIT 1
        """,
        {"search_name": search_name, **qualifier_params, **area_params},
    ).fetchone()
    if result:
        return (float(result[0]), float(result[1]))
    return None


def geocode_to_node(
    conn: ddb.DuckDBPyConnection,
    address: str,
    filter_area_geojson: str | dict | None = None,
    *,
    language: str,
) -> int | None:
    """Geocode an address and snap it to the nearest node in the graph."""
    coords = geocode_address(
        conn,
        address,
        filter_area_geojson,
        language=language,
    )
    if coords is None:
        return None
    lon, lat = coords
    return find_nearest_node(conn, lon=lon, lat=lat)


class Geocoder:
    """Convenience wrapper around the geocoding functions."""

    def __init__(self, conn: ddb.DuckDBPyConnection, *, language: str) -> None:
        _language_config(language)
        self.conn = conn
        self.language = language

    def geocode(
        self, address: str, filter_area_geojson: str | dict | None = None
    ) -> tuple[float, float] | None:
        return geocode_address(
            self.conn,
            address,
            filter_area_geojson,
            language=self.language,
        )

    def geocode_node(
        self, address: str, filter_area_geojson: str | dict | None = None
    ) -> int | None:
        return geocode_to_node(
            self.conn,
            address,
            filter_area_geojson,
            language=self.language,
        )
