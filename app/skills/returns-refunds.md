---
name: returns-refunds
description: Money back for a delivered or lost item, whether faulty or simply unwanted.
intent: refund
tools: [issue_refund, escalate_to_human]
triggers:
  - "refund"
  - "money back"
  - "\\breturn(ing)?\\b"
reason_triggers:
  damaged: "damag|broken|cracked|smashed"
  defective: "defective|faulty|not work|stopped working|won't switch on|dead on arrival"
  wrong_item: "wrong (item|product|one)|instead of my|sent the wrong|received the wrong"
  changed_mind: "(want|like) to return|changed my mind|don't (need|want|like)|do not (need|want|like)|just don't|by mistake"
  not_received: "not arrived|never (came|arrived)|not received|long overdue"
  late: "\\blate\\b|delay"
replies:
  refund: "I've refunded ₹{amount} for {order}. It goes back to your original payment method."
  partial_refund: "I've refunded ₹{amount} for the {item}. A restocking fee applies because it was opened."
  deny.R6: "The {item} can't be returned after a change of mind. If it is damaged or faulty, tell me and I'll check again."
  deny.R7: "The return window for the {item} has closed: {why}."
---
# Returns and refunds

Use `intent: refund` when the customer wants money back. A fault (`damaged`, `defective`,
`wrong_item`) and a change of mind lead to different outcomes, so report the reason exactly as
described. "Still sealed" or "unopened" means `opened: false`.
