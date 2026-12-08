# Denver playground map

A map of how well Denver neighborhoods are served by playgrounds, measured three ways.

I started with a simple question: which parts of Denver have the most playgrounds? The simple answer mostly tracks which neighborhoods are big or have a lot of park land. So the map shows three measures, and they rank neighborhoods differently.

1. Playgrounds per square mile.
2. Playgrounds per 10,000 kids under 10. Neighborhoods with fewer than 200 kids are not rated on this measure, because one playground among a handful of kids would put them at the top.
3. The share of street corners within a half-mile walk of a playground, measured along the street network, not in a straight line.

## What surprised me

Central Park has more playgrounds than any other neighborhood, 12, so I expected it near the top. It doesn't make the top 10 on any of the three measures: it ranks 41st of 78 per square mile, 34th of 69 rated neighborhoods per 10,000 kids, and 45th on walking access. It is one of the biggest neighborhoods, at about 9 square miles, and has the second-most kids, about 5,100, so even 12 playgrounds are spread thin, and fewer than half of its street corners are within a half-mile walk of one.

## Data

- Playground polygons and neighborhood boundaries: Denver Open Data Catalog (City and County of Denver Parks and Recreation).
- Kids under 10: American Community Survey 2019–2023 5-year estimates, table B01001, by census tract.
- Where people live inside each tract: 2020 Census block populations (TIGER/Line blocks, through pygris).
- Street network: OpenStreetMap, through OSMnx.
- Base map: OpenStreetMap's standard tiles, which need no API key.

## How it works

`pipeline/build.py` downloads the layers, merges playground polygons that sit within 30 meters of each other so one playground counts once, and takes the centroid of each. It counts playgrounds per neighborhood, spreads each tract's kids across its census blocks in proportion to each block's 2020 population, then splits blocks across neighborhoods by overlap area, and finds every street intersection within 805 meters of a playground by walking the street graph. It writes two GeoJSON files and a `meta.json` with the date the data was pulled to the `docs` folder, and `docs/index.html` draws them with Leaflet.

## Limits

- Only playgrounds maintained by Parks and Recreation are included. Denver Public Schools playgrounds and private ones are not, and for many kids they are the closest place to play.
- Kid counts are estimates. Tracts do not match neighborhood borders, so I place each tract's kids where its people lived in 2020. That assumes kids live in the same blocks as everyone else, and it misses housing built since 2020.
- The walking measure counts street corners, not people. A corner with no houses counts the same as a busy one.
- Two separate playgrounds within about 60 meters of each other are counted as one.
- Distance is along streets and paths. It does not account for hills, crossings, or whether a route feels safe.

## Run it

You need Python 3.10 or newer.

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python pipeline/build.py
cd docs && python -m http.server 8000
```

Then open http://localhost:8000. Open it through the server, not by double-clicking `index.html`: a page opened as a file can't load its data.

The first build takes about five minutes and downloads around 250 MB: the Census table (`pipeline/cache/`) and Denver's street network (`cache/`). Later builds reuse them and take about a minute and a half. Both folders are in `.gitignore`, along with `.venv`, so they stay off GitHub.

**Census API key (optional).** The Census API now refuses requests without a key, so by default the build reads the same numbers from the Census Bureau's bulk download instead. If you have a free key from https://api.census.gov/data/key_signup.html, set it and the build uses the API and skips the bulk download:

```
export CENSUS_API_KEY=your_key_here    # Windows: set CENSUS_API_KEY=your_key_here
```

## Publish

The `docs` folder is the whole site. To put it on GitHub Pages, push the repository, then go to the repository's Settings, choose Pages, set the source to "Deploy from a branch", and pick your main branch and the `/docs` folder. The map appears at `https://<your-username>.github.io/<repository-name>/` within a few minutes.

The base map uses OpenStreetMap's tile servers, which are fine for a personal project with modest traffic. If the page gets heavy use, switch the `L.tileLayer` line in `docs/index.html` to a commercial tile provider.
