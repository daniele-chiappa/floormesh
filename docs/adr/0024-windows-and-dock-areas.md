# 0024. Entity windows and dock areas of our own, laid out per viewer and per view

- **Status:** accepted; what events open by themselves: [ADR-0043](0043-popups-events-open.md)
- **Date:** 2026-09-28

## Context

A click on an entity opens its popup, one at a time, pinned above the entity:
it follows the entity on every frame (`engine.project`), and the next click
replaces it. A control room watches several things at once: three sirens, the
bench that slowed down, the alarm list. People want to keep popups open where
they put them, while the map moves and the entities with it, and to line them
up at the sides of the map, in a column or as tabs. Iteration 9 also brings
tool panels (places, alarms, roll call) that need the same room.

## Decision

- **The current popup and kept windows.** A click opens the entity's popup,
  the **current** one: anchored on its entity as before, or already floating
  when the viewer prefers (remembered by the browser). **Detach**, or dragging
  it by its header, keeps it: a floating window that stays where it is put,
  resizable from its corner, until closed. The next click opens a new current
  popup; `Esc` closes only that one, and an event's `auto_open` only ever uses
  it. An entity with a kept window raises it when clicked again. At most 12
  windows are kept.
- **A window is a live panel of its entity.** The widget's template, what the
  entity contains, the slots' problems and the actions, rendered again only
  when the entity or its contents change. Hovering a window rings its entity
  on the map (`engine.highlight`, over the selection), **Locate** centres the
  map on it. A window whose entity leaves the view (filters, privacy, removal)
  keeps what it showed last, greyed, and says so; replaying, windows show the
  instant replayed. When the view is no longer the viewer's to see, every
  window closes.
- **Dock areas** at the left, right and bottom of the map hold windows and
  tool panels in a column (stacked, collapsible, in any order) or as tabs.
  Each viewer's layout of a view (windows, areas, sizes) stays in their
  browser; a view may carry a **default layout** (`ViewSpec.layout`), which
  share links and embeds use too. A default layout names entities by id and
  never people.
- **Plain state and native events.** The window set is a plain class held in
  a Vue `reactive` (`lib/windows.ts`); dragging uses pointer events on the
  window's header, resizing CSS `resize`. Windows live over the map, below the
  toasts; the map's canvas never sees their gestures.

## Alternatives considered

- **Browser windows** (`window.open`): useful on a second screen, but they lose
  the link with the map (ringing, locating), browsers block them, and each
  needs its own connection. Possible later, for a dock area on another screen.
- **A docking library** (Golden Layout, dockview): heavy, with its own state
  model and look, for what three areas in a column or tabs need.
- **Several anchored popups**: they cover the map and move with it; what
  people asked for is the opposite.

## Consequences

- Up to 12 panels render templates: each renders again only when its entity
  (or what it contains) changes.
- The acceptance suite finds the current popup as before
  (`.entity-popup.popup`); kept windows are `.entity-window.kept`.
- Tool panels of later steps (places, alarms, roll call) are written as panels
  a dock area can hold, not as side panel tabs; the side panel stays as it is.
- Gestures must stay apart: a window's header drags the window, the map drags
  the map and the entities.
