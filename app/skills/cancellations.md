---
name: cancellations
description: Cancel an order that has not shipped yet.
intent: cancel
tools: [issue_refund, escalate_to_human]
triggers:
  - "\\bcancel"
  - "call off"
replies:
  refund: "{order} is cancelled and ₹{amount} has been refunded."
  deny.R10: "{order} has already been dispatched, so it can't be cancelled. You can return it after it arrives."
---
# Cancellations

Use `intent: cancel` when the customer wants to stop an order. Do not guess whether it shipped.
