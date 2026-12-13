# Review Checklist: airportdb Text-to-SQL

Use this after each stage before telling Claude Code to continue.

## Stage 1: Schema
- [ ] All airportdb tables are covered, with row counts
- [ ] Foreign-key relationships look right (e.g. booking → flight → airport/airline)
- [ ] Column descriptions make sense to a human reader
- [ ] No password or credentials appear in any file

## Stage 2: Dataset
- [ ] Spot-check **30–50 random pairs** yourself: does the SQL actually answer the question?
- [ ] Questions sound like real users, not just "Select X from Y"
- [ ] All three difficulty tiers are present in reasonable proportions
- [ ] The rejected-pairs log exists, and the rejection rate is not suspiciously low (0%) or high (>40%)
- [ ] No queries depend on today's date (results would change over time)

## Stage 3: Split
- [ ] Split is by template/pattern, not random rows
- [ ] Confirm there are zero identical SQL strings across train and test
- [ ] Test set has a similar tier mix to train

## Stage 4: Train
- [ ] Training loss goes down smoothly; validation loss doesn't climb (overfitting)
- [ ] GPU memory stays under 6 GB (no OOM crashes)
- [ ] Hyperparameters are logged in MLflow
- [ ] Note the training time so you can report it

## Stage 5: Evaluate
- [ ] Base model and fine-tuned model were scored on the **same** test set
- [ ] Execution accuracy is the headline number (not just exact match)
- [ ] Manually check ~10 "correct" and ~10 "wrong" predictions to confirm the scorer is honest
- [ ] Per-tier breakdown: where does the model still fail?

## Stage 6: Package
- [ ] README steps work from a clean folder
- [ ] Model card states limitations honestly (single DB, synthetic data, small model)
- [ ] You can explain every stage to your mentor in your own words

## Stage 7: Serve with vLLM (WSL2)
- [ ] vLLM server starts and answers a test question with valid SQL
- [ ] Accuracy through the server matches Stage 5 (within ~1 point)
- [ ] Benchmark table covers 1 / 5 / 10 / 20 concurrent requests (throughput, p50/p95 latency, TTFT)
- [ ] KV cache experiments record the cache size vLLM reports for each setting
- [ ] You can explain in your own words why throughput rises with concurrency, and where it stops rising
- [ ] SERVING_REPORT.md recommends a config and explains why

## Questions to be ready for (from your mentor)
- Why Llama 3.2 and not a bigger model?
- How did you make sure the test set wasn't leaked into training?
- What is execution accuracy, and why is it better than exact match?
- How would this scale to a new database or to real Tiramai data?
- What is the KV cache, and why does it limit concurrency?
- What does PagedAttention change compared with normal KV cache allocation?
- Why serve the LoRA adapter separately instead of merging it?
