# Evaluation report: airportdb text-to-SQL

Base model `unsloth/Llama-3.2-1B-Instruct` vs. the same model with the QLoRA adapter from Stage 4, scored on the held-out test set (304 questions: 93 easy, 120 medium, 91 hard).

## Headline

| Metric | Base | Fine-tuned | Change |
|---|---|---|---|
| **Execution accuracy** (primary) | 9.2% | 28.9% | +19.7 pts |
| Execution accuracy, extra columns allowed | 9.2% | 28.9% | +19.7 pts |
| Valid-SQL rate (parses and executes) | 47.0% | 69.7% | +22.7 pts |
| Exact match (normalized SQL) | 0.0% | 18.1% | +18.1 pts |

## By difficulty tier

| Tier | n | Base exec. acc. | Fine-tuned exec. acc. | Base valid SQL | Fine-tuned valid SQL |
|---|---|---|---|---|---|
| easy | 93 | 25.8% | 66.7% | 65.6% | 89.2% |
| medium | 120 | 3.3% | 11.7% | 58.3% | 67.5% |
| hard | 91 | 0.0% | 13.2% | 13.2% | 52.8% |

## Error types (wrong answers only)

Each wrong prediction gets the first matching category, checked in this order: did not execute (`syntax`; `unknown_column` = references a column that does not exist, i.e. schema hallucination; `wrong_table` also covers non-existent tables; `timeout`), then for queries that ran: different set of tables, different join conditions, different aggregation or GROUP BY, different filter columns or values, anything else (`other`, e.g. wrong output columns).

| Error type | Base | Fine-tuned |
|---|---|---|
| syntax | 10 | 6 |
| unknown_column | 139 | 83 |
| wrong_table | 78 | 92 |
| wrong_join | 16 | 4 |
| wrong_filter | 15 | 2 |
| wrong_aggregation | 9 | 17 |
| timeout | 5 | 2 |
| other | 4 | 10 |
| **total wrong** | 276 | 216 |

Fine-tuned errors by tier:

| Tier | syntax | unknown_column | wrong_table | wrong_join | wrong_filter | wrong_aggregation | timeout | no_sql | unsafe | other |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | 0 | 10 | 13 | 0 | 2 | 0 | 0 | 0 | 0 | 6 |
| medium | 0 | 38 | 60 | 4 | 0 | 0 | 0 | 0 | 0 | 4 |
| hard | 6 | 35 | 19 | 0 | 0 | 17 | 2 | 0 | 0 | 0 |

## By test family (unseen query patterns)

Each family is a query pattern that never appears in training. Scores move in large steps because each family has only 6–40 questions.

| Tier | Family | n | Base | Fine-tuned |
|---|---|---|---|---|
| easy | date_count | 24 | 37.5% | 95.8% |
| easy | geo_range | 24 | 0.0% | 0.0% |
| easy | name_count | 15 | 40.0% | 66.7% |
| easy | wx_day_agg | 30 | 30.0% | 96.7% |
| medium | airline_schedule_count | 20 | 20.0% | 0.0% |
| medium | flight_duration_agg | 20 | 0.0% | 50.0% |
| medium | flight_route_lookup | 40 | 0.0% | 10.0% |
| medium | flightno_airline | 20 | 0.0% | 0.0% |
| medium | pax_trips | 20 | 0.0% | 0.0% |
| hard | compare_to_entity | 17 | 0.0% | 0.0% |
| hard | having_threshold_join | 17 | 0.0% | 0.0% |
| hard | max_per_group | 6 | 0.0% | 0.0% |
| hard | pax_monthly | 17 | 0.0% | 0.0% |
| hard | pax_top_group | 17 | 0.0% | 41.2% |
| hard | wx_monthly_top | 17 | 0.0% | 29.4% |

## Example fine-tuned predictions

### Wrong

**medium / flight_route_lookup** — KY4714 route?

