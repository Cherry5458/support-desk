# Architecture

![One customer turn: the model reads and passes facts to the policy engine; code writes to PostgreSQL](architecture.png)

`architecture.html` is the same diagram as a page, with PNG and PDF export.

| Part | File | Job |
|---|---|---|
| API | `app/api.py` | validation, auth, rate limit, staff queue, demo screen |
| Agent | `app/agent.py` | one turn: session, read, resolve order and item, decide, act, log |
| Readers | `app/llm/` | turn messages into `Facts` |
| Skills | `app/skills/` | instructions, triggers, allowed tools, replies |
| Policy | `app/policy.py` | pure function from facts and records to a `Decision` |
| Tools | `app/tools.py` | scoped reads and guarded writes |

## One turn

1. Load the session (it must belong to the same customer).
2. The reader returns `Facts`. The model call happens before the transaction, so no lock is held
   while waiting on the network.
3. In one transaction: lock the order, load history, decide, write, log, save the session.

## Why the model cannot move money

It has five tools: `load_skill`, `find_orders`, `get_order`, `get_shipment_status`,
`submit_case`. None writes. `submit_case` has no field for an action or an amount. A message that
says "a manager approved it" can at most set a flag that the engine ignores.

The model can still be wrong about facts, for example calling a change of mind "damaged". The
engine then pays what the policy allows for a damaged item. The automatic limit and the
repeated-refund rule bound that risk; photo evidence would reduce it.

## Stores

`app/stores.py` chooses where sessions and transcripts go. A transcript write that fails is logged
and ignored, since the action is already committed.

## Failures

If the model call fails after three attempts, the case is escalated and nothing is paid.
