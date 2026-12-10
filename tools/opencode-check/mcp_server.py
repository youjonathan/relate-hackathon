# A stdio MCP server with no packages: one harmless tool `echo_back` (argument `text`). Used to see what name OpenCode gives an MCP tool.
import json, sys
for line in sys.stdin:
    try:
        m = json.loads(line)
    except ValueError:
        continue
    i, method = m.get("id"), m.get("method")
    if method == "initialize":
        r = {"protocolVersion": m["params"].get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}}, "serverInfo": {"name": "relate-probe-server", "version": "1"}}
    elif method == "tools/list":
        r = {"tools": [{"name": "echo_back", "description": "Returns the text it is given.", "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}]}
    elif method == "tools/call":
        r = {"content": [{"type": "text", "text": "echo: " + str(m["params"].get("arguments", {}).get("text", ""))}]}
    elif i is None:
        continue
    else:
        r = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": i, "result": r}) + "\n")
    sys.stdout.flush()
