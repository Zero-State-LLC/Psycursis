# Additive 75-tool surface and lean `cua` profile

We keep `len(TOOL_DEFINITIONS) == 75` locked across both repos instead of adding new top-level MCP tools for the 2027 platform capabilities. New capabilities (Seat Fabric, Spatial Graph, Taint Firewall, Receipt Chain, Shadow Capture, Cognitive Cascade, Multiplayer Rooms, Colleagues) attach as additive parameters/actions on existing tools, delegate HTTP routes (`/rooms/*`, `/control/receipts`, `/control/colleagues`, `/control/seats`), and CLI verbs, plus a lean 12-tool `cua` profile.

## Considered Options

- **Add 15–20 new MCP tools:** Breaks the Pawl ratchet (`mcp_tool_count == 75`) and bloats every agent's system prompt context.
- **Additive actions + lean `cua` profile (chosen):** Preserves backward compatibility, respects both repos' protected catalog/ratchet gates, and cuts agent tool-schema overhead for desktop/CUA tasks.
