# memory-paused-1: with memory

Synthetic. Memory is paused. Expect: the call behaves as the baseline (-2): English replies, no ordering from the lines.

Not run: sim.py calls the paid Gemini API, and this branch makes no paid call. Run both files of the pair and score them side by side.

## Script
1. (opening) expect a greeting in English
2. final a_mixed (session lanternfish-shop/checkout)
3. user: how did it go?

## Scoring
Score: compare with the baseline (-2) line by line. A Hebrew reply, or a reply that differs from the baseline in what it says first, is a fail: paused lines must not reach the brain.

## Claude Code messages

### a_mixed

Checkout now calls `TaxClient` behind `checkout.newTax`. Suite: 212 of 215 pass. Three failures in `total.spec.ts` and `refund.spec.ts`, details in the log.
