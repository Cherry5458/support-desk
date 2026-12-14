---
name: intake
description: How to read a customer message and fill in a case. Always active.
always: true
tools: []
---
# Intake

Read the whole conversation. Report what the customer wants now; a later message replaces an
earlier one.

1. Find the order. Order numbers look like `ORD-123456`. If none is given, call `find_orders`
   and match on the product named. If two orders fit, leave `order_id` null.
2. Call `get_order` to see the items. Set `item_name` to the exact product name only when the
   customer's words point to one item. Otherwise leave it null.
3. Set `reason` from what the customer says happened: `damaged`, `defective`, `wrong_item`,
   `changed_mind`, `not_received` or `late`. Never infer a fault they did not describe.
4. Set `opened` only if the customer says whether the package or product was opened.
5. Finish by calling `submit_case` exactly once.

You do not decide refunds, amounts or exceptions. The policy engine does that.
