"""HTTP surface: REST, GraphQL and WebSocket.

The only layer allowed to depend on the web framework; it wires domain modules
to transport and never holds domain logic itself.
"""
