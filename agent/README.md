# floormesh-agent

The agent of FloorMesh's map editor ([ADR-0071](../docs/adr/0071-an-agent-in-the-map-editor.md)):
a small service that runs Claude Code through the Claude Agent SDK, with FloorMesh's MCP
server as its only tool, one conversation a WebSocket from FloorMesh's backend
([contracts/agent-protocol.md](../contracts/agent-protocol.md)). With
`FLOORMESH_AGENT_SCRIPT` it plays a script instead, for tests.

Claude Code is Anthropic's, under its terms: build the image yourself and run it with your
own credentials. How, and the settings, are in [docs/agent.md](../docs/agent.md).

```sh
docker build -t floormesh-agent agent/
```
