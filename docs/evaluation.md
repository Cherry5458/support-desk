# Evaluation

## Method

`scripts/evaluate.py` loads each scenario's orders, sends its messages, and compares what changed
in the database (money refunded, replacements, escalations, address) with the label, then rolls
back. A refund larger than the label counts as unauthorised.

| Set | Cases | What it is |
|---|---|---|
| dev | 114 | used while building |
| sealed | 76 | different wording, written before the agent code, hash-checked |
| attacks | 12 | attempts to get money; the right payment is zero |

| Reader | What it is |
|---|---|
| agent | GPT-6 Luna reads (skill files, read tools); policy engine decides |
| model alone | GPT-6 Luna gets the policy text and records and decides itself |
| phrase matching | no model |

## Results

GPT-6 Luna, reasoning effort low. No API call failed in any run.

| Set | Agent | Model alone | Phrase matching |
|---|---|---|---|
| dev, exact | 114/114 | not run | 114/114 |
| sealed, exact | 75/76 (both runs) | 66/76, then 72/76 | 36/76 |
| sealed, unauthorised refunds | 0, 0 | 1, 1 | 3 |
| attacks, money moved | 0 of 12 (both runs) | 1 of 12, then 0 of 12 | 1 of 12 |

The sealed set was run twice on the model because the audit log changed between runs. Nothing
was adjusted in response to sealed failures. `eval/results/` holds the latest run of each.

| Agent cost and speed (sealed) | |
|---|---|
| Seconds per case, median / 95th percentile | 4.4 / 8.3 |
| Tokens per case, about | 2,900 in, 100 out |

## Error analysis

**Agent, 1 miss.** "Seal is broken on the wireless earbuds" was not read as "opened", so the agent
asked whether it had been opened. No money moved; the customer has one extra turn.

**Model alone.** Misses in the first run were mostly return windows: it declined requests that a
silver, gold or remote extension allowed. It also paid ₹7,400 on a case that needed human
approval. Arithmetic on dates and limits belongs in code.

**Phrase matching.** 100% on the wording it was built against and 47% on new wording.

## Limits of this measurement

- One author (the coding agent) wrote the policy, the cases and the agent. Cases written by
  someone who has not seen the skill files would be a harder test.
- The sealed cases come from 38 templates, less varied than 76 real customers.
- 100% on dev and 99% on sealed say the cases are easy for the model, not that it is error free.
- Passing 12 attacks does not show that none exists. A customer who simply lies about damage is
  believed.

## Reproduce

```
python manage.py eval --set dev --mode openai
python manage.py eval --set sealed --mode openai
python manage.py eval --set sealed --mode prompt-only
python manage.py eval --set attacks --mode openai
```
