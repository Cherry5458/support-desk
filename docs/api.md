# API

Interactive reference: `/docs`.

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /chat` | `X-API-Key` (not needed in demo mode) | `{customer_id, message, session_id?}` |
| `GET /health` | none | app and database |
| `GET /version` | none | commit SHA, reader and policy version |
| `GET /rules` | none | rule numbers and titles |
| `GET /staff/escalations` | `X-Staff-Key` | open cases |
| `POST /staff/escalations/{id}/decision` | `X-Staff-Key` | `{approve, staff_name}` |
| `GET /staff/audit/{session_id}` | `X-Staff-Key` | actions and tool calls |
| `POST /demo/reset` | demo mode only | recreate sample cases |

`/chat` returns `session_id`, `reply`, `action` (`action`, `amount`, `escalate`, `rule`,
`reason`, `order_id`), `pressure_detected`, `tool_calls`, `version`.

`/chat` trusts `customer_id`. In production it must be called by a backend that has already signed
the customer in.

Errors: 401 key, 404 unknown session or customer, 409 already done, 422 bad input, 429 too many
requests, 503 database down or not configured.
