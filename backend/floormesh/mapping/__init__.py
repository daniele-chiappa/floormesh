"""Site map pipeline: importers (SVG, DXF, DWG), layer rules, generators, primitives.

Turns CAD/vector sources into renderer-neutral primitives per floor. Importers
and generators are pluggable via the ``floormesh.importers`` and
``floormesh.generators`` entry point groups.
"""
