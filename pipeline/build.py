"""Build neighborhood-level playground access data for Denver.

Run from the repo root:  python pipeline/build.py
Writes docs/data.geojson (neighborhoods), docs/playgrounds.geojson (points) and
docs/meta.json (build date). GitHub Pages can publish the docs folder as is.
"""
import json
import os
import time
from datetime import date
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmnx as ox
import pandas as pd
import requests
from pygris import blocks

OUT = Path(__file__).resolve().parent.parent / "docs"
CRS = "EPSG:26913"  # UTM zone 13N, meters
WALK_M = 805  # half a mile
SQ_M_PER_SQ_MI = 2_589_988
# Below this many estimated kids, playgrounds per 10,000 kids swings wildly on a
# single playground, so the per-kid measure is left blank for that neighborhood.
MIN_KIDS = 200

# If a download fails, find the current layer in the Denver Open Data Catalog
# (opendata.denvergov.org) and update the URL.
ARCGIS = "https://services1.arcgis.com/zdB7qR0BtYrg0Xpl/arcgis/rest/services"
PLAYGROUNDS = f"{ARCGIS}/ODC_PARK_PLAYGROUNDS_A/FeatureServer/91/query?where=1%3D1&outFields=*&f=geojson"
NEIGHBORHOODS = f"{ARCGIS}/ODC_ADMN_NEIGHBORHOOD_A/FeatureServer/13/query?where=1%3D1&outFields=*&f=geojson"

# ACS 5-year, table B01001: male and female under 5, male and female 5 to 9.
ACS_YEAR = 2023
ACS_VARS = ["B01001_003E", "B01001_004E", "B01001_027E", "B01001_028E"]
# The Census API now refuses requests without a key. Without CENSUS_API_KEY set,
# read the same estimates from the ACS bulk "table-based summary file" instead.
ACS_BULK = (
    f"https://www2.census.gov/programs-surveys/acs/summary_file/{ACS_YEAR}/"
    f"table-based-SF/data/5YRData/acsdt5y{ACS_YEAR}-b01001.dat"
)
CACHE = Path(__file__).resolve().parent / "cache"


def read_layer(url, tries=4):
    """Download a Denver ArcGIS layer as GeoJSON, retrying if the server sends
    back a cut-off or error response (it occasionally does)."""
    for attempt in range(tries):
        try:
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            data = r.json()
            if "features" in data:
                return gpd.GeoDataFrame.from_features(data["features"], crs=4326)
            problem = data.get("error", "no features in response")
        except (requests.RequestException, ValueError) as e:
            problem = e
        if attempt < tries - 1:
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Could not download {url}: {problem}")


def per_neighborhood(series, nb):
    return series.reindex(nb["name"]).fillna(0).to_numpy()


def kids_by_tract():
    """Kids under 10 per Denver County census tract: columns tract, kids."""
    key = os.environ.get("CENSUS_API_KEY")
    if key:
        r = requests.get(
            f"https://api.census.gov/data/{ACS_YEAR}/acs/acs5",
            params={"get": ",".join(ACS_VARS), "for": "tract:*",
                    "in": "state:08 county:031", "key": key},
            timeout=60,
        )
        r.raise_for_status()
        rows = r.json()
        acs = pd.DataFrame(rows[1:], columns=rows[0])
    else:
        path = CACHE / ACS_BULK.rsplit("/", 1)[1]
        if not path.exists():
            CACHE.mkdir(exist_ok=True)
            with requests.get(ACS_BULK, stream=True, timeout=300) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
        # Bulk-file columns are named B01001_E003 rather than B01001_003E.
        bulk = {v: f"B01001_E{v[7:10]}" for v in ACS_VARS}
        acs = pd.read_csv(path, sep="|", usecols=["GEO_ID", *bulk.values()], dtype=str)
        acs = acs[acs.GEO_ID.str.startswith("1400000US08031")].rename(
            columns={b: v for v, b in bulk.items()})
        acs["tract"] = acs.GEO_ID.str[-6:]
    acs["kids"] = acs[ACS_VARS].astype(int).clip(lower=0).sum(axis=1)
    return acs[["tract", "kids"]]


