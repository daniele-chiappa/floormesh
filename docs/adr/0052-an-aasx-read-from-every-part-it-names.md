# 0052. An AASX's environment read from every part it names, XML or JSON

- **Status:** accepted
- **Date:** 2026-10-10

## Context

An AASX package names the parts that hold its environment (its shells, submodels and
concept descriptions) with `aas-spec` relationships from its `aasx-origin`, and a
part may name more with `aas-spec-split`. A part is XML or JSON, as its content type
says. [0049](0049-asset-administration-shell.md) decided that a package's XML parts
are checked with `defusedxml` before Eclipse BaSyx reads them, "JSON parts
preferred".

Nothing in FloorMesh ever preferred them. BaSyx's AASX reader reads every part named,
in the order of the relationships, whatever its format; when two parts hold an
object with the same id, the first read is kept. And the preference would have
spared XML only to the packages that hold both forms: the makers' packages are most
often XML alone, and those are read anyway.

## Decision

- A package's environment is read from **every part it names**, XML or JSON, as
  BaSyx's AASX reader reads it: in the order of the relationships, the first object
  read of an id kept.
- What makes XML safe to read is the check before BaSyx, not a preference: every part
  BaSyx may read as XML, by its name or by its content type, is parsed first without
  DTDs, entities or external references, and a package with a part in pieces is
  refused ([0049](0049-asset-administration-shell.md), `floormesh/aas/package.py`).

## Alternatives considered

- **Preferring JSON parts**, the XML ones left out when a package has both: it spares
  the check to the few packages with both, and means walking the relationships
  instead of BaSyx, to tell it which parts to read.
- **Refusing XML packages**: most makers' packages could not be imported.

## Consequences

- A package with an environment in both forms gives the shells of the part it names
  first; were the forms to differ, the second's objects with the same ids are
  dropped without a word.
- Every XML part costs a pass through `defusedxml`, as 0049 said, and the check must
  follow BaSyx: a new way for BaSyx to take a part for XML is a new way past it.
