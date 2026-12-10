# V2 probe, part 6b: an MCP tool called the way a model really calls it, through `execute` (Code Mode). The server is named with an underscore on purpose.
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p6-mcp-code $C/v2-mcp-code.json "Call the echo tool" $P MCP_SERVER=$C/mcp_server.py MCP_NAME=rel_probe PROBE_LIST=1
