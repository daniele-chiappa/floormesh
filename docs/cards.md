# Cards

A **card** is a box of information people put on the map: the queue of a packing
line beside the line, what a warehouse system says about a row of shelves, a test
bench's state next to it ([ADR-0038](adr/0038-cards.md)). Its values come from the
server, worked out from its sources: other entities and integrations.

## A card is an entity

A card is an entity placed by hand of kind `card`, drawn by the built-in widget
`card`, through the same API as the others ([manual-entities.md](manual-entities.md)).
A view shows it when its filters admit kind `card`. Who does what:

| | Write access to the view | `entities:move` on the view |
| --- | --- | --- |
| Add a card (`POST /api/views/{view}/entities`, `"widget": "card"`) | yes | no |
| Change its `title`, `template` or `sources` | yes | no |
| Move it, lock it, change its `size` or `collapsed` | yes | yes |
| Delete it | yes | no |

## Its content

Its attributes hold its content, checked by the server when it is created or
changed:

```yaml
title: Line 3
template: |
  <h3>{{title}}</h3>
  <dl>
    <dt>Queue</dt><dd>{{values.queue}} boxes</dd>
    <dt>Labeller</dt><dd>{{values.labeller}}</dd>
  </dl>
line: 3
sources:
  labeller: { entity: labeller-3, path: status }
  queue:
    integration: wms-queue # an HTTP integration (integrations.md)
    args: { line: "{attributes.line}" } # templates over the card
    result: count # one of its results
    every: 1m # asked again this often (30 s at least)
  shift: { value: Morning }
buttons:
  - { entity: labeller-3, action: restart } # an action of the labeller's widget
  - { entity: agv-01, action: stop, label: Stop the AGV }
```

| Source | Gives |
| ------ | ----- |
| `{entity, path}` | A field of another entity, as expressions read it: `status`, `attributes.queue`, `metrics.rate`, `presence.expected`. The view must show that entity to whoever writes the source; never a person's |
| `{integration, args, result, every}` | One of an integration's results about the card, asked again every `every` (a minute by default); its cache and rate limit apply |
| `{value}` | A fixed value |

`template` is Mustache over `{title, values}`, sanitized when it is drawn like the
popups: no scripts, no styles, no forms. Without a template, a card lists its values.
`size` (`[width, height]` in pixels) and `collapsed` say how it is drawn on the map.

`buttons` (8 at most) run actions of entities the view shows, as their widgets declare
them ([widgets.md](widgets.md#actions)): `entity`, `action` and an optional `label`
(the action's own otherwise). The server checks, when the card is written, that its
writer's view shows that entity and that its widget has that action.

## On the map and in windows

A view draws each card it shows as a box standing over the card's place, on its
floor, in 2D and 3D: it follows pan, zoom and the camera like an anchored window, as
wide as its `size` says and at most as high. Its icon stays below it on the map, and
is what people pick and drag. Each viewer may fold a card to its title (`collapsed`
says how it starts); with the map zoomed out far, every card shows its title only.

**⧉**, or a click on its icon, opens the card's window, floating (the card itself
already stands over its place): the same content and buttons, kept in the viewer's
layout like any entity window
([view definition](views.md#view-definition), `layout`).

A button is offered to people with `entities:operate` on the view, and does what
the same action does in its entity's window: its fields, its confirmation, its
outcome, the audit. One the entity's widget does not offer now (its `when`) is
disabled, as is one whose entity the view does not show now.

## Writing a card

Those who write the view add a card from the toolbar (**Add**, then a click on the
map: it starts as "New card") and write it in its window: **Edit card** opens its
editor, with its title, its template, its sources and its buttons as rows, and a
preview. The preview works the values out in the browser from what the view
shows, an integration's from its last answer while that source stays as it was;
once saved, the server checks the card and works its values out for everyone.
Entity fields offer the view's entities, and a button's action is chosen among
those its entity's widget declares.

## In an intranet page

`<floormesh-card view="production" card="card-1">` shows a card in another site's
page, live, with its buttons ([embedding.md](embedding.md#floormesh-card)).

## Its values

The server keeps a card's values in its `values`, as it keeps its `metrics`: again
when one of its source entities changes, and on each integration source's own
period. Live clients get them with the card, ready to show; a source that has no
value yet (an integration not asked yet, an entity gone) is `null`.

Whoever writes a card decides what its viewers see of the entities it reads, so
cards are written by those who may change the view, from what the view shows them.
A source entity that later leaves the view still feeds the card, until someone
changes its sources.
