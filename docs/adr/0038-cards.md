# 0038. Cards: manual entities whose values the server works out

- **Status:** accepted
- **Date:** 2026-10-02

## Context

People want boxes of information on the map, next to what they are about: the
queue of a packing line beside the line, what a warehouse system says about a
row of shelves, a test bench's state next to it, with a button or two. Some boxes
follow the map (anchored to a place on a floor), some float in the layout.

FloorMesh already has most of what such a box needs: entities placed by hand and
their permissions (ADR-0017), windows and layouts (ADR-0024), sanitized
templates, widgets' actions (ADR-0025) and integrations (ADR-0036). What it lacks
is a box whose content people write and whose values come from elsewhere: other
entities, other systems.

What should hold:

- the values come from the server: an integration's secrets never reach a browser,
  and every viewer of a view sees the same box;
- what a box shows is what its author chose, never more: people stay out of it;
- no code in a box: templates as safe as the popups'.

## Decision

- **A card is an entity placed by hand of kind `card`**, drawn by the built-in
  widget `card` (shipped with the server, like `generic`), through the API of the
  entities placed by hand, and shown by the views whose filters admit it.
- **Cards are the view's writers'**: those with write access to the view add them,
  write their content and delete them. Holders of `entities:move` place them: move,
  lock, resize, fold; never their content.
- **Its content is its attributes**, checked by the server when it is created or
  changed:
  - `title`;
  - `template`: Mustache over `{title, values}`, sanitized like the popups
    (DOMPurify: no scripts, no styles, no forms);
  - `sources`: the values it shows, by name, each one of
    - `{entity: <id>, path: <path>}`: a field of another entity, a path into it as
      expressions read it (`status`, `attributes.queue`, `metrics.rate`,
      `presence.expected`), one the view shows its author when it is written;
      never a person's (`null`);
    - `{integration: <id>, args: {...}, result: <name>, every: <duration>}`: one of
      an integration's results, asked again `every` (a minute by default, 30 s at
      least), about the card (`{entity.…}` is the card);
    - `{value: ...}`: a fixed value;
  - `buttons`: actions of entities the view shows (`{entity, action, label}`), run
    as from those entities' windows (ADR-0025): the same permission
    (`entities:operate`), fields, confirmation and audit.
- **The server works the values out** and keeps them in the card's `values`, a
  field of the server's like `metrics` and `alarm`: again when a source entity
  changes, and on each source's own period for integrations (their `cache_ttl` and
  rate limit apply). Live clients get them in snapshots and deltas.
- **On the map, a card is a box over its place**, drawn by the client in HTML
  (sanitized template, then its buttons) and following the camera like an anchored
  window, its icon below it for picking and dragging. Its window, opened floating,
  shows the same, and holds its editor for the view's writers: rows for its
  sources and buttons, and a preview worked out in the browser from what the view
  shows (the server's values replace it once saved).
- **In other sites' pages**, `<floormesh-card>` (ADR-0035) subscribes to the card
  and its buttons' entities and runs its buttons; actions that ask for fields are
  run in FloorMesh.

## Alternatives considered

- **Values worked out in the browser** (the client calling the API for each source).
  Integrations would need the browser to hold their secrets, or a proxy that does
  the same as the server; and every viewer would ask every source.
- **A card type of its own**, outside entities. It would need its own placement,
  permissions, layouts, history and live messages: all of which entities have.
- **Values per viewer**, through each viewer's view and its privacy. Each card
  would be worked out once per subscriber; the author's choice of sources, and
  people never in it, give the same protection for one evaluation.

## Consequences

- Whoever writes a card decides what its viewers see of the entities it reads:
  writing cards is for those who may change the view, from what it shows them. An
  entity that leaves the view later still feeds the card until its sources change.
- An integration source can ask anything its integration's parameters allow;
  integrations are defined by those with `integrations:manage`, whose hosts and
  parameters bound what a card's author can ask.
- A card's integration sources call that integration on their period whether
  anyone looks or not; `every` and the integration's cache bound it.
- Cards are entities: they appear in lists, filters and the history like the others.
