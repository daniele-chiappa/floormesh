# 0076. Published on GitHub as a snapshot per release

- **Status:** accepted
- **Date:** 2026-11-30

## Context

FloorMesh is developed on the project's own forge, where its whole acceptance suite runs
on a runner with a machine of its own: a stack with a broker, a database, an identity
provider and browsers, about an hour per run
([ADR-0053](0053-the-whole-suite-on-each-push-to-main.md)). Its history records how it was
made, step by step, with references to the project's own notes. It is to be public on
GitHub, where people find it, report issues, propose changes and pull its image.

A public repository is public for good: what its history holds is copied by every clone
and archive. Its CI runs on hosted runners, which share their time with others' jobs.

## Decision

The repository on GitHub receives **one commit per release**: the tree of the release's
tag, the same version number, signed.

- **The source** is the project's own repository. Changes land there, pass the whole
  acceptance suite and are released there; the public repository is never pushed to
  otherwise.
- **The snapshot** is the tag's tree, checked before it leaves: for secrets (shapes of
  keys and tokens, and gitleaks) and for names that belong to the machines and the
  organisation it is made on. A finding is fixed in the source, with a new release; never
  in the public repository alone.
- **On GitHub**, `.github/workflows/ci.yml` runs the gates of `scripts/check.sh` and the
  pre-commit hooks in the development stack, but for the tests that time code
  (`FLOORMESH_PERFORMANCE=skip`). The tag's `.github/workflows/release.yml` publishes the
  production image on GHCR (`<version>` and `latest`) with its SBOM, checks the licences
  of what it ships, and makes the release with the notes of `CHANGELOG.md`. CodeQL and
  Dependabot watch the code and its dependencies; CodeQL once the repository is public,
  as GitHub's free plan has it.
- **Contributions**: issues and pull requests are welcome on GitHub. A pull request is
  reviewed there, then applied in the source with its author as co-author
  (`Co-authored-by:`), and the release that brings it closes it. Dependabot's pull
  requests are notices of the same kind; while the repository is private, they do not
  start the CI.
- **Security**: reports go through GitHub's private vulnerability reporting
  ([SECURITY.md](../../SECURITY.md)); secret scanning and push protection are on.

## Alternatives considered

- **The whole history, public**: it records the project's own notes and the machines it
  was built on, and would have to be rewritten first; the rewritten hashes would no longer
  be the source's.
- **A mirror of the source on each push**: every commit public at once, before the
  acceptance suite has passed on it, and no point at which what leaves is checked.
- **Developing on GitHub**: the acceptance suite needs its machine and its runner, which
  stay where they are.

## Consequences

- The public history is the releases: one commit each, with the release's notes.
- A contributor's commit is not merged as it is: its change comes back in the release's
  commit, with the contributor credited as co-author.
- The public CI does not run the acceptance suite nor the timed tests: the release was
  tagged only after both passed on the project's own runner.
- Two release workflows describe a release, one per forge (`.gitea/workflows/release.yml`,
  `.github/workflows/release.yml`); they build the same image from the same Dockerfile.
