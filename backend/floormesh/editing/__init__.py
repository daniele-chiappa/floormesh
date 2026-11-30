"""The map editor's operations on a sketch, in Python as in its TypeScript engine (ADR-0060).

The MCP server makes with them what people make in the editor: features drawn as a
preset, elements of the drawings converted, copies and rows of racks. Both languages
pass the same test vectors (`contracts/editing/`), so that a change made by an agent
and one made in the editor come out alike.
"""
