# floormesh (backend)

Python backend of [FloorMesh](../README.md): entity model, connectors, map
pipeline, widgets, views, auth and the REST/GraphQL/WebSocket API.

```sh
uv sync                       # create .venv and install dependencies
uv run floormesh db upgrade   # apply migrations (needs FLOORMESH_DATABASE_URL)
uv run uvicorn floormesh.api.app:create_app --factory --reload
uv run pytest                 # tests
uv run ruff check . && uv run ruff format --check .
uv run mypy                   # strict type checking
uv run lint-imports           # module boundary contracts
```

See [docs/architecture.md](../docs/architecture.md) for the module map.
