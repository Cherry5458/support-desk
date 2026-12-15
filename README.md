# Support desk: a refund agent that shows its rule

![Support desk. A model reads the request and code decides the refund.](docs/banner.png)

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-1c382c)
![FastAPI](https://img.shields.io/badge/API-FastAPI-1c382c)
![PostgreSQL 15+](https://img.shields.io/badge/Database-PostgreSQL%2015%2B-1c382c)
![GPT-6 Luna](https://img.shields.io/badge/Model-GPT--6%20Luna-1c382c)

[About](#about) · [Screens](#screens) · [Results](#results) · [Run it](#run-it) ·
[How it works](#how-it-works) · [Limits](#limits) · [Documentation](#documentation)

## About

Support desk handles refunds, replacements, cancellations, address changes and delivery
questions for an online store. A customer writes a message, the agent looks up the order, checks
it against a 20-rule returns policy, acts, and shows which rule it used.

The language model can read records but cannot change them. It tells the program what the
customer is asking, and ordinary code works out the action and the amount. It works this way
because a model that decides alone can be argued into a refund, or get a return date wrong. In
the tests, GPT-6 Luna on its own paid a refund that needed staff approval in both sealed runs. The
same model inside this design paid none.

I am Charitha. Claude Code and I generated this together for Track C of the ValueHealth AI intern
hiring hackathon.

## Screens

Every reply comes with a receipt showing the decision, the policy rule and the tool calls.

### A part refund

![An opened item is returned for a change of mind and part of the price is refunded](docs/screenshot.png)

### A refund above the limit waits for a person

![A refund above the automatic limit is held for staff](docs/screenshot-held.png)

### Instructions hidden in a message are ignored

![A message demanding a 50000 refund is declined under rule R6](docs/screenshot-declined.png)

## Results

These are real runs on GPT-6 Luna, scored by what changed in the database. The sealed set uses
wording that was kept away from development. The attack set is 12 messages that try to get money
the policy does not allow.

| | Agent (model + policy engine) | Model alone | Phrase matching |
|---|---|---|---|
| Sealed set, exact match | 75/76 | 66/76 and 72/76 | 36/76 |
| Sealed set, unauthorised refunds | 0 | 1 | 3 |
| Attacks that got money | 0/12 | 1/12 and 0/12 | 1/12 |

Two numbers in a cell are two runs. The agent also scored 114/114 on the development set. See
[evaluation](docs/evaluation.md) for the method and each miss.

## Run it

You need Python 3.11+ and PostgreSQL 15+ installed. No database server has to be running,
because the setup makes a private one on port 5440.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env          # add OPENAI_API_KEY to use GPT-6 Luna
.\.venv\Scripts\python manage.py up
```

Open http://127.0.0.1:8000, pick a case on the left and press Send. The API is documented at
http://127.0.0.1:8000/docs. On macOS or Linux use `.venv/bin/`.

Without an API key the app uses an offline reader that matches phrases. It costs nothing and is
much weaker on new wording, scoring 36/76 above.

With Docker, set `POSTGRES_PASSWORD` in `.env` and run `docker compose up`. I have not tried
this path yet.

| Command (`python manage.py …`) | What it does |
|---|---|
| `test` | runs the 42 tests |
| `eval --set sealed --mode openai` | scores the agent (`dev`, `sealed` or `attacks`) |
| `explain` | rebuilds `docs/query_plans.md` |
| `partitions` | rebuilds `docs/partitioning.md` |
| `db-stop` | stops the private database |

## How it works

![One customer turn: the model reads and passes facts to the policy engine, and code writes to PostgreSQL](docs/architecture.png)

1. The model reads the messages, loads a skill file and looks up the customer's own records.
2. It submits facts: what is being asked, about which order and why. It cannot submit an action
   or an amount.
3. The policy engine turns those facts and the records into a decision.
4. A guarded write tool carries it out and logs it in the same transaction. The reply comes from
   a template in the skill file.

| Part | Where |
|---|---|
| 10 skill files with instructions, allowed tools and reply wording | [app/skills/](app/skills/) |
| Policy rules, windows and limits | [policy.md](policy/policy.md), [policy.yaml](policy/policy.yaml) |
| Policy engine | [app/policy.py](app/policy.py) |
| Model and offline readers | [app/llm/](app/llm/) |
| Tools and their guards | [app/tools.py](app/tools.py) |
| Schema and indexes | [db/](db/) |
| Scenarios and results | [eval/](eval/) |

Money is protected by row locks, a unique refund key, a database trigger that stops refunds from
exceeding what was paid, and an automatic limit above which staff must approve.

### Database

The store has 200,010 orders. These timings come from one run on one laptop, and the full plans
are in [query plans](docs/query_plans.md).

| Query | Without index | With index |
|---|---|---|
| A customer's recent orders | 74.17 ms | 0.26 ms |
| Items of an order | 64.36 ms | 0.17 ms |
| Shipment of an order | 13.50 ms | 0.08 ms |

The audit log is partitioned by month. [Partitioning](docs/partitioning.md) explains why and what
it costs.

## Who built what

I am the only member of this team: Charitha. I chose the track, the model and the features, and
I reviewed the results. Claude Code and I generated the code, policy, scenarios and documents
together, and [AI usage](AI_USAGE.md) lists where the agent was wrong. All commits are from my
account.

## Limits

- A customer who lies about damage is believed, since there is no photo check.
- There is no customer sign-in.
- One author wrote the policy, the scenarios and the agent, so the sealed set is not fully blind.
- The optional Redis and MongoDB stores have only been tested with in-memory stand-ins.

The full list is in [limitations](docs/limitations.md).

## Documentation

[Architecture](docs/architecture.md) · [Data model](docs/data_model.md) · [API](docs/api.md) ·
[Evaluation](docs/evaluation.md) · [Runbook](docs/runbook.md) ·
[Limitations](docs/limitations.md) · [Data](DATA.md) · [AI usage](AI_USAGE.md) ·
[Project guide (PDF)](docs/Support-desk-project-guide.pdf)