def main():
    nb = read_layer(NEIGHBORHOODS).to_crs(CRS)
    name_col = next(c for c in ("NBHD_NAME", "NBRHD_NAME", "NAME") if c in nb.columns)
    nb = nb[[name_col, "geometry"]].rename(columns={name_col: "name"})
    nb["sq_mi"] = nb.area / SQ_M_PER_SQ_MI

    # Playgrounds are polygons, and one playground can be split into several.
    # Buffer, merge, then take centroids so each cluster counts once.
    pg = read_layer(PLAYGROUNDS).to_crs(CRS)
    merged = gpd.GeoSeries([pg.geometry.buffer(30).union_all()], crs=CRS).explode(index_parts=False)
    pts = gpd.GeoDataFrame(geometry=merged.centroid, crs=CRS)

    counts = gpd.sjoin(pts, nb, predicate="within").groupby("name").size()
    nb["playgrounds"] = per_neighborhood(counts, nb)
    nb["per_sq_mi"] = nb.playgrounds / nb.sq_mi

    # Kids under 10 by census tract, spread to the tract's 2020 census blocks in
    # proportion to each block's population, so land where nobody lives (the
    # airport, parks, rail yards) gets no kids. Blocks are then split over
    # neighborhoods by overlap area.
    acs = kids_by_tract()
    bl = blocks(state="CO", county="031", year=2020, cache=True).to_crs(CRS)
    bl = bl.merge(acs, left_on="TRACTCE20", right_on="tract")
    tract_pop = bl.groupby("tract").POP20.transform("sum")
    bl["block_area"] = bl.area
    share = bl.POP20 / tract_pop.where(tract_pop > 0)
    # A tract with no 2020 residents but kids in the ACS falls back to area.
    share = share.fillna(bl.block_area / bl.groupby("tract").block_area.transform("sum"))
    bl["kids"] = bl["kids"] * share
    ov = gpd.overlay(bl[["kids", "block_area", "geometry"]], nb[["name", "geometry"]])
    ov["kids"] = ov["kids"] * ov.area / ov["block_area"]
    nb["kids"] = per_neighborhood(ov.groupby("name").kids.sum(), nb)
    nb["per10k_kids"] = nb.playgrounds / nb.kids.where(nb.kids >= MIN_KIDS) * 10_000

    # Share of street intersections within a half-mile walk of a playground.
    G = ox.project_graph(
        ox.graph_from_place("Denver, Colorado, USA", network_type="walk"), to_crs=CRS
    )
    sources = set(ox.distance.nearest_nodes(G, pts.geometry.x.values, pts.geometry.y.values))
    reached = nx.multi_source_dijkstra_path_length(G, sources, cutoff=WALK_M, weight="length")
    nodes = ox.graph_to_gdfs(G, edges=False)
    nodes = gpd.sjoin(nodes, nb[["name", "geometry"]], predicate="within")
    nodes["near"] = nodes.index.isin(reached)
    nb["walk_share"] = nodes.groupby("name").near.mean().reindex(nb["name"]).to_numpy() * 100

    cols = ["name", "playgrounds", "sq_mi", "per_sq_mi", "kids", "per10k_kids", "walk_share"]
    OUT.mkdir(exist_ok=True)
    nb[cols + ["geometry"]].round(2).to_crs(4326).to_file(OUT / "data.geojson", driver="GeoJSON")
    pts.to_crs(4326).to_file(OUT / "playgrounds.geojson", driver="GeoJSON")
    built = date.today()
    (OUT / "meta.json").write_text(json.dumps({"built": f"{built:%B} {built.day}, {built.year}"}))
    print(f"Wrote {len(nb)} neighborhoods and {len(pts)} playgrounds to {OUT}")


if __name__ == "__main__":
    main()
