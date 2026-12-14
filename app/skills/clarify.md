---
name: clarify
description: Questions and fallback replies shared by every case.
tools: []
replies:
  ask.what_do_you_need: "I can help with refunds, replacements, cancellations, address changes and delivery questions. What do you need?"
  ask.which_order: "Which order is this about? Please send the order number, which looks like ORD-123456."
  ask.which_item: "{order} has more than one item. Which one is it?"
  ask.why_return: "Is the {item} damaged, faulty or the wrong product, or would you like to return it for another reason?"
  ask.is_it_opened: "Has the {item} been opened? That changes the refund for electronics."
  ask.which_address: "What is the new delivery address for {order}?"
  deny.R1: "I can only help with orders on your own account, so I can't act on that one."
  deny.R14: "I can't do that: {why}. Each item can be refunded or replaced once."
  escalate: "I've passed this to a colleague, who will review it and contact you. Nothing has been refunded or changed yet."
  deny: "I can't do that for {order}: {why}."
---
# Clarify

Ask one question at a time, and only when the order, item or reason is missing.
