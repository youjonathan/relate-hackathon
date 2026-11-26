"""Check (c): relate's read-only MCP server (--read-only=live, stdio) follows a store another process is writing."""
import asyncio, json, os, shutil, subprocess, sys, time
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "output", "stores", "c_store")
CLI = os.path.abspath(os.path.join(HERE, "..", ".tools", "relate"))

WRITER = r'''
import relate, sys
c = relate.connect(sys.argv[1])
c.execute("CREATE (:Item {name: 'first'})")
print("ready", flush=True)
for line in sys.stdin:
    name = line.strip()
    if name == "quit": break
    c.execute("CREATE (:Item {name: $n})", {"n": name}); print("added", name, flush=True)
c.close()
'''

def dump(label, res):
    print(f"--- {label}: isError={res.is_error}")
    for c in res.content: print("   ", getattr(c, "text", c))

async def main():
    shutil.rmtree(STORE, ignore_errors=True)
    w = subprocess.Popen([sys.executable, "-c", WRITER, STORE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        print("writer:", w.stdout.readline().strip())
        params = StdioServerParameters(command=CLI, args=["serve", "--mcp", "stdio", "--database", STORE, "--read-only=live"],
                                       env=dict(os.environ, DO_NOT_TRACK="1"))
        print("server command:", CLI, *params.args)
        async with stdio_client(params) as (r, wr):
            async with ClientSession(r, wr) as s:
                init = await s.initialize()
                print("initialize:", init)
                tools = await s.list_tools()
                print("tools:", [t.name for t in tools.tools])
                for t in tools.tools: print("  tool", t.name, json.dumps(t.input_schema))
                q = {"statement": "MATCH (i:Item) RETURN i.name AS name ORDER BY name"}
                before = await s.call_tool("read_cypher", q); dump("read_cypher BEFORE write", before)
                w.stdin.write("second\n"); w.stdin.flush(); print("writer:", w.stdout.readline().strip())
                seen = None
                for attempt in range(1, 21):
                    after = await s.call_tool("read_cypher", q)
                    txt = " ".join(getattr(c, "text", "") for c in after.content)
                    if "second" in txt: seen = attempt; break
                    await asyncio.sleep(0.25)
                dump("read_cypher AFTER write (same running server)", after)
                try:
                    wc = await s.call_tool("write_cypher", {"statement": "CREATE (:Item {name: 'nope'})"}); dump("write_cypher (should be refused)", wc)
                except Exception as e: print("write_cypher refused:", type(e).__name__, e)
                wr_ = await s.call_tool("read_cypher", {"statement": "CREATE (:Item {name: 'nope2'})"}); dump("write via read_cypher (should be refused)", wr_)
                sch = await s.call_tool("get_schema", {}); dump("get_schema", sch)
                print(f"RESULT: {'PASS' if seen else 'FAIL'}: new item {'visible on query attempt ' + str(seen) if seen else 'NOT visible'} without restarting the server")
    finally:
        try: w.stdin.write("quit\n"); w.stdin.flush()
        except Exception: pass
        try: w.wait(timeout=10)
        except Exception: w.kill()
        print("writer exited:", w.returncode)

asyncio.run(main())
