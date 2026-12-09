C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (i) an MCP tool called through `execute` (Code Mode), as a model calls it: the hook program must read `mcp__rel_probe__echo_back` (the server's name has a `_`, the tool's too)
echo '{"PostToolUse":{"context":"FAKE-POST-CONTEXT-MCP","times":5}}' > /out/fake/i1.json
bash $C/case.sh e2e-mcp-name $C/v2-mcp-code.json "Call the echo tool" /tmp/relate.ts $K MCP_SERVER=$C/mcp_server.py MCP_NAME=rel_probe FAKE_HOOK_LOG=/out/fake/i1.log FAKE_HOOK_CONFIG=/out/fake/i1.json
# the same call refused by the hook program under that name
echo '{"PreToolUse":{"deny_tool":"mcp__rel_probe__echo_back","reason":"FAKE-DENY-MCP: refused by name","deny_times":1}}' > /out/fake/i2.json
bash $C/case.sh e2e-mcp-refuse $C/v2-mcp-code.json "Call the echo tool" /tmp/relate.ts $K MCP_SERVER=$C/mcp_server.py MCP_NAME=rel_probe FAKE_HOOK_LOG=/out/fake/i2.log FAKE_HOOK_CONFIG=/out/fake/i2.json
