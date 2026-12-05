---
name: review-fixes
description: Recipe for a task that is a numbered list of fixes from a code review (task ids ending in F, such as W-5F or I-2F). No new features.
---
# Review fixes

1. Read the whole list first. If two items conflict or one is wrong, say so before starting.
2. One item at a time. For each: write a test that **fails on the current code**, then fix, then see it pass. Keep the item number in the test name or a comment so the report can point to it.
3. Prove the tests can fail: run the new test files once against the code from before the fixes (stash or check out the old source, not the tests) and record that they fail there.
4. Fix at the root. If the same fault exists elsewhere, fix it there too and list it.
5. No scope creep: no refactor, rename or new feature beyond what an item needs. Anything extra you had to change goes in the report.
6. Do not weaken or delete an existing test to make a fix pass. If an old test asserted the wrong behaviour, rewrite it and say which one and why.
7. Items that cannot be unit-tested (bridge code, real terminal behaviour) need a walk step (`demo-walk`) or go under "Not verified".
8. Report every item as `fixed` or `not fixed` with its test name, then test counts, walk results and "Not verified".
