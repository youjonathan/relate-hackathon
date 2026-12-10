# V2 probe, part 6a: what an MCP tool is called when execute.before / execute.after see it. Two servers named differently, to tell the server's name from the tool's.
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p6-mcp $C/v2-mcp.json "Call the echo tool" $P MCP_SERVER=$C/mcp_server.py MCP_NAME=relateprobe
