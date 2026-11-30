# 0029. Walking routes on a mesh of the grid's rectangles, pulled taut

- **Status:** accepted
- **Date:** 2026-09-29

## Context

[ADR-0028](0028-walking-routes.md) searched routes with A\* on the grid of
0.25 m cells (eight directions, never cutting a corner), then pulled them
straight. It rejected a navigation mesh as much more code for the same routes
at a shop floor's scale. Iteration 9's performance criterion (a route across
200 m by 100 m in under 50 ms) proved that wrong: on a warehouse that size,
with rows of racks and cross aisles (320,000 cells), the search took 1.2 s and
the pulling another 0.6 s. The islands (a search of their own over every cell)
took 0.4 s more each time a floor was published.

## Decision

- **The grid stays**: the walkable area is still laid on 0.25 m cells, with
  the same obstacles, clearance, doors, snapping and checks as before. The
  grid is what the rest of FloorMesh reads (islands, nearest cells, checks).
- **Its walkable cells are joined into rectangles**: runs of cells along a
  row, stacked while the next rows repeat them. Two rectangles meet where one
  sits on the other with at least a cell in common, which is an opening
  between them. They never meet at a corner alone, so a route never cuts
  one, as before. The mesh is built with the grid, once for each map version.
- **A route is an A\* search over the rectangles**. Each rectangle is
  reached where the way enters its opening, and the route then goes through
  the openings found, pulled taut (the funnel algorithm). Rectangles are
  convex, so the taut way stays within them, on the walkable area. An opening
  is taken from the middle of its first cell to the middle of its last: a
  cell's corner may be half a cell off the walkable area (in a door's jamb, as
  the acceptance suite found on 2026-10-05), its middle never is. Where a
  way enters an opening is a guess. Two searches are made: one enters where
  the straight line to the goal crosses the opening, the other hedges halfway
  towards the opening's nearest point. The shorter route is kept.
- **Routes keep a body's width from the edges.** A second mesh is built
  from the cells whose eight neighbours are walkable. A route goes by it, a
  cell in from walls, racks and the walkways' edges, as the grid's pulling
  used to keep it. A route squeezes through a passage narrower than that (a
  narrow door) only when going round would be more than 5% longer.
- **Islands** are the connected parts of the mesh, numbered as before
  (largest first, ties by the first cell in row order).

## Alternatives considered

- **A faster grid search** (jump point search, a coarser grid): the search
  would still be in Python over hundreds of thousands of cells. A coarser
  grid loses doors and narrow aisles.
- **A visibility graph** of the obstacles' corners: exact, but it is quadratic
  in the corners. Walkways drawn at an angle give hundreds of them, as grid
  steps.
- **An exact any-angle search on the mesh** (Polyanya): optimal, but several
  times the code. The two searches above are within a few percent of the
  best routes (below).
- **A compiled library** (SciPy, scikit-image): a heavy dependency, and their
  shortest paths over a whole grid are not faster than the mesh for one route.

## Consequences

- On the warehouse above, the two meshes (436 rectangles for the full one)
  are built in well under a second, once for each map version. A route, with
  both meshes and both searches, takes about 15 ms, and the islands 3 ms. The
  performance test runs in the unit suite.
- The two searches find the best openings most of the time, but not always.
  Among random obstacles, routes are shorter than the best way in eight
  directions in the median case, and never more than 15% longer (a test says
  so): up to 5% goes to keeping room from the edges. The route found is taut
  within its openings.
- Where a route has to squeeze (the full mesh), it turns at the corners of
  walkable cells. A cell is walkable when its centre is clear, so there it can
  come within about a quarter of a metre of an obstacle.
