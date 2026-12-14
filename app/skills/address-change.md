---
name: address-change
description: Change the delivery address of an order before dispatch.
intent: address_change
tools: [update_address]
triggers:
  - "address"
  - "deliver (order )?ord-\\d+ (to|at)"
replies:
  address_update: "The delivery address for {order} is now: {address}"
  deny.R11: "{order} has already left, so the address can't be changed."
---
# Address changes

Use `intent: address_change` and copy the new address into `new_address` exactly as written,
without the surrounding sentence.
