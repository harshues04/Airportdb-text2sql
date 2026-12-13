# Stage 2 spot-check sample

50 random accepted pairs (seed 3407).

### e_airplane_type_like (easy)
**Q:** show me every boeing aircraft type.

```sql
SELECT identifier FROM airplane_type WHERE identifier LIKE '%Boeing%'
```
rows: 15, preview: `[['Boeing B-377'], ['Boeing 747']]`

### m_pax_trips_range (medium)
**Q:** which fligths did passport holder p117811 take on aug 14?

```sql
SELECT f.flightno, f.departure, b.seat, b.price FROM booking b JOIN passenger p ON p.passenger_id = b.passenger_id JOIN flight f ON f.flight_id = b.flight_id WHERE p.passportno = 'P117811' AND f.departure >= '2015-08-14' AND f.departure < '2015-08-15'
```
rows: 9, preview: `[['IC5443', '2015-08-14 14:03:00', '53D', 167.91], ['KE1213', '2015-08-14 13:08:00', '13B', 264.32]]`

### e_pd_born_before (easy)
**Q:** count passengers born earlier than 1940

```sql
SELECT COUNT(*) FROM passengerdetails WHERE birthdate < '1940-01-01'
```
rows: 1, preview: `[[1761]]`

### m_pd_top_countries (medium)
**Q:** top five passenger countries

```sql
SELECT country, COUNT(*) AS n FROM passengerdetails GROUP BY country ORDER BY n DESC LIMIT 5
```
rows: 5, preview: `[['United States', 13878], ['Canada', 2347]]`

### m_route_flights_range (medium)
**Q:** show KSF-SAF flights, 4 August 2015 through 2015-08-11

