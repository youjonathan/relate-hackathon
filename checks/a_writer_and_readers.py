"""Check (a): one writer process, separate read-only reader processes beside it."""
import os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "output", "stores", "a_store")
RELATE_CLI = os.path.join(HERE, "..", ".tools", "relate")

WRITER = r'''
import relate, sys, time
path, ready = sys.argv[1], sys.argv[2]
conn = relate.connect(path)
for i in range(1, 6):   # items 1-5 before "ready"
    conn.execute("CREATE (:Item {n: $n})", {"n": i})
open(ready, "w").write("ready")
n = 6
while n <= 60:
    time.sleep(0.5)
    conn.execute("CREATE (:Item {n: $n})", {"n": n})
    n += 1
conn.close()
'''

READER = r'''
import relate, sys, time
path = sys.argv[1]
t0 = time.time()
conn = relate.connect(path, read_only=True)
c0 = conn.execute("MATCH (i:Item) RETURN count(i) AS c").fetchone()["c"]
time.sleep(2.0)
c1 = conn.execute("MATCH (i:Item) RETURN count(i) AS c").fetchone()["c"]
conn.close()
print(f"OPENED count_at_open={c0} count_2s_later_same_conn={c1}")
'''

def count_pyreopen():
    import relate
    with relate.connect(STORE, read_only=True) as c:
        return c.execute("MATCH (i:Item) RETURN count(i) AS c").fetchone()["c"]

def result(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}: {name} {detail}")
    return ok

shutil.rmtree(STORE, ignore_errors=True)
ready = os.path.join(tempfile.mkdtemp(), "ready")
w = subprocess.Popen([sys.executable, "-c", WRITER, STORE, ready])
try:
    for _ in range(100):
        if os.path.exists(ready): break
        time.sleep(0.1)
    ok_all = True
    # 1. single read-only open while writer holds the store
    r = subprocess.run([sys.executable, "-c", READER, STORE], capture_output=True, text=True)
    print("reader 1 stdout:", r.stdout.strip(), "| stderr:", r.stderr.strip()[-300:])
    opened = r.returncode == 0 and "OPENED" in r.stdout
    ok_all &= result("read-only open succeeds while writer holds the store", opened)
    if opened:
        c0 = int(r.stdout.split("count_at_open=")[1].split()[0]); c1 = int(r.stdout.split("count_2s_later_same_conn=")[1].split()[0])
        ok_all &= result("reader sees writes committed before it opened (>=5 items)", c0 >= 5, f"(saw {c0})")
        print(f"INFO: live visibility on the SAME python read-only connection: {'YES' if c1 > c0 else 'NO'} (open={c0}, 2s later={c1}; writer commits 4 per 2s)")
    # 2. reopen sees newer data
    a = count_pyreopen(); time.sleep(1.5); b = count_pyreopen()
    ok_all &= result("reopening read-only sees newer writes", b > a, f"({a} -> {b})")
    # 3. two concurrent read-only opens
    ps = [subprocess.Popen([sys.executable, "-c", READER, STORE], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    outs = [p.communicate() for p in ps]
    both = all(p.returncode == 0 and "OPENED" in o[0] for p, o in zip(ps, outs))
    for o in outs: print("concurrent reader:", o[0].strip(), o[1].strip()[-200:])
    ok_all &= result("two simultaneous read-only opens both succeed", both)
    # 4. CLI live follow
    if os.path.exists(RELATE_CLI):
        def cli(mode):
            return subprocess.run([RELATE_CLI, "query", "--database", STORE, mode, "--mode", "json", "MATCH (i:Item) RETURN count(i) AS c"], capture_output=True, text=True, env=dict(os.environ, DO_NOT_TRACK="1"))
        r = cli("--read-only")
        print("CLI --read-only:", r.returncode, r.stdout.strip()[:200], r.stderr.strip()[:200])
        r = cli("--read-only=live")
        print("CLI --read-only=live one-shot:", r.returncode, r.stdout.strip()[:200], r.stderr.strip()[:200])
    print("writer still running during checks:", w.poll() is None)
    print("OVERALL:", "PASS" if ok_all else "FAIL")
finally:
    w.terminate(); w.wait()
    print("writer stopped, returncode", w.returncode)
