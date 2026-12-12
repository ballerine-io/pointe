# Withdrawn: the conversational benchmarks of 2026-11-23

Five benchmarks were published here on 2026-11-23 and withdrawn on 2026-11-25: Humanity's Last Keystroke (HLK),
Spoken Identifiers, Spoken Actions and False Approval, Session Routing, and Barge-in and Time to a Correct Answer.
Their pages and raw rows are no longer in the repository. Do not cite their numbers.

Why they were withdrawn:

- They measured a Pointe build that is not public, so nobody can check out what was measured.
- The Pointe reruns after the fixes heard different audio from the reference arms, and the arms ran hours apart.
- Runs were stopped without a rule written first.
- Each benchmark had scorer faults of its own. HLK passed tasks that never reached the agent and named its trap items
  in the agent's folder. Spoken Actions scored a false "approved" as correct. Barge-in left unanswered items out of its
  median. Routing's baseline prompt restated the dataset's rules. Identifiers was tuned on its own test items.

The harnesses stay in `bench/conversational/`. HLK was fixed and run again for release 0.8.5; the other four were not
run again. The current results: [docs/benchmarks/README.md](../../README.md).
