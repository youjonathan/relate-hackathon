"""Check (c, second): does relate's read-only reader (--read-only=live, stdio) ever answer an error result while a
writer repeatedly opens, writes and closes the same store (a close checkpoints the write-ahead log under the reader)?
This is the shape that made `GET /api/drafts/<id>` answer 500 once on Modal (pagedata.py treats any error result as a
refused query). Runs about 60 s (RUN_SECONDS), logs every error result's text, and always exits 0 with one summary line."""
import asyncio, os, shutil, subprocess, sys, time
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "output", "stores", "c_close_store")
CLI = os.path.abspath(os.path.join(HERE, "..", ".tools", "relate"))
RUN_SECONDS = 60

WRITER = r'''
import relate, sys, time
end = time.monotonic() + float(sys.argv[2])
n = 0
while time.monotonic() < end:
    c = relate.connect(sys.argv[1])
    c.execute("CREATE (:Item {name: $n})", {"n": f"w{n}"})
    c.close()
    n += 1
print("writer opened and closed", n, "times", flush=True)
'''

async def main():
    shutil.rmtree(STORE, ignore_errors=True)
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    seed = subprocess.run([sys.executable, "-c", "import relate,sys; c=relate.connect(sys.argv[1]); c.execute(\"CREATE (:Item {name: 'first'})\"); c.close()", STORE],
                          capture_output=True, text=True)
    if seed.returncode:
        print("could not make the store:", seed.stderr.strip()[-300:])
        print("0 reads, 0 error results, first error: none (store not made)")
        return
    reads = errors = 0
    first = None
    params = StdioServerParameters(command=CLI, args=["serve", "--mcp", "stdio", "--database", STORE, "--read-only=live"],
                                   env=dict(os.environ, DO_NOT_TRACK="1"))
    w = None
    try:
        async with stdio_client(params) as (r, wr):
            async with ClientSession(r, wr) as s:
                await s.initialize()
                w = subprocess.Popen([sys.executable, "-c", WRITER, STORE, str(RUN_SECONDS)], stdout=subprocess.PIPE, text=True)
                end = time.monotonic() + RUN_SECONDS
                while time.monotonic() < end:
                    try:
                        res = await s.call_tool("read_cypher", {"statement": "MATCH (i:Item) RETURN count(i) AS n"})
                    except Exception as e:
                        errors += 1; txt = f"raised {type(e).__name__}: {e}"
                        print(f"[{time.monotonic() - end + RUN_SECONDS:6.2f}s] {txt}")
                        first = first or txt
                        reads += 1
                        continue
                    reads += 1
                    if res.is_error:
                        errors += 1
                        txt = " ".join(getattr(c, "text", str(c)) for c in res.content)
                        print(f"[{time.monotonic() - end + RUN_SECONDS:6.2f}s] error result: {txt}")
                        first = first or txt
    except Exception as e:
        print("reader session ended:", type(e).__name__, e)
    finally:
        if w is not None:
            try: print(w.communicate(timeout=30)[0].strip())
            except Exception: w.kill()
    print(f"{reads} reads, {errors} error results, first error: {first or 'none'}")

try:
    asyncio.run(main())
except Exception as e:
    print("check stopped:", type(e).__name__, e)
sys.exit(0)
