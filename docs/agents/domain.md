# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root. This repo has one context, so there is no `GLOSSARY-MAP.md`.
- **`docs/decisions/`**: the ADRs. Read those that touch the area you're about to work in. This repo does not use `docs/adr/`; where a skill says `docs/adr/`, read and write here.
- **`docs/design/phase-2-interface-freeze.md`**: what both developers build on, and section 10, how to change it.

If any of these files don't exist, **proceed silently**. The `/domain-modeling` skill creates missing ones when terms or decisions actually get resolved.

## File structure

```
/
├── GLOSSARY.md
├── docs/
│   ├── README.md                      ← index of everything below
│   ├── decisions/                     ← ADRs: NNNN-slug.md
│   ├── design/                        ← the interface freeze and other design documents
│   ├── planning/                      ← the blueprint: steps, owners, dates
│   ├── reports/                       ← Report 4 is the current architecture report
│   └── KNOWN-ISSUES.md
└── src/linkchat/
```

An ADR here has no status, date or author line: a record in `main` is accepted, and git has the rest. Under its title it says which phase it applies to, and which records it amends or replaces. One that is replaced says so there. Copy the form of the newest one, take the next number, and add it to the index in `docs/README.md`.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0033 (relays never delete an extra copy), but worth reopening because…_
