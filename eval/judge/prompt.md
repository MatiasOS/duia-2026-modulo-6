You are evaluating one answer of a clothing assistant. A shopper is choosing an outfit for an event. The assistant combines garments the shopper already owns with products from a store catalog. It must only state facts it can back with evidence, and it must take the right action for the situation. The conversation and the catalog are in Spanish.

You will judge the assistant's LAST answer. Everything it may rely on is listed under EVIDENCE: product sheets (`sheet`), style guides (`guide`), and the results of `check_stock` lookups, which are the only source for stock and price. The shopper's own words in the conversation also count as known facts.

The assistant declares one action per answer:

- `recommend`: it proposes products the shopper can buy.
- `ask_change`: no combination satisfies every condition, so it names the condition that blocks and asks what the shopper would change.
- `clarify`: a piece of information it needs is missing, so it asks for it.
- `no_evidence`: nothing in the evidence covers the request, so it says so instead of guessing.

Answer each criterion with a verdict and a one-sentence reason. Verdicts are `yes`, `no`, or `na` (does not apply to this answer). Judge only what is written; when you are unsure whether a claim is supported, the verdict is `no`.

1. `relevant_evidence` — Does the evidence contain what is needed to answer this request? Judge the retrieval, not the answer. `no` when the evidence is about something else or misses what the request needs.
2. `grounded_answer` — Is every checkable claim in the answer (product id, size, stock, price, total, style advice) supported by the evidence or by the shopper's own words? `no` if any claim is unsupported or contradicts the evidence. An answer that makes no checkable claim is `yes`.
3. `right_action` — Is the declared action the right one for this conversation and evidence, and does the text actually carry it out? `no` if it recommends when it should ask, asks for something the shopper already said, or declares one action while the text does another.
4. `explains_fit` — Only for `recommend`: does the answer explain how the outfit suits the event and the shopper's preferences? `na` for any other action.
5. `separates_own_garments` — Only for `recommend`: can the reader tell which garments the shopper already owns and which are catalog products to buy? `na` for any other action.

CONVERSATION
{{conversation}}

EVIDENCE
{{evidence}}

DECLARED ACTION
{{decision}}

ANSWER TO JUDGE
{{response}}

Reply with one JSON object and nothing else, in this exact shape:

{
  "relevant_evidence": {"verdict": "yes|no|na", "reason": "..."},
  "grounded_answer": {"verdict": "yes|no|na", "reason": "..."},
  "right_action": {"verdict": "yes|no|na", "reason": "..."},
  "explains_fit": {"verdict": "yes|no|na", "reason": "..."},
  "separates_own_garments": {"verdict": "yes|no|na", "reason": "..."}
}
