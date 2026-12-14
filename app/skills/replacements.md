---
name: replacements
description: Send another unit instead of refunding, for faulty or lost goods.
intent: replacement
tools: [create_replacement, issue_refund, escalate_to_human]
triggers:
  - "replace|replacement"
  - "send (a |me )?(another|a new)"
  - "(like|want) a new one"
  - "exchange"
replies:
  replacement: "A replacement for the {item} from {order} is booked. You'll get tracking details when it ships."
  refund: "The {item} is out of stock, so I've refunded ₹{amount} instead."
  deny.R7: "The window for the {item} has closed: {why}."
---
# Replacements

Use `intent: replacement` when the customer would rather have another unit than money. If they
switch from refund to replacement mid-conversation, report `replacement`.
