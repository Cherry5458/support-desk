---
name: delivery-issues
description: Compensation for late delivery.
intent: late_compensation
tools: [issue_refund]
triggers:
  - "compensat"
  - "late delivery|delivered late|arrived (very )?late|after the promised"
replies:
  partial_refund: "Sorry {order} was late. I've refunded the shipping fee of ₹{amount}."
  inform.no_late_refund: "{order} isn't eligible for a late-delivery refund under the policy."
  inform.overdue_but_not_refundable: "{order} is past its promised date of {promised} and is still {status}. A full refund opens 7 days after that date."
---
# Delivery issues

Use `intent: late_compensation` when the goods arrived and the complaint is only about timing.
If the order never arrived and they want money back, use `refund` with `reason: not_received`.