- gold: `SELECT a1.iata AS origin, a2.iata AS destination FROM flightschedule s JOIN airport a1 ON a1.airport_id = s.`from` JOIN airport a2 ON a2.airport_id = s.`to` WHERE s.flightno = 'KY4714'`
- predicted: `SELECT f.flightno, a2.name AS destination, a1.name AS origin FROM flight f JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` WHERE f.flightno = 'KY4714'`
- error type: wrong_table

**medium / airline_schedule_count** — nmuber of scheduled flights for zimbabwe airlines

- gold: `SELECT COUNT(*) FROM flightschedule s JOIN airline l ON l.airline_id = s.airline_id WHERE l.airlinename = 'Zimbabwe Airlines'`
- predicted: `SELECT COUNT(*) FROM flightschedule WHERE airline_id = 1`
- error type: wrong_table

**hard / wx_monthly_top** — 2010: month with the top mean temperature

- gold: `SELECT MONTH(log_date) AS month, AVG(temp) AS avg_temp FROM weatherdata WHERE log_date >= '2010-01-01' AND log_date < '2011-01-01' GROUP BY MONTH(log_date) ORDER BY avg_temp DESC LIMIT 1`
- predicted: `SELECT MONTH(f.departure) AS month, AVG(temp) AS mean_temp FROM flight f JOIN weatherdata d ON d.log_date = f.departure WHERE f.departure >= '2010-01-01' AND f.departure < '2011-01-01' GROUP BY MONTH(f.departure) ORDER BY mean_temp DESC LIMIT 1`
- error type: wrong_table

**hard / wx_monthly_top** — 2008: month with the top mean temperature

- gold: `SELECT MONTH(log_date) AS month, AVG(temp) AS avg_temp FROM weatherdata WHERE log_date >= '2008-01-01' AND log_date < '2009-01-01' GROUP BY MONTH(log_date) ORDER BY avg_temp DESC LIMIT 1`
- predicted: `SELECT MONTH(f.departure) AS month, AVG(temp) AS mean_temp FROM flight f JOIN weatherdata d ON d.log_date = f.departure WHERE f.departure >= '2008-01-01' AND f.departure < '2009-01-01' GROUP BY MONTH(f.departure) ORDER BY mean_temp DESC LIMIT 1`
- error type: wrong_table

**medium / pax_trips** — flights of passport P114589 on 2015-08-25 with seat and price

- gold: `SELECT f.flightno, f.departure, b.seat, b.price FROM booking b JOIN passenger p ON p.passenger_id = b.passenger_id JOIN flight f ON f.flight_id = b.flight_id WHERE p.passportno = 'P114589' AND f.departure >= '2015-08-25' AND f.departure < '2015-08-26'`
- predicted: `SELECT f.flightno, b.seat, b.price FROM booking b JOIN flight f ON f.flight_id = b.flight_id WHERE b.passenger_id = 114589 AND f.departure >= '2015-08-25' AND f.departure < '2015-08-26'`
- error type: wrong_table

### Correct

**easy / wx_day_agg** — Peak temperature 12/30/2014?

- gold: `SELECT MAX(temp) FROM weatherdata WHERE log_date = '2014-12-30'`
- predicted: `SELECT MAX(temp) FROM weatherdata WHERE log_date = '2014-12-30'`

**medium / flight_duration_agg** — how long does az6946 take on average

- gold: `SELECT AVG(TIMESTAMPDIFF(MINUTE, departure, arrival)) FROM flight WHERE flightno = 'AZ6946'`
- predicted: `SELECT AVG(TIMESTAMPDIFF(MINUTE, f.departure, f.arrival)) FROM booking b JOIN flight f ON f.flight_id = b.flight_id WHERE f.flightno = 'AZ6946'`

**easy / wx_day_agg** — mean humidity recorded by weather station 2 on 2015-04-03

- gold: `SELECT AVG(humidity) FROM weatherdata WHERE log_date = '2015-04-03' AND station = 2`
- predicted: `SELECT AVG(humidity) FROM weatherdata WHERE station = 2 AND log_date = '2015-04-03'`

## Training run

- MLflow run: `5fca13a123a941b9bbb699b6556ebc8c` (experiment `airportdb-text2sql`, store `mlruns/`)
- 175 optimizer steps in 74.6 min; peak GPU memory 3.15 GB
- final train loss 0.0865, best validation loss 0.2061 (checkpoint-75)
- LoRA r=16, alpha=32, dropout=0.0, targets q_proj, k_proj, v_proj, o_proj, gate_proj, up_proj, down_proj; lr 0.0002 cosine, effective batch 16

![Loss curve](figures/loss_curve.png)

## How the numbers were produced

- **Same test set, same prompt** for both models: system prompt with the airportdb schema (`data/raw/prompt_schema.txt`), the question as the user turn, Llama 3.2 chat template with a pinned date.
- **Decoding:** greedy, at most 256 new tokens; base model in bf16, fine-tuned = same bf16 base + LoRA adapter.
- **Execution accuracy:** predicted and gold SQL both run on airportdb (read-only user, 10 s timeout). Result rows are compared as multisets, order-sensitive only when the gold SQL has ORDER BY (rows tied on the sort key may swap). Numbers are rounded to 4 decimals; columns may come in any order; extra or missing columns are wrong. Only single SELECT statements are executed.
- **Exact match:** both queries normalized with sqlglot (MySQL dialect), case and backticks ignored.
- **Test set:** split by template family (`reports/SPLIT_REPORT.md`), so every test question uses a query pattern absent from training; 115 family groups in total.

## Limitations

- One database and synthetic, template-generated questions; real users phrase things more variously.
- The test set covers 15 unseen families, so per-tier numbers rest on a handful of patterns each.
- Execution accuracy can accept a wrong query that happens to return the same rows (no test-suite databases were used), and can reject a reasonable query that formats values differently (for example rounding an average).
- Error types come from a rule-based structural comparison and are approximate.
