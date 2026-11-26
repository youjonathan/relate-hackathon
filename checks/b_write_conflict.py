"""Check (b): what a write collision looks like, and a retry loop that survives it."""
import base64, json, os, shutil, subprocess, sys, time, urllib.request, urllib.error
import relate

HERE = os.path.dirname(os.path.abspath(__file__))
STORES = os.path.join(HERE, "output", "stores")
CLI = os.path.join(HERE, "..", ".tools", "relate")
ENV = dict(os.environ, DO_NOT_TRACK="1")

def show(label, e):
    cls = type(e)
    print(f"{label}: {cls.__module__}.{cls.__name__}: {e} | kind={getattr(e,'kind',None)} retryable={getattr(e,'retryable',None)} "
          f"gql={getattr(e,'gql_status',None)} neo4j_code={getattr(e,'neo4j_code',None)} stage={getattr(e,'stage',None)}")

# --- (2a) second writable open in the SAME process
p1 = os.path.join(STORES, "b_store"); shutil.rmtree(p1, ignore_errors=True)
c1 = relate.connect(p1)
c1.execute("CREATE (:T {id: 1})")
try:
    relate.connect(p1)
    print("UNEXPECTED: second writable open in same process succeeded")
except Exception as e:
    show("(2a) second writable open, same process", e)

# --- (1a) two write transactions in one process: nested begin on the same connection
c1.autocommit = False
c1.execute("MATCH (t:T {id: 1}) SET t.x = 1")
try:
    c1.execute("BEGIN") if False else None
    db = relate.Database(p1)
except Exception as e:
    show("(1a) 2nd Database handle on same store while a tx is open", e)
c1.rollback(); c1.autocommit = True
# in-memory: separate connections do not share a graph
m1, m2 = relate.connect(":memory:"), relate.connect(":memory:")
m1.execute("CREATE (:T {id: 1})")
print("(1b) two ':memory:' connections share a graph?", m2.execute("MATCH (t:T) RETURN count(t) AS c").fetchone()["c"] != 0, "(False = separate graphs, so no collision possible)")
c1.close()

# --- (2b) second PROCESS opening for writing, plus a retry loop
HOLD = r'''
import relate, sys, time
c = relate.connect(sys.argv[1]); c.execute("CREATE (:T {id: 2})"); print("holder: open", flush=True)
time.sleep(float(sys.argv[2])); c.close(); print("holder: closed", flush=True)
'''
RETRY = r'''
import relate, sys, time
def open_with_retry(path, attempts=40, delay=0.25):
    for i in range(1, attempts + 1):
        try:
            return relate.connect(path), i
        except relate.OperationalError as e:
            if "storage locked" not in str(e): raise
            print(f"attempt {i}: {type(e).__module__}.{type(e).__name__}: {e} (retryable={e.retryable}) -> wait {delay}s", flush=True)
            time.sleep(delay)
    raise RuntimeError("gave up")
c, n = open_with_retry(sys.argv[1])
c.execute("CREATE (:T {id: 3})")
print("writer 2 opened after", n, "attempts; items:", c.execute("MATCH (t:T) RETURN count(t) AS c").fetchone()["c"])
c.close()
'''
holder = subprocess.Popen([sys.executable, "-c", HOLD, p1, "2"], stdout=subprocess.PIPE, text=True)
print(holder.stdout.readline().strip())
r = subprocess.run([sys.executable, "-c", RETRY, p1], capture_output=True, text=True)
print("(2b) retry process output:\n" + r.stdout.rstrip() + ("\nSTDERR: " + r.stderr if r.stderr else ""))
print(holder.stdout.read().strip()); holder.wait()
print("RESULT 2b:", "PASS retry succeeded" if "writer 2 opened" in r.stdout else "FAIL")

# --- (1c) true write-write conflict needs two transactions inside ONE engine: use `relate serve --http` (writable)
p2 = os.path.join(STORES, "b_serve_store"); shutil.rmtree(p2, ignore_errors=True)
subprocess.run([CLI, "--database", p2, "CREATE (:T {id: 1, v: 0})"], env=ENV, capture_output=True, check=True)
srv = subprocess.Popen([CLI, "serve", "--http", "7611", "--database", p2], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
try:
    tokfile = p2 + ".auth-token"
    for _ in range(60):
        if os.path.exists(tokfile):
            try:
                urllib.request.urlopen("http://127.0.0.1:7611/", timeout=1); break
            except Exception: pass
        time.sleep(0.2)
    tok = open(tokfile).read().strip()
    H = {"Content-Type": "application/json", "Authorization": "Basic " + base64.b64encode(tok.encode()).decode()}
    def post(path, body):
        req = urllib.request.Request("http://127.0.0.1:7611" + path, data=json.dumps(body).encode(), headers=H, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r: return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")
    sa, a = post("/db/neo4j/query/v2/tx", {"statement": "MATCH (t:T {id: 1}) SET t.v = 1"})
    sb, b = post("/db/neo4j/query/v2/tx", {"statement": "MATCH (t:T {id: 1}) SET t.v = 2"})
    print("(1c) HTTP tx A begin:", sa, "| tx B begin:", sb)
    ida, idb = a["transaction"]["id"], b["transaction"]["id"]
    print("(1c) A commit:", post(f"/db/neo4j/query/v2/tx/{ida}/commit", {}))
    print("(1c) B commit (expect write-write conflict):", post(f"/db/neo4j/query/v2/tx/{idb}/commit", {}))
finally:
    srv.terminate(); srv.wait(timeout=10)
print("serve stopped, returncode", srv.returncode)
