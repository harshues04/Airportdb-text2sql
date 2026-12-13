# airportdb schema notes

Plain-English guide to the airportdb sample database (MySQL 26.10, `localhost:3306`). Generated
artifacts in this folder:

- `ddl.sql`: exact `CREATE TABLE` statements
- `schema.json`: columns, keys, row counts, value statistics, sample rows
- `prompt_schema.txt`: compact schema used in every model prompt

All three are produced by `scripts/01_extract_schema.py`. This file is written by hand.

## Big picture

airportdb is a synthetic airline/airport database, originally German. It has **airports**,
**airlines**, **airplanes**, a recurring **flight schedule**, about 460K concrete **flights**
(summer 2015 only), about 36K **passengers** with ~54M **bookings**, 1,000 **employees** and
10 years of **weather** readings.

```
airline ──base_airport──► airport ◄──1:1── airport_geo
   ▲                        ▲  ▲
   │                  from/to  from/to
   │                        │  │
airplane ◄── flight ────────┘  flightschedule
   │           │ flightno ────────►┘
   ▼           ▼
airplane_type  booking ──► passenger ◄──1:1── passengerdetails

employee, weatherdata: standalone (no relationships)
```

## Row counts

| Table | Rows | Notes |
|---|---|---|
| booking | ~54,200,000 | estimate: exact COUNT(*) exceeds the 10 s timeout |
| weatherdata | 4,626,432 | |
| flight | 462,553 | |
| passenger | 36,095 | |
| passengerdetails | 36,095 | exactly one row per passenger |
| flightschedule | 9,881 | |
| airport | 9,854 | |
| airport_geo | 9,854 | exactly one row per airport |
| airplane | 5,583 | |
| employee | 1,000 | |
| airplane_type | 342 | only 13 types are used by airplanes |
| airline | 113 | |
| airport_reachable | **0** | empty: excluded from prompts and dataset |
| flight_log | **0** | empty: excluded from prompts and dataset |

## Tables and columns

### airline: the 113 airlines
| Column | Meaning |
|---|---|
| airline_id | primary key |
| iata | 2-letter airline code (e.g. `AF`), unique |
| airlinename | name, cut off at 30 characters. Names are synthetic: "<Country> Airlines" (e.g. "Albania Airlines"; "American Samoa Airli" is truncated) |
| base_airport | home airport → `airport.airport_id` |

### airport: 9,854 airports and airfields
| Column | Meaning |
|---|---|
| airport_id | primary key (values go up to 13,597; IDs have gaps) |
| iata | 3-letter passenger code (e.g. `FRA`, `JFK`). **NULL for 4,241 airports** (small airfields) |
| icao | 4-letter ICAO code, unique, never NULL |
| name | airport name in upper case (e.g. `KENNEDY INTL`, `FRANKFURT/ MAIN`) |

### airport_geo: location of each airport (1:1 with airport)
| Column | Meaning |
|---|---|
| airport_id | primary key and foreign key → `airport` |
| name | same as `airport.name` (verified identical for every row) |
| city | city, upper case (e.g. `NEW YORK`) |
| country | country, upper case (e.g. `GERMANY`, `UNITED STATES`); 236 countries |
| latitude, longitude | decimal degrees |
| geolocation | spatial POINT of the same coordinates (not used in prompts) |

### airplane_type: aircraft models
| Column | Meaning |
|---|---|
| type_id | primary key |
| identifier | model name (e.g. `Boeing 747`, `Airbus A380`, `Airbus-A320-Familie`) |
| description | long German Wikipedia-style text; not useful for questions |

Only 13 of the 342 types are used by real airplanes: A380, A330, A320 family, Boeing 737/747/767/777,
Fokker 70/100, DC-9, DC-10, Bombardier Q Series, Embraer ERJ-145 family.

### airplane: the 5,583 aircraft
| Column | Meaning |
|---|---|
| airplane_id | primary key |
| capacity | number of seats (12 distinct values, 50–644) |
| type_id | aircraft model → `airplane_type` |
| airline_id | owning airline → `airline`. **Not declared as a foreign key, but every value matches**, and it always equals the airline of the flights it operates |

### flightschedule: recurring timetable (one row per flight number)
| Column | Meaning |
|---|---|
| flightno | flight number, primary key (e.g. `AF1078`; the prefix is the airline IATA code) |
| from, to | origin and destination → `airport`. **Reserved words: always write `` `from` `` / `` `to` ``** |
| departure, arrival | scheduled local times of day (TIME). Arrival can be earlier than departure (overnight) |
| airline_id | operating airline → `airline` |
| monday … sunday | 1 if the flight operates on that weekday, else 0 |

