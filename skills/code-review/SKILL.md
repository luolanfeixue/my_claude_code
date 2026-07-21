---
name: code-review
description: Checklist for reviewing code changes (correctness, security, readability)
---

# Code Review Checklist

When reviewing code changes, check the following items in order:

## 1. Correctness
- Does the code do what the PR description claims?
- Are edge cases handled (empty input, null values, boundary conditions)?
- Are error cases handled or explicitly ignored with rationale?

## 2. Security
- Are inputs validated before use?
- Are SQL queries parameterized (no string concatenation)?
- Are secrets / API keys hardcoded? (block)
- Is the new code path covered by authentication / authorization checks?

## 3. Readability
- Are function names and variable names self-explanatory?
- Are magic numbers replaced with named constants?
- Is the cyclomatic complexity reasonable (< 10 per function)?

## 4. Tests
- Are new code paths covered by unit tests?
- Are failure cases tested, not just the happy path?
- Is the test coverage at least as high as before the change?

## Output format

End your review with one of:
- LGTM - looks good to merge
- REQUEST CHANGES - list specific items that must be fixed
- COMMENT - non-blocking suggestions only
