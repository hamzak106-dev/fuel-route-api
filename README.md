# Fuel Route API

Give it two places in the US and it tells you where to buy fuel on the way,
how much to buy at each stop, and what the whole trip costs.

The vehicle has a 500 mile range and does 10 miles per gallon. Prices come
from the OPIS truck stop sheet in `data/`. Routing comes from
[OpenRouteService](https://openrouteservice.org/), and a planning request
makes three external calls at most. A repeat of a trip already planned makes
none.

```
POST /api/v1/trips/plan/
{"start": "New York, NY", "finish": "Los Angeles, CA"}
```

Built with Django 6.1, Django REST Framework, PostgreSQL and Redis.

---

## Running it

You need a free OpenRouteService key. Signing up takes a minute and doesn't
ask for a card: <https://openrouteservice.org/dev/#/signup>.

### With Docker (recommended)

```bash
cp .env.example .env          # paste your key into ORS_API_KEY
docker compose up --build
```

That starts Postgres, Redis and the app, runs migrations and loads the 6.7k
stations. Then open:

| What                | Where                                   |
|---------------------|-----------------------------------------|
| Map page            | http://localhost:8000/map/              |
| Swagger UI          | http://localhost:8000/api/docs/         |
| ReDoc               | http://localhost:8000/api/redoc/        |
| Admin (Unfold)      | http://localhost:8000/admin/            |

To use the admin: `docker compose exec web python manage.py createsuperuser`.

### Without Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export ORS_API_KEY=your-key
python manage.py migrate
python manage.py load_stations
python manage.py runserver
```

With no `DATABASE_URL` or `REDIS_URL` set, it falls back to SQLite and an
in-process cache. That's handy for a quick look, but the compose setup is the
real one.

### Tests

```bash
pytest
```

222 tests. Most of them are a property check that runs the fuel planner
against an exhaustive dynamic-programming solver on 200 random routes and
expects the same cost every time. The API tests use a fake routing client,
so no key or network is needed.

---

## The API

### `POST /api/v1/trips/plan/`

| Field              | Type    | Notes                                                                   |
|--------------------|---------|-------------------------------------------------------------------------|
| `start`            | string  | `"Chicago, IL"` or `"41.8781,-87.6298"` (lat,lon). Coordinates skip geocoding. |
| `finish`           | string  | Same format as `start`.                                                  |
| `include_geometry` | boolean | Defaults to `true`. Set it to `false` to drop the polyline from the response. |

The shape of the response, trimmed. The values are illustrative:

```json
{
  "start":  {"query": "New York, NY", "label": "New York, NY, USA", "lat": 40.71, "lon": -74.0},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA, USA", "lat": 34.05, "lon": -118.24},
  "route": {
    "distance_miles": 2789.6,
    "duration_hours": 41.3,
    "geometry": {"type": "LineString", "coordinates": [[-74.0, 40.71], "..."]}
  },
  "fuel_stops": [
    {
      "sequence": 1,
      "mile": 412.7,
      "name": "PILOT TRAVEL CENTER #1234",
      "city": "Somewhere", "state": "PA",
      "price_per_gallon": 3.159,
      "gallons": 41.3,
      "cost": 130.42,
      "fuel_on_arrival_miles": 87.3,
      "off_route_miles": 2.1
    }
  ],
  "summary": {
    "total_fuel_cost": 712.85,
    "gallons_purchased": 228.96,
    "fuel_used_gallons": 278.96,
    "stop_count": 6,
    "range_miles": 500.0,
    "mpg": 10.0,
    "assumptions": "Vehicle starts with a full tank (500 mi). ..."
  },
  "meta": {
    "external_api_calls": 3,
    "stations_considered": 412,
    "map_url": "http://localhost:8000/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA"
  }
}
```

`meta.map_url` opens the same trip on a Leaflet map. `meta.external_api_calls`
shows how many calls the request made to ORS.

Errors always come back in one shape:

```json
{"error": {"code": "location_not_found", "message": "Could not find a place in the USA matching '...'"}}
```

| Status | Code                     | When                                                      |
|--------|--------------------------|-----------------------------------------------------------|
| 400    | `invalid`                | Missing or bad fields (`error.fields` has the details)    |
| 422    | `location_not_found`     | The geocoder found nothing in the US                      |
| 422    | `route_not_found`        | No drivable route, or a point too far from any road       |
| 422    | `no_fuel_path`           | Some stretch of the route is over 500 miles with no station |
| 502    | `routing_unavailable`    | ORS is down or timed out                                  |
| 503    | `routing_not_configured` | `ORS_API_KEY` is not set                                  |

### `GET /api/v1/stations/?state=TX`

A paginated list of stations, cheapest first. It's mostly there for poking at
the data.

A Postman collection with all of these is in `postman/`.

---

## How it works

```mermaid
flowchart LR
    client([Client]) -->|start, finish| view[TripPlanView]
    view --> resolve{lat,lon given?}
    resolve -- no --> geo[ORS geocode<br/>1 call per place]
    resolve -- yes --> dir
    geo --> dir[ORS directions<br/>1 call]
    geo <-.-> redis[(Redis cache)]
    dir <-.-> redis
    dir --> corridor[Corridor search<br/>stations within 10 mi of route]
    pg[(PostgreSQL<br/>6.7k stations)] -->|loaded once per process| corridor
    corridor --> planner[Greedy fuel planner]
    planner --> view
    view -->|JSON + map_url| client
```

**1. Stations already have coordinates.** The price sheet has no lat/lon, just
an exit description and a town. Geocoding 6.7k highway exits at request time
would be slow and would burn the ORS quota. So `scripts/build_city_coords.py`
matched every town against the [GeoNames](https://www.geonames.org/) gazetteer
once, offline, and the result lives in `data/city_coords.csv`. 3,887 of 3,898
towns resolved. The loader merges the 1,400 duplicate rows in the sheet
(same OPIS ID listed twice), keeps the lower price, and upserts. The cost of
this approach is that a station sits at its town's centre, not at its exit.
The corridor tolerance absorbs that.

**2. At most three external calls.** One geocode for each free-text place and
one directions call. Coordinates skip geocoding. Both kinds of response are
cached in Redis, for 30 days and 7 days, so a repeat trip makes no external
calls at all.

**3. Finding stations along the route.** Each worker keeps every station in
numpy arrays. For a route, a bounding-box mask cuts the candidates down, then a
KD-tree over the route's vertices, built in 3D unit-sphere coordinates so
distances are true great-circle distances, gives each candidate's distance from
the road and its mile marker. A coast-to-coast route takes a few milliseconds.
PostGIS would also work, but it's a heavy dependency for 6.7k points.

**4. Picking stops.** This is the textbook "gas station problem" on a fixed
path, and a greedy pass solves it exactly:

- From where you are, look one tank ahead.
- If a cheaper station is in reach, buy just enough to get to the first one
  and go there.
- If not, fill up here and go to the cheapest station in reach.

The car starts full, and the destination counts as a station where fuel is
free, so it never buys fuel it won't use. This runs in O(n·k), where k is the
number of stations in one tank's reach. The random-instance test checks it
against a brute-force solver.

---

## Why OpenRouteService

I picked it over the alternatives for an assessment like this:

- **ORS:** geocoding and directions under one free key, 2,000 directions calls
  a day, and no billing account. It's built on OpenStreetMap.
- **Google Maps Platform:** the best data, but it needs a billing account with
  a card even for free-tier use, and it charges per request beyond the free
  allowance.
- **Public OSRM server:** no key, but no geocoding, and the demo server isn't
  meant for real traffic.
- **Mapbox:** generous, but also asks for a card and has stricter caching terms.

Swapping providers means replacing `trips/services/ors.py`. Nothing else
talks to it.

---

## Project layout

```
config/                 settings, urls
stations/               FuelStation model, Unfold admin, load_stations command
trips/
  services/
    ors.py              ORS client + caching
    station_index.py    in-memory station arrays, corridor search
    fuel_planner.py     the greedy planner, no Django imports
    geo.py              haversine, unit vectors, polyline thinning
    trip.py             wires the pieces together
  serializers.py        request/response shapes (drive the OpenAPI schema too)
  views.py              API views + map page
  templates/trips/map.html
data/                   price sheet + resolved town coordinates
scripts/                one-off GeoNames matcher
tests/
postman/
```

## Configuration

| Variable                 | Default        |                                               |
|--------------------------|----------------|-----------------------------------------------|
| `ORS_API_KEY`            | (none)         | Required for planning                         |
| `ORS_PROFILE`            | `driving-car`  | `driving-hgv` for truck routing               |
| `VEHICLE_RANGE_MILES`    | `500`          |                                               |
| `VEHICLE_MPG`            | `10`           |                                               |
| `STATION_CORRIDOR_MILES` | `10`           | How far from the road a station's town can be |
| `API_RATE_LIMIT`         | `60/minute`    | Anonymous throttle, protects the ORS quota    |
| `DATABASE_URL`           | SQLite         |                                               |
| `REDIS_URL`              | in-process     |                                               |

## Known limits

- A station's position is its town's, so `off_route_miles` is approximate and
  the short detour to reach a station isn't added to the fuel used.
- 13 stations in 11 small towns didn't match GeoNames and are skipped. The
  loader lists them.
- ORS caps one route at 6,000 km, which covers any trip within the
  contiguous US.