### flight: 462,553 concrete flights, 2015-06-01 to 2015-09-01
| Column | Meaning |
|---|---|
| flight_id | primary key (values up to 758,657; IDs have gaps) |
| flightno | flight number → `flightschedule` (route always matches the schedule) |
| from, to | origin / destination airport → `airport` (backticks required) |
| departure, arrival | DATETIME of this specific flight |
| airline_id | → `airline` |
| airplane_id | aircraft used → `airplane` |

6,158 airports have at least one departing flight.

### booking: ~54 million seat bookings
| Column | Meaning |
|---|---|
| booking_id | primary key |
| flight_id | → `flight` (indexed) |
| seat | seat label such as `25F`; can be NULL |
| passenger_id | → `passenger` (indexed) |
| price | ticket price, 1.00–501.00 (average about 250 in a sample) |

**Performance:** filtering by `flight_id` or `passenger_id` is fast (<0.3 s). Aggregating over all
bookings (e.g. revenue per airline) takes several seconds and can hit the 10 s timeout.
Dataset questions about bookings must narrow to specific flights, passengers, routes or dates.

### passenger: 36,095 passengers
| Column | Meaning |
|---|---|
| passenger_id | primary key |
| passportno | passport number, unique (e.g. `P103014`) |
| firstname, lastname | names (taken from celebrity names, e.g. "Buzz Aldrin") |

### passengerdetails: personal details (1:1 with passenger)
| Column | Meaning |
|---|---|
| passenger_id | primary key and foreign key → `passenger` |
| birthdate | 1930-01-02 to 1992-12-20 |
| sex | **`m` or `w`** (w = weiblich = female) |
| street, city, zip | address (mostly Austrian/German place names) |
| country | country in title case (e.g. `Korea`, `United States`); **different casing from `airport_geo.country`** |
| emailaddress, telephoneno | contact details (fictional) |

### employee: 1,000 airport employees
| Column | Meaning |
|---|---|
| employee_id | primary key |
| firstname, lastname, birthdate | person (birthdates 1930–1991) |
| sex | **`m` or `f`** (note: passengers use `w` for female) |
| street, city, zip, country | address |
| emailaddress, telephoneno | contact details (fictional) |
| salary | 1,000.86–2,998.88 |
| department | German names: `Marketing`, `Buchhaltung` (accounting), `Management`, `Logistik` (logistics), `Flugfeld` (airfield / ground operations); roughly 200 employees each |
| username, password | login data (password is an MD5 hash). **Excluded from prompts, statistics and the dataset** |

### weatherdata: weather readings 2005-01-01 to 2015-12-30
| Column | Meaning |
|---|---|
| log_date, time, station | composite primary key; readings every 5 minutes |
| station | weather station 1–4. **Not linked to any airport.** The four stations report almost identical values |
| temp | temperature, °C (2015 range: −16.0 to 23.2) |
| humidity | relative humidity, % |
| airpressure | air pressure, hPa |
| wind | wind speed |
| weather | German condition: `Regen` (rain), `Schneefall` (snow), `Nebel` (fog), `Gewitter` (thunderstorm) and combinations such as `Nebel-Regen-Gewitter`. **Often NULL** (no notable weather) |
| winddirection | degrees |

## Traps for SQL generation

1. `from` and `to` are reserved words: backtick them.
2. Two sex codings: passengers `m`/`w`, employees `m`/`f`.
3. Two country casings: `airport_geo.country` is upper case, `passengerdetails.country` / `employee.country` are title case.
4. German enum values for `employee.department` and `weatherdata.weather`.
5. Airport names live in both `airport` and `airport_geo`; city and country only in `airport_geo`.
6. Questions about "Frankfurt" or "JFK" need a join through `airport` / `airport_geo`; flights store only airport IDs.
7. Flight data covers summer 2015 only, so questions need explicit dates, never "today" or "last month".
8. `booking` is huge: always filter on an indexed column.

## Data-quality checks (all passed)

| Check | Result |
|---|---|
| flight.`from` values missing from airport | 0 |
| flight.flightno missing from flightschedule | 0 |
| flight route differs from its schedule route | 0 |
| flight.airline_id ≠ airplane.airline_id | 0 |
| airplane.airline_id missing from airline | 0 |
| airport without airport_geo row | 0 |
| airport.name ≠ airport_geo.name | 0 |
