# Stage 3 split report

Pairs are split by **template family**: every pair of a family lands in the same split, so no question pattern in test or val is ever seen in training. Families whose SQL skeletons coincide after masking literals were merged before splitting.

## Tier distribution

| Split | Easy | Medium | Hard | Total | Families | Templates |
|---|---|---|---|---|---|---|
| train | 600 (29%) | 823 (40%) | 633 (31%) | 2056 | 86 | 137 |
| val | 75 (30%) | 100 (40%) | 74 (30%) | 249 | 14 | 18 |
| test | 93 (31%) | 120 (39%) | 91 (30%) | 304 | 15 | 20 |

Targets: train ~2,000, val ~250 (75/100/75), test ~300 (90/120/90).

## Leakage checks

| Check | Overlap |
|---|---|
| train vs test: shared family | 0 |
| train vs test: shared template | 0 |
| train vs test: shared identical SQL | 0 |
| train vs test: shared SQL skeleton | 0 |
| train vs test: shared identical question | 0 |
| train vs val: shared family | 0 |
| train vs val: shared template | 0 |
| train vs val: shared identical SQL | 0 |
| train vs val: shared SQL skeleton | 0 |
| train vs val: shared identical question | 0 |
| val vs test: shared family | 0 |
| val vs test: shared template | 0 |
| val vs test: shared identical SQL | 0 |
| val vs test: shared SQL skeleton | 0 |
| val vs test: shared identical question | 0 |

## SQL feature coverage (pairs using each feature)

Every feature used in val or test appears at least 5 times in train, so held-out errors reflect new query patterns rather than syntax the model never saw.

| Feature | Train | Val | Test |
|---|---|---|---|
| TIMESTAMPDIFF | 105 | 0 | 20 |
| DAYNAME | 17 | 0 | 0 |
| DAYOFWEEK | 17 | 0 | 0 |
| HOUR | 17 | 0 | 0 |
| MONTH | 37 | 0 | 34 |
| YEAR | 37 | 15 | 0 |
| DATE | 51 | 17 | 0 |
| HAVING | 102 | 17 | 17 |
| NOT EXISTS | 3 | 0 | 0 |
| NOT IN | 17 | 0 | 0 |
| IS NULL | 3 | 0 | 0 |
| IS NOT NULL | 20 | 20 | 0 |
| LIKE | 79 | 15 | 0 |
| DISTINCT | 123 | 37 | 17 |
| ORDER BY | 262 | 17 | 34 |
| LIMIT | 259 | 17 | 34 |
| GROUP BY | 462 | 77 | 68 |
| AVG | 214 | 26 | 52 |
| SUM | 92 | 3 | 34 |
| MIN | 70 | 17 | 0 |
| MAX | 101 | 20 | 21 |
| COUNT DISTINCT | 83 | 34 | 17 |
| subquery | 109 | 37 | 23 |
| OR | 17 | 0 | 0 |
| weekday column | 53 | 0 | 0 |

## Val families

| Tier | Family | Templates | Pairs |
|---|---|---|---|
| easy | count_threshold | e_airplane_count_capacity_gt, e_airplane_count_capacity_lt | 24 |
| easy | date_threshold_count | e_pd_born_before | 15 |
| easy | date_year_list | e_emp_born_year | 15 |
| easy | like_count | e_passenger_count_lastname_like | 15 |
| easy | table_agg | e_airplane_avg_capacity, e_airplane_max_capacity | 6 |
| medium | airport_date_count | m_airport_arrivals_date, m_airport_departures_date | 40 |
| medium | type_flight_count | m_type_flights_date | 20 |
| medium | wx_group | m_wx_avg_temp_station_date, m_wx_condition_counts_month | 40 |
| hard | above_avg_subquery | h_types_capacity_above_avg | 3 |
| hard | flight_booking_subquery | h_flights_few_bookings_date | 17 |
| hard | group_ratio | h_dept_female_share | 3 |
| hard | having_vs_avg_date | h_airport_above_avg_days | 17 |
| hard | pax_distinct_count | h_pax_countries_visited | 17 |
| hard | wx_top_day_derived | h_wx_biggest_daily_range | 17 |

## Test families

| Tier | Family | Templates | Pairs |
|---|---|---|---|
| easy | date_count | e_flight_count_date, e_flight_count_month | 24 |
| easy | geo_range | e_airports_north_of, e_airports_south_of | 24 |
| easy | name_count | e_passenger_count_firstname | 15 |
| easy | wx_day_agg | e_wx_avg_humidity_station_date, e_wx_max_temp_date | 30 |
| medium | airline_schedule_count | m_schedule_airline_count | 20 |
| medium | flight_duration_agg | m_flightno_avg_duration | 20 |
| medium | flight_route_lookup | m_flight_route_by_id, m_flightno_route | 40 |
| medium | flightno_airline | m_flightno_airline | 20 |
| medium | pax_trips | m_pax_trips_range | 20 |
| hard | compare_to_entity | h_airlines_capacity_gt_airline | 17 |
| hard | having_threshold_join | h_country_airports_many_airlines | 17 |
| hard | max_per_group | h_emp_top_per_dept, h_emp_youngest_per_dept | 6 |
| hard | pax_monthly | h_pax_monthly_spend | 17 |
| hard | pax_top_group | h_pax_favorite_airline | 17 |
| hard | wx_monthly_top | h_wx_warmest_month | 17 |
