# NEXUS CADground companion

Upstream: https://github.com/flatlogic/cadground (GPL-3.0-only). No upstream source copied.

Run separately with Node.js 24: `npx cadground@latest`. Keep its browser workspace open. Connect a compatible external agent with the MCP configuration in this directory. The existing NEXUS Groq/Gemini HTTP review endpoints are not MCP clients yet.

Use a calibrated GLB/PLY/PCD/E57 scan or STEP/IFC model. Verify scale and alignment before measuring. CADground can reconstruct editable geometry and export STEP, GLB, STL and CADground JSON. NEXUS JSON is not the CADground JSON format. Do not import it as such.

For phone access, a separate authenticated hosted service is needed; do not expose the local MCP or project server publicly. Current Render Python service does not run CADground. Follow upstream deployment and licensing requirements. Structural safety is not established by scan measurements.