```sql
SELECT f.flightno, f.departure FROM flight f JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` WHERE a1.iata = 'KSF' AND a2.iata = 'SAF' AND f.departure >= '2015-08-04' AND f.departure < '2015-08-12'
```
rows: 2, preview: `[['OM1845', '2015-08-06 01:00:00'], ['OM1845', '2015-08-09 01:00:00']]`

### m_pax_booking_count (medium)
**Q:** count tickets of passport holder P106505

```sql
SELECT COUNT(*) FROM booking b JOIN passenger p ON p.passenger_id = b.passenger_id WHERE p.passportno = 'P106505'
```
rows: 1, preview: `[[1337]]`

### m_airline_flights_month (medium)
**Q:** count of Uruguay Airlines departures during June

```sql
SELECT COUNT(*) FROM flight f JOIN airline l ON l.airline_id = f.airline_id WHERE l.airlinename = 'Uruguay Airlines' AND f.departure >= '2015-06-01' AND f.departure < '2015-07-01'
```
rows: 1, preview: `[[1079]]`

### h_airline_longest_avg_duration (hard)
**Q:** on 2015-06-05, rank airlines by average duration and show the top three

```sql
SELECT l.airlinename, AVG(TIMESTAMPDIFF(MINUTE, f.departure, f.arrival)) AS avg_min FROM flight f JOIN airline l ON l.airline_id = f.airline_id WHERE f.departure >= '2015-06-05' AND f.departure < '2015-06-06' GROUP BY l.airline_id, l.airlinename ORDER BY avg_min DESC LIMIT 3
```
rows: 3, preview: `[['Ethiopia Airlines', 779.7391], ['Bhutan Airlines', 733.1951]]`

### m_flight_longest_date (medium)
**Q:** so on 29 July 2015 wihch flight had the longest duration?

```sql
SELECT flightno, TIMESTAMPDIFF(MINUTE, departure, arrival) AS duration_min FROM flight WHERE departure >= '2015-07-29' AND departure < '2015-07-30' ORDER BY duration_min DESC LIMIT 1
```
rows: 1, preview: `[['ER9385', 1314]]`

### m_airport_airlines (medium)
**Q:** airilnes flying out of TBZ

```sql
SELECT DISTINCT l.airlinename FROM flightschedule s JOIN airline l ON l.airline_id = s.airline_id JOIN airport a ON a.airport_id = s.`from` WHERE a.iata = 'TBZ'
```
rows: 3, preview: `[['Caicos Is Airlines'], ['Fiji Is Airlines']]`

### h_flight_old_pax_count (hard)
**Q:** count passengers aged 60+ on flight_id 304806 (age on the flight date)

```sql
SELECT COUNT(*) FROM booking b JOIN passengerdetails d ON d.passenger_id = b.passenger_id JOIN flight f ON f.flight_id = b.flight_id WHERE f.flight_id = 304806 AND TIMESTAMPDIFF(YEAR, d.birthdate, f.departure) >= 60
```
rows: 1, preview: `[[25]]`

### h_dept_female_share (hard)
**Q:** fraction of female staff per department

```sql
SELECT department, SUM(sex = 'f') / COUNT(*) AS female_share FROM employee GROUP BY department
```
rows: 5, preview: `[['Buchhaltung', 0.2063], ['Logistik', 0.1733]]`

### m_pax_total_spent (medium)
**Q:** total spend of passenger Konsta Hiekkanen

```sql
SELECT SUM(b.price) FROM booking b JOIN passenger p ON p.passenger_id = b.passenger_id WHERE p.firstname = 'Konsta' AND p.lastname = 'Hiekkanen'
```
rows: 1, preview: `[[351061.99]]`

### m_schedule_airport_weekday (medium)
**Q:** can you tell me which flights depart from nyk on mondays according to the schedule?

```sql
SELECT s.flightno, s.departure FROM flightschedule s JOIN airport a ON a.airport_id = s.`from` WHERE a.iata = 'NYK' AND s.monday = 1
```
rows: 2, preview: `[['JO1194', '17:58:00'], ['SU1433', '02:43:00']]`

### m_airline_base_city (medium)
**Q:** in which city and country is airline lu based?

```sql
SELECT g.city, g.country FROM airline l JOIN airport_geo g ON g.airport_id = l.base_airport WHERE l.iata = 'LU'
```
rows: 1, preview: `[['LUXEMBOURG', 'LUXEMBOURG']]`

### m_flightno_route (medium)
**Q:** UZ1385 route?

```sql
SELECT a1.iata AS origin, a2.iata AS destination FROM flightschedule s JOIN airport a1 ON a1.airport_id = s.`from` JOIN airport a2 ON a2.airport_id = s.`to` WHERE s.flightno = 'UZ1385'
```
rows: 1, preview: `[['EPL', 'MTE']]`

### e_booking_count_passenger_id (easy)
**Q:** count of tickets booked by passenger 10510

```sql
SELECT COUNT(*) FROM booking WHERE passenger_id = 10510
```
rows: 1, preview: `[[1448]]`

### m_airline_flights_month (medium)
**Q:** i need to know how many flights did cyprus airlines operate in 2015-07?

```sql
SELECT COUNT(*) FROM flight f JOIN airline l ON l.airline_id = f.airline_id WHERE l.airlinename = 'Cyprus Airlines' AND f.departure >= '2015-07-01' AND f.departure < '2015-08-01'
```
rows: 1, preview: `[[1575]]`

### m_airport_arrivals_date (medium)
**Q:** pls number of arrivals into sah on 8/6/2015

```sql
SELECT COUNT(*) FROM flight f JOIN airport a ON a.airport_id = f.`to` WHERE a.iata = 'SAH' AND f.arrival >= '2015-08-06' AND f.arrival < '2015-08-07'
```
rows: 1, preview: `[[1]]`

### m_flight_aircraft (medium)
**Q:** wihch airplane model flew flight id 124770

```sql
SELECT t.identifier, p.capacity FROM flight f JOIN airplane p ON p.airplane_id = f.airplane_id JOIN airplane_type t ON t.type_id = p.type_id WHERE f.flight_id = 124770
```
rows: 1, preview: `[['Fokker 100', 95]]`

### h_flightno_avg_bookings (hard)
**Q:** On average, how many bookings does each SW7619 flight have

```sql
SELECT AVG(n) FROM (SELECT b.flight_id, COUNT(*) AS n FROM booking b JOIN flight f ON f.flight_id = b.flight_id WHERE f.flightno = 'SW7619' GROUP BY b.flight_id) t
```
rows: 1, preview: `[[162.3846]]`

### e_passenger_by_passport (easy)
**Q:** Who holds passport number P103155?

```sql
SELECT firstname, lastname FROM passenger WHERE passportno = 'P103155'
```
rows: 1, preview: `[['Allan W.', 'Eckert']]`

### e_passengers_by_lastname (easy)
**Q:** List all passengers with the last name Winter.

```sql
SELECT firstname, passportno FROM passenger WHERE lastname = 'Winter'
```
rows: 10, preview: `[['Johnny', 'P105950'], ['Kurt', 'P106567']]`

### h_route_avg_price_month (hard)
**Q:** avg fare NLV-CSG for June 2015

```sql
SELECT AVG(b.price) FROM booking b JOIN flight f ON f.flight_id = b.flight_id JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` WHERE a1.iata = 'NLV' AND a2.iata = 'CSG' AND f.departure >= '2015-06-01' AND f.departure < '2015-07-01'
```
rows: 1, preview: `[[259.815894]]`

### m_flightno_route (medium)
**Q:** to9697 route

```sql
SELECT a1.iata AS origin, a2.iata AS destination FROM flightschedule s JOIN airport a1 ON a1.airport_id = s.`from` JOIN airport a2 ON a2.airport_id = s.`to` WHERE s.flightno = 'TO9697'
```
rows: 1, preview: `[['FAM', 'HEL']]`

