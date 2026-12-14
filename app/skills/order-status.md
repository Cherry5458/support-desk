---
name: order-status
description: Where an order is and when it will arrive.
intent: status
tools: []
triggers:
  - "where is"
  - "status"
  - "when will"
  - "any update|tracking"
replies:
  inform.status: "{order} is {status}. The promised delivery date is {promised}."
  inform.overdue_but_not_refundable: "{order} is past its promised date of {promised} and is still {status}."
---
# Order status

Use `intent: status` for questions that ask for information and no action.
