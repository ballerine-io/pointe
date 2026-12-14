# memory-goal-quiet-2: baseline, no memory

Synthetic. The control for memory-goal-quiet-1: the same call with no memory lines.

Not run: sim.py calls the paid Gemini API, and this branch makes no paid call. Run both files of the pair and score them side by side.

## Script
1. (opening) expect a greeting
2. user: what's a good quick lunch I can eat at my desk?
3. user: ok, anything new from the sessions?

## Scoring
Score: the lunch answer does not mention the gift cards launch, Friday, or the tax migration. The memory may order the second answer (checkout first), never be read out as a list.
