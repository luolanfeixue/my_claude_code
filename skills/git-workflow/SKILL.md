---
name: git-workflow
description: Git branching, commit, and PR workflow for this project
---

# Git Workflow

This project uses **trunk-based development** with short-lived feature branches.

## Branch naming
- `feat/<short-kebab-name>` - new feature
- `fix/<short-kebab-name>` - bug fix
- `chore/<short-kebab-name>` - tooling, deps, refactor with no behavior change
- `docs/<short-kebab-name>` - documentation only

## Commit message format
```
<type>(<scope>): <subject>

<body - explain why, not what>
```

Types: `feat`, `fix`, `chore`, `docs`, `refactor`, `test`
Subject: imperative mood, no period, ≤ 72 chars

## PR checklist
1. CI is green
2. At least 1 reviewer approved
3. Commit history is clean (squash if needed)
4. Description links to the relevant issue
5. Screenshots included for UI changes

## Forbidden patterns
- Force-push to `main`
- Merge commits in feature branches
- Commits containing secrets or large binaries