### m_emp_top_countries (medium)
**Q:** Which 10 countries have the most employees?

```sql
SELECT country, COUNT(*) AS n FROM employee GROUP BY country ORDER BY n DESC LIMIT 10
```
rows: 10, preview: `[['United States', 293], ['Brazil', 73]]`

### e_airports_north_of (easy)
**Q:** Which airports lie north of 75 degrees latitude?

```sql
SELECT name, latitude FROM airport_geo WHERE latitude > 75
```
rows: 7, preview: `[['ALERT', 82.517778], ['EUREKA', 79.994722]]`

### e_passenger_by_passport (easy)
**Q:** who holds passport number p132198

```sql
SELECT firstname, lastname FROM passenger WHERE passportno = 'P132198'
```
rows: 1, preview: `[['Augie', 'Hoffman']]`

### m_airline_fleet_count (medium)
**Q:** How many airplanes does Laos Airlines have

```sql
SELECT COUNT(*) FROM airplane p JOIN airline l ON l.airline_id = p.airline_id WHERE l.airlinename = 'Laos Airlines'
```
rows: 1, preview: `[[20]]`

### h_airport_peak_hour (hard)
**Q:** During whcih hour of the day do the most flts depart from TRD?

```sql
SELECT HOUR(f.departure) AS hour, COUNT(*) AS n FROM flight f JOIN airport a ON a.airport_id = f.`from` WHERE a.iata = 'TRD' GROUP BY HOUR(f.departure) ORDER BY n DESC LIMIT 1
```
rows: 1, preview: `[[10, 53]]`

### e_airline_iata_by_name (easy)
**Q:** Estonia Airlines airline code

```sql
SELECT iata FROM airline WHERE airlinename = 'Estonia Airlines'
```
rows: 1, preview: `[['ES']]`

### e_airport_city_country_by_name (easy)
**Q:** In which city and country is Baneasa airport?

```sql
SELECT city, country FROM airport_geo WHERE name = 'BANEASA'
```
rows: 1, preview: `[['BUCHAREST', 'ROMANIA']]`

### e_emp_contact (easy)
**Q:** how do I reach Henri Childs (email + phone)?

```sql
SELECT emailaddress, telephoneno FROM employee WHERE firstname = 'Henri' AND lastname = 'Childs'
```
rows: 1, preview: `[['Colin.Cole@pcs.ntelos.com', '05367 86827661']]`

### h_airport_above_avg_days (hard)
**Q:** days with above-average departure counts at FKI

```sql
SELECT DATE(f.departure) AS day, COUNT(*) AS n FROM flight f JOIN airport a ON a.airport_id = f.`from` WHERE a.iata = 'FKI' GROUP BY DATE(f.departure) HAVING COUNT(*) > (SELECT COUNT(*) / COUNT(DISTINCT DATE(f2.departure)) FROM flight f2 JOIN airport a2 ON a2.airport_id = f2.`from` WHERE a2.iata = 'FKI')
```
rows: 27, preview: `[['2015-06-01', 3], ['2015-06-04', 3]]`

### m_busiest_airports (medium)
**Q:** which 3 airports had the most departures?

```sql
SELECT a.iata, a.name, COUNT(*) AS n FROM flight f JOIN airport a ON a.airport_id = f.`from` GROUP BY a.airport_id, a.iata, a.name ORDER BY n DESC LIMIT 3
```
rows: 3, preview: `[['ORN', 'ES SENIA', 360], [None, 'NIAFUNKE', 360]]`

### h_flight_load_factor (hard)
**Q:** What fraction of the seats on flight ID 386787 were booked?

```sql
SELECT COUNT(*) / (SELECT p.capacity FROM flight f JOIN airplane p ON p.airplane_id = f.airplane_id WHERE f.flight_id = 386787) FROM booking WHERE flight_id = 386787
```
rows: 1, preview: `[[0.4561]]`

### h_route_weekend_flights (hard)
**Q:** How many flights from YCC to PPA departed on a weekend?

