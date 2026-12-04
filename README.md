# Fuel Route API

[![tests](https://github.com/hamzak106-dev/fuel-route-api/actions/workflows/tests.yml/badge.svg)](https://github.com/hamzak106-dev/fuel-route-api/actions/workflows/tests.yml)

Give it two places in the US and it tells you where to buy fuel on the way,
how much to buy at each stop, and what the trip costs.

The vehicle has a 500 mile range and does 10 miles per gallon. Prices come
from the OPIS truck stop sheet in `data/`. Routing comes from
[OpenRouteService](https://openrouteservice.org/), and a planning request
makes three external calls at most. A repeat of a trip already planned makes
none.

**Live demo:** <https://fuel-route-api-bice.vercel.app>
&nbsp;·&nbsp; [Swagger](https://fuel-route-api-bice.vercel.app/api/docs/)
&nbsp;·&nbsp; [ReDoc](https://fuel-route-api-bice.vercel.app/api/redoc/)
&nbsp;·&nbsp; [Admin](https://fuel-route-api-bice.vercel.app/admin/) (`demo` / `fuelroute-demo`, read-only)

![New York to Los Angeles on the map page](docs/map.png)

```bash
curl -X POST https://fuel-route-api-bice.vercel.app/api/v1/trips/plan/ \
  -H 'Content-Type: application/json' \
  -d '{"start": "New York, NY", "finish": "Los Angeles, CA"}'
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

There are 527 tests, and CI runs them against Postgres on every push. 500 of
them are property checks on random routes: the planner's result is compared
with an exhaustive search and has to match it exactly (200 routes without a
per-stop cost, 100 routes at each of three stop costs). The API tests use a fake routing client, so no key
or network is needed.

---

## The API

### `POST /api/v1/trips/plan/`

| Field              | Type    | Notes                                                                   |
|--------------------|---------|-------------------------------------------------------------------------|
| `start`            | string  | `"Chicago, IL"` or `"41.8781,-87.6298"` (lat,lon). Coordinates skip geocoding. |
| `finish`           | string  | Same format as `start`.                                                  |
| `include_geometry` | boolean | Defaults to `true`. Set it to `false` to drop the polyline from the response. |

A real response for Chicago to Houston, with the polyline trimmed:

```json
{
  "start":  {"query": "Chicago, IL", "label": "Chicago, IL, USA", "lat": 41.87897, "lon": -87.66063},
  "finish": {"query": "Houston, TX", "label": "Houston, TX, USA", "lat": 29.784753, "lon": -95.361416},
  "route": {
    "distance_miles": 1081.6,
    "duration_hours": 17.7,
    "geometry": {"type": "LineString", "coordinates": [[-87.66063, 41.87899], [-87.66674, 41.87614], "..."]}
  },
  "fuel_stops": [
    {
      "sequence": 1, "mile": 319.2, "opis_id": 69861,
      "name": "HUCKS FOOD & FUEL #379", "address": "I-57, EXIT 53", "city": "Marion", "state": "IL",
      "lat": 37.73061, "lon": -88.93313,
      "price_per_gallon": 2.929, "gallons": 29.6, "cost": 86.7,
      "fuel_on_arrival_miles": 181.0, "off_route_miles": 1.5
    },
    {
      "sequence": 2, "mile": 796.0, "opis_id": 72594,
      "name": "Quiktrip #7900", "address": "I-30 & FM-989", "city": "Texarkana", "state": "TX",
      "lat": 33.42513, "lon": -94.04769,
      "price_per_gallon": 2.857, "gallons": 28.6, "cost": 81.71,
      "fuel_on_arrival_miles": 0.0, "off_route_miles": 2.8
    }
  ],
  "summary": {
    "total_fuel_cost": 168.41,
    "gallons_purchased": 58.2,
    "fuel_used_gallons": 108.16,
    "stop_count": 2,
    "range_miles": 500.0,
    "mpg": 10.0,
    "stop_cost_usd": 15.0,
    "assumptions": "Vehicle starts with a full tank (500 mi). ..."
  },
  "meta": {
    "external_api_calls": 3,
    "stations_considered": 187,
    "map_url": "https://fuel-route-api-bice.vercel.app/map/?start=Chicago%2C+IL&finish=Houston%2C+TX"
  }
}
```

`total_fuel_cost` is what you pay at the pumps. The car starts with a full
tank, so the first 500 miles are already paid for: `fuel_used_gallons` is
the whole trip and `gallons_purchased` is what you buy on the way.
`meta.map_url` opens the same trip on a map.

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

A Postman collection with all of these is in `postman/`. Point its `baseUrl`
variable at the live demo to try it without running anything.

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
    corridor --> planner[Fuel planner]
    planner --> view
    view -->|JSON + map_url| client
```

**1. Stations already have coordinates.** The price sheet has no lat/lon, just
an exit description and a town. Geocoding 6.7k highway exits at request time
would be slow and would burn the ORS quota. So `scripts/build_city_coords.py`
matched every town against the [GeoNames](https://www.geonames.org/) gazetteer
once, offline, and the result lives in `data/city_coords.csv`. 3,887 of 3,898
towns resolved. The loader merges the 1,413 duplicate rows in the sheet
(same OPIS ID listed more than once), keeps the lowest price, and upserts.

**2. At most three external calls.** One geocode for each free-text place and
one directions call. Coordinates skip geocoding. Both kinds of response are
cached, for 30 days and 7 days, so a repeat trip makes no external calls at
all. In the demo, a repeated New York to Los Angeles request comes back in
about 60 ms.

**3. Finding stations along the route.** Each worker keeps every station in
numpy arrays. For a route, a bounding-box mask cuts the candidates down. The
route is resampled to about one point per mile, and a single matrix product
of unit vectors on the sphere gives each candidate its nearest route point.
That yields its distance from the road and its mile marker. For a
coast-to-coast trip this takes a few milliseconds.

**4. Picking stops.** With price as the only goal, this is the textbook "gas
station problem" on a fixed path, and a greedy pass solves it exactly:

- From where you are, look one tank ahead.
- If a cheaper station is in reach, buy just enough to get to the first one
  and go there.
- If not, fill up here and go to the cheapest station in reach.

On real data that answer is right but impractical. Prices drift by fractions
of a cent, so New York to Los Angeles came out as 16 stops, some of them for
a single gallon. Each stop therefore carries a cost for driver time ($15 by
default). A dynamic program over (station, miles of fuel in the tank) then
minimises fuel cost plus stops. The cheapest way to buy up to each fuel level
is a running minimum, so each station costs O(500) operations. The same trip
becomes 6 stops for $700.38 instead of $693.22. Set `FUEL_STOP_COST_USD=0`
to get the strictly cheapest plan.

Both versions are checked against an exhaustive search in the tests.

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

ORS moved from `api.openrouteservice.org` to `api.heigit.org` in November
2026. The client uses the new host, which `ORS_BASE_URL` overrides. Swapping
providers means replacing `trips/services/ors.py`. Nothing else talks to it.

---

## Deployment

The demo runs on Vercel, with Postgres on Neon attached through Vercel's
integration, and redeploys on every push to `main`. Schema changes and price
updates are run once from a shell against Neon's direct (unpooled) URL:

```bash
DATABASE_URL="$DATABASE_URL_UNPOOLED" python manage.py migrate
DATABASE_URL="$DATABASE_URL_UNPOOLED" python manage.py load_stations
```

The functions themselves connect through Neon's pooled URL, without
persistent connections or server-side cursors, which is what pgbouncer
expects. If there's no `DATABASE_URL` at all, each instance builds a SQLite
copy of the station data in `/tmp` on cold start (`config/serverless.py`).
The data is static, so the demo works either way. Docker Compose runs the
same app with Postgres and Redis.

Vercel environment variables: `ORS_API_KEY`, `DJANGO_SECRET_KEY`,
`DJANGO_DEBUG=false`, `DATABASE_URL` (added by the Neon integration) and,
for the SQLite fallback's demo login, `DEMO_ADMIN_USER` and
`DEMO_ADMIN_PASSWORD`.

---

## Project layout

```
config/                 settings, urls, wsgi, serverless cold start
stations/               FuelStation model, Unfold admin, load_stations command
trips/
  services/
    ors.py              ORS client + caching
    station_index.py    in-memory station arrays, corridor search
    fuel_planner.py     greedy + stop-cost planners, no Django imports
    geo.py              haversine, unit vectors, polyline resampling
    trip.py             wires the pieces together
  serializers.py        request/response shapes (drive the OpenAPI schema too)
  views.py              API views + map page
  templates/trips/map.html
api/index.py            Vercel entry point
data/                   price sheet + resolved town coordinates
scripts/                one-off GeoNames matcher
tests/
postman/
```

## Configuration

| Variable                 | Default                  |                                               |
|--------------------------|--------------------------|-----------------------------------------------|
| `ORS_API_KEY`            | (none)                   | Required for planning                         |
| `ORS_BASE_URL`           | `https://api.heigit.org` |                                               |
| `ORS_PROFILE`            | `driving-car`            | `driving-hgv` for truck routing               |
| `VEHICLE_RANGE_MILES`    | `500`                    |                                               |
| `VEHICLE_MPG`            | `10`                     |                                               |
| `FUEL_STOP_COST_USD`     | `15`                     | Driver time per stop; `0` for the strictly cheapest plan |
| `STATION_CORRIDOR_MILES` | `10`                     | How far from the road a station's town can be |
| `API_RATE_LIMIT`         | `60/minute`              | Anonymous throttle, protects the ORS quota    |
| `DATABASE_URL`           | SQLite                   |                                               |
| `REDIS_URL`              | in-process               |                                               |

## Known limits

- A station's position is its town's, so `off_route_miles` is approximate and
  the short detour to reach a station isn't added to the fuel used.
- 13 stations in 11 small towns didn't match GeoNames and are skipped. The
  loader lists them.
- Plans run the tank down to empty when that's cheapest. A real driver would
  keep a reserve; adding one is a matter of shrinking the usable range.
- ORS caps one route at 6,000 km, which covers any trip within the
  contiguous US.
