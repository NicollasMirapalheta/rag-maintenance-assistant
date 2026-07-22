# Industrial Maintenance RAG Assistant — Project Documentation

Design documents written **before** the code. The goal is to lock down stack, environment, and
architecture decisions while changing them is still cheap.

| # | Document | What it answers |
|---|---|---|
| 00 | [Stack and decisions](00-stack-and-decisions.md) | Which language, which frameworks, which versions, what was rejected and why |
| 01 | [Local environment](01-local-environment.md) | What is on the machine, what is missing, **disk budget**, install order |
| 02 | [Architecture](02-architecture.md) | Components, data flow, database schema, API contract, chunking and citation strategy |
| 03 | [Scope and phases](03-scope.md) | Corrections to the original plan, reordered phases, API cost estimate |
| 04 | [Open decisions](04-open-decisions.md) | What is settled, what still needs a call |

## Conventions

- **Language:** everything in English — documentation, code, commits, README. This repository is
  a portfolio piece; a reviewer should never hit a language barrier.
- **Commits:** Conventional Commits, spread across the weeks. "Commits distributed over time,
  not a single dump" is an explicit acceptance criterion.
- **Versions:** these documents record the *target* version. The *resolved* version lives in
  `uv.lock` and `package-lock.json`, which are the source of truth.

## Origin

Refinement of `Plano_Projeto_1_Assistente_RAG_Industrial.md`. That plan remains valid as the
problem statement; wherever these documents disagree with it, the divergence is recorded
explicitly in [03-scope.md](03-scope.md).
