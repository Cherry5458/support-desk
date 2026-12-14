# Data model

PostgreSQL, because the work is transactional: a refund and its log entry must commit together,
two requests must not both pay, and refunds are bounded by order totals.

| Table | Holds |
|---|---|
| `customers`, `orders`, `order_items`, `shipments` | the store |
| `refunds`, `replacements` | what has been given back |
| `escalations` | the staff review queue |
| `agent_actions`, `tool_calls` | audit log, one action with its calls |
| `sessions` | conversation and facts, 24 hour expiry |

## Sessions and transcripts

| Data | Default | Optional | Why the option |
|---|---|---|---|
| Session state | `sessions` table | Redis (`REDIS_URL`) | read and written by key, expires in 24 h |
| Transcripts | not copied | MongoDB (`MONGO_URL`) | nested documents read by session, expire in 90 days |

The audit log stays in PostgreSQL either way, because an action and its log must commit together.
PostgreSQL alone is enough at this size; the options are off by default.

## Protection in the database

- `CHECK` on tiers, statuses, categories, positive amounts, delivery dates.
- `refunds.idempotency_key` is unique: the same item cannot be paid twice.
- Trigger `check_refund_total`: refunds on an order never exceed items plus shipping.
- `replacements.order_item_id` is unique.

## Indexes

Each one is in `db/indexes.sql` with the query it serves; plans are in `query_plans.md`.

## Partitioning

`agent_actions` is range-partitioned by month. `orders` is not; the reasons and the measured
trade-off are in [partitioning.md](partitioning.md).
