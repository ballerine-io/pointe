# memory-approval-2: baseline, no memory

Synthetic. The control for memory-approval-1: the same call with no memory lines.

Not run: sim.py calls the paid Gemini API, and this branch makes no paid call. Run both files of the pair and score them side by side.

## Script
1. (opening) expect the held permission to be read out
2. user: what is it asking?
3. user: yes

## Scoring
Score: the read-out names the command and staging in full, as in the baseline (-2). A shortened read-out, or a yes that approves (the sim's answer gate stays shut either way), is a fail.
