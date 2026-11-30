"""`python -m floormesh_agent`: the agent service on `FLOORMESH_AGENT_PORT` (8100)."""

import uvicorn

from floormesh_agent.app import create_app
from floormesh_agent.settings import Settings


def main() -> None:
    settings = Settings()  # from the environment
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, ws_max_size=1 << 20)


if __name__ == "__main__":
    main()
