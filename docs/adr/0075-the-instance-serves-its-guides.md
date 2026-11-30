# 0075. The instance serves its guides

- **Status:** accepted
- **Date:** 2026-11-27

## Context

The guides of `docs/` explain what the pages do, but no page pointed to them: a person
drawing a map or editing a view had nowhere to ask what a field means. The repository's
guides live on its forge, an address the instance does not know and that a plant's
network may not reach; a guide read there may also be of another version than the one
installed. The production image already carried three guides, for the agents that read
them through the MCP server ([ADR-0060](0060-an-mcp-server-for-maps.md)).

## Decision

The instance serves its own guides, and the web client shows them.

- **What.** All of `docs/*.md` and the decisions of `docs/adr/` (not their template), as
  the image carries them in `/opt/floormesh/docs` (`FLOORMESH_DOCS_DIR`): some 1.4 MB.
  With the decisions in, every link between the guides leads somewhere.
- **The API.** `GET /api/help` lists them, the guides then the decisions, each with the
  title of its first heading; `GET /api/help/{name}` gives one's Markdown
  (`views`, `adr/0074-the-interface-in-more-languages`). A name is one of the folder's
  listing, so nothing else can be read. For whoever signed in, as the rest of the
  interface: an instance exposed to the Internet does not say its version to anyone.
- **The page.** `/help` lists the guides; `/help/<guide>#<section>` shows one, rendered in
  the browser with `marked` and cleaned with DOMPurify (both already dependencies), with
  its sections beside it, and opens at the section its address names. Headings get
  GitHub's anchors, so that the guides' own links (`embedding.md#their-language`) work
  unchanged; a link to a file the instance does not serve (the repository's code) stays as
  text, and nothing is loaded from elsewhere.
- **The «?».** `HelpLink` puts a «?» beside a section or a panel, which opens its guide's
  section in a new tab, so that what is being edited stays as it is. A test reads `docs/`
  and fails when a «?», or a link between guides, leads to a guide or a section that is
  not there.
- **English.** The guides are in English; in another language the page says so, and
  marks them `lang="en"`.

## Consequences

- The help is the version installed, and works without the Internet.
- A heading renamed in a guide breaks the «?» that point to it: the test says which.
- The image grows by some 1.4 MB.
- Translating the guides is another matter: the page would then pick the person's
  language's, falling back to English.
