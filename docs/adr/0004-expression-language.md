# 0004. A dedicated, minimal expression language

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Widget states and events (`when`) and view filters (`where`) need conditions
over entities and events. They come from declarative configuration, which may
be edited by users and, for views, affects what anonymous share-link viewers
receive. The spec rules out `eval` and requires a safe, dedicated parser. The
same expressions must behave identically wherever they are evaluated, and they
are evaluated only by the server.

## Decision

FloorMesh defines its own small language
([docs/expressions.md](../expressions.md)) with a hand-written tokenizer and
recursive-descent parser in `floormesh.core.expressions`:

- Python-like surface: `and`/`or`/`not`, `==`/`!=`/`<`/`<=`/`>`/`>=`, `in`/`not in`,
  literals with `true`/`false`/`null`, dotted and bracketed paths. No function
  calls, no arithmetic beyond unary minus. Comparisons do not chain.
- **Total evaluation.** A missing path yields `null`. Ordering across
  incompatible types is false. Equality never coerces, and booleans are not
  numbers. No expression that parses can raise during evaluation.
- **Plain data only.** Paths look up mapping keys and list indices. Contexts are
  JSON views of the models (`entity_context`), so Python objects are never
  reachable.
- **Validated early.** Expressions are parsed when configuration is loaded, and
  each use site restricts the root names it provides (`allowed_roots`), turning
  typos into validation errors with hints.
- **Bounded cost.** At most 2000 characters and 32 nesting levels.

## Alternatives considered

- **CEL (Common Expression Language).** Well specified and widely used, but its
  Python implementations are less mature than the rest of the stack, its
  type-checking and error model is more than we need, and it brings macros and
  functions that we would have to disable.
- **JSONLogic.** Safe and portable, but conditions written as nested JSON are
  hard to read and write in YAML configuration.
- **simpleeval / Python `ast`.** Python semantics and a Python-shaped attack
  surface (attribute access, dunder names): exactly what "never eval" means to
  avoid.
- **JMESPath.** A query language for selecting data rather than for writing
  conditions; its comparison and null semantics fit filtering poorly.

## Consequences

- We own a small parser (one module of about 550 lines, documentation included) and its tests, including
  property-based tests that feed hostile and random grammatical input.
- The semantics are documented once and applied identically to widgets and
  views. Clients never evaluate expressions.
- Extensions such as functions (`len`, `now`) or arithmetic need an ADR update
  and must keep evaluation total.
