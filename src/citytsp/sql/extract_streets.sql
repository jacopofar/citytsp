CREATE TABLE street AS
WITH speed_map AS (
    select MAP {
                'motorway': 130, 'trunk': 110, 'primary': 90, 'secondary': 70,
                'tertiary': 50, 'unclassified': 50, 'residential': 30,
                'motorway_link': 70, 'trunk_link': 70, 'primary_link': 50,
                'secondary_link': 50, 'tertiary_link': 50, 'living_street': 20
            } as m
),
surface_cap_map AS (
    select MAP {
                'cobblestone': 30, 'unpaved': 30, 'compacted': 30,
                'dirt': 20, 'gravel': 20, 'sand': 10
            } as m
)
SELECT
    id,
    tags['name'] AS name,
    geometry,
    COALESCE(
        try_cast(string_split(tags['maxspeed'], ' ')[1] AS integer),
        least(
            surface_cap_map.m[tags['surface']],
            speed_map.m[tags['highway']]
        )
    ) AS speed_kmh,
    coalesce(tags['oneway'], 'no') in ('yes', 'true', '1') AS is_oneway,
    -- this seems unused really
    -- coalesce(tags['oneway'], 'no') in ('-1') AS is_reversed,
    coalesce(tags['bridge'], 'no') in ('yes', 'true', '1') AS is_bridge,
    tags

FROM raw, speed_map, surface_cap_map
WHERE
    kind='line'
AND tags['highway'] IN map_keys(speed_map.m);