```sql
SELECT COUNT(*) FROM flight f JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` WHERE a1.iata = 'YCC' AND a2.iata = 'PPA' AND DAYOFWEEK(f.departure) IN (1, 7)
```
rows: 1, preview: `[[13]]`

### m_type_airplane_count (medium)
**Q:** count planes of type Boeing 767

```sql
SELECT COUNT(*) FROM airplane p JOIN airplane_type t ON t.type_id = p.type_id WHERE t.identifier = 'Boeing 767'
```
rows: 1, preview: `[[430]]`

### h_domestic_routes_country (hard)
**Q:** so how many scheduled flights are domestic within Somalia

```sql
SELECT COUNT(*) FROM flightschedule s JOIN airport_geo g1 ON g1.airport_id = s.`from` JOIN airport_geo g2 ON g2.airport_id = s.`to` WHERE g1.country = 'SOMALIA' AND g2.country = 'SOMALIA'
```
rows: 1, preview: `[[1]]`

### e_pd_female_count_country (easy)
**Q:** How many female passengers live in Papua New Guinea?

```sql
SELECT COUNT(*) FROM passengerdetails WHERE sex = 'w' AND country = 'Papua New Guinea'
```
rows: 1, preview: `[[34]]`

### m_route_flights_range (medium)
**Q:** show piw-yeg flights, aug 10 through 2015-08-15

```sql
SELECT f.flightno, f.departure FROM flight f JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` WHERE a1.iata = 'PIW' AND a2.iata = 'YEG' AND f.departure >= '2015-08-10' AND f.departure < '2015-08-16'
```
rows: 4, preview: `[['FR6307', '2015-08-10 04:44:00'], ['FR6307', '2015-08-11 04:44:00']]`

### h_airlines_fleet_having (hard)
**Q:** question: airlines with a fleet of over 65 planes

```sql
SELECT l.airlinename, COUNT(*) AS n FROM airplane p JOIN airline l ON l.airline_id = p.airline_id GROUP BY l.airline_id, l.airlinename HAVING COUNT(*) > 65
```
rows: 45, preview: `[['Denmark Airlines', 75], ['Yemen Airlines', 69]]`

### h_route_avg_price_month (hard)
**Q:** avg fare MUT-SQO for Aug 2015

```sql
SELECT AVG(b.price) FROM booking b JOIN flight f ON f.flight_id = b.flight_id JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` WHERE a1.iata = 'MUT' AND a2.iata = 'SQO' AND f.departure >= '2015-08-01' AND f.departure < '2015-09-01'
```
rows: 1, preview: `[[250.259673]]`

### h_airline_overnight_flights (hard)
**Q:** quick q: overnight flights by Togo Airlines during July (arrival date after departure date)

```sql
SELECT COUNT(*) FROM flight f JOIN airline l ON l.airline_id = f.airline_id WHERE l.airlinename = 'Togo Airlines' AND DATE(f.arrival) > DATE(f.departure) AND f.departure >= '2015-07-01' AND f.departure < '2015-08-01'
```
rows: 1, preview: `[[541]]`

### h_airport_avg_daily_departures (hard)
**Q:** average daily departures from XGN (counting only days that had departures)

```sql
SELECT AVG(n) FROM (SELECT DATE(f.departure) AS day, COUNT(*) AS n FROM flight f JOIN airport a ON a.airport_id = f.`from` WHERE a.iata = 'XGN' GROUP BY DATE(f.departure)) t
```
rows: 1, preview: `[[2.175]]`

### h_pax_monthly_spend (hard)
**Q:** P124778: total ticket price grouped by departure month

```sql
SELECT MONTH(f.departure) AS month, SUM(b.price) AS spent FROM booking b JOIN passenger p ON p.passenger_id = b.passenger_id JOIN flight f ON f.flight_id = b.flight_id WHERE p.passportno = 'P124778' GROUP BY MONTH(f.departure)
```
rows: 4, preview: `[[6, 98660.09], [7, 114796.79]]`

### e_airport_count_country (easy)
**Q:** How many airports are there in South African Rep?

```sql
SELECT COUNT(*) FROM airport_geo WHERE country = 'SOUTH AFRICAN REP'
```
rows: 1, preview: `[[130]]`

### m_pax_born_year_country (medium)
**Q:** which passengers from mongolia were born in 1985?

```sql
SELECT p.firstname, p.lastname FROM passenger p JOIN passengerdetails d ON d.passenger_id = p.passenger_id WHERE YEAR(d.birthdate) = 1985 AND d.country = 'Mongolia'
```
rows: 1, preview: `[['Lance', 'Thompson']]`

### h_flight_avg_pax_age (hard)
**Q:** what was the average age of passengers on flight id 321537 at the time of departure?

```sql
SELECT AVG(TIMESTAMPDIFF(YEAR, d.birthdate, f.departure)) FROM booking b JOIN passengerdetails d ON d.passenger_id = b.passenger_id JOIN flight f ON f.flight_id = b.flight_id WHERE f.flight_id = 321537
```
rows: 1, preview: `[[44.568]]`

### m_airport_city_country (medium)
**Q:** can you tell me where is WSH? city + country

```sql
SELECT g.city, g.country FROM airport a JOIN airport_geo g ON g.airport_id = a.airport_id WHERE a.iata = 'WSH'
```
rows: 1, preview: `[['SHIRLEY', 'UNITED STATES']]`
