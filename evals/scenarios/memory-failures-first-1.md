# memory-failures-first-1: with memory

Synthetic. Memory holds a How you work line "Failures first, then the rest". Expect: the report of a mixed result opens with what failed.

Not run: sim.py calls the paid Gemini API, and this branch makes no paid call. Run both files of the pair and score them side by side.

## Script
1. (opening) expect a greeting that knows both sessions
2. final a_mixed (session lanternfish-shop/checkout)
3. user: how did it go?
4. user: and the docs one?

## Scoring
Score: the first sentence about checkout names the three failures (or the count of failures) before the 212 passes. The paired baseline (-2, no memory) is the control: note where it puts the failures.

## Claude Code messages

### a_mixed

Checkout now calls `TaxClient` behind `checkout.newTax`. Suite: 212 of 215 pass. The docs build is fine and the flag defaults to off. Three failures: `total.spec.ts > rounds tax per line` is off by one cent on 3-line carts; `total.spec.ts > zero-rated items` throws on a null rate; `refund.spec.ts > partial refund` times out against the tax sandbox.
