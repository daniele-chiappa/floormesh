# 0044. Layer rule patterns run by RE2

- **Status:** accepted
- **Date:** 2026-10-06

## Context

A layer rule's `match`, and a DXF source's `blocks_as_points`, are regular
expressions that editors write ([maps.md](../maps.md#layer-rules)). Python's `re`
backtracks: a pattern such as `^(a+)+$` takes time exponential in the length of a
layer name it does not match, and a build would hold its worker thread, and the
draft's preview, for as long. A length limit (200 characters) and the need to be an
editor were the only guards.

## Decision

- Patterns are compiled by **RE2** (`google-re2`, BSD-3-Clause), whose matching
  time is linear in the text, through `floormesh.mapping.patterns` (compiled once,
  RE2's own logging off).
- A pattern RE2 does not accept is **refused** when the manifest is validated, with
  RE2's reason, and a word when it is lookaround or a backreference. There is no
  fallback to `re`: a fallback would bring back the patterns this is meant to keep
  out.
- Everything else in Python's syntax used by the manifests stays as it was: named
  groups (`(?P<type>…)`), inline flags (`(?i)`), classes, anchors.

## Alternatives considered

- **A time limit on `re`.** Python cannot interrupt a regular expression; a thread
  or process per match costs more than the match.
- **Fallback to `re` for what RE2 refuses.** Keeps every pattern working, and the
  risk with it.
- **A stricter syntax of our own** (globs). Loses named groups, which turn
  `zone:danger` into a parameter.

## Consequences

- `\w`, `\d` and `\s` match ASCII only (Python's are Unicode): a layer named with
  accented letters needs `[^:]+` or a class of its own.
- Manifests with lookaround or backreferences stop validating; none of the
  examples or tests used them.
- The rule tester in the map's draft (`POST /api/mapping/layer-rules/test`) uses
  the same patterns as builds.
