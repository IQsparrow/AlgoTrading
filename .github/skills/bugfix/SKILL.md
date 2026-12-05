---
name: bugfix
description: "Recipe for fixing a bug safely: reproduce, failing test, fix, regression check."
---
# Bugfix

1. Reproduce and write down the exact steps and the wrong vs expected result.
2. Find the root cause (not the symptom). Say it in one sentence.
3. Write a test that fails because of the bug.
4. Fix at the root, in the shared helper if backtest and paper both use it.
5. The test passes; full suite still green. If a result hash changes, say so and why.
6. Check for the same bug elsewhere (search for the pattern).
7. Report with `verify-and-report`.
