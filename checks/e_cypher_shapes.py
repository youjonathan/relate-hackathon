"""Check (e): the Cypher shapes the gatekeeper's write actions will need, run through the Python client."""
import os, shutil
import relate

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "output", "stores", "e_store")
shutil.rmtree(STORE, ignore_errors=True)
conn = relate.connect(STORE)

def run(label, stmt, params=None):
    print(f"\n## {label}\n   {stmt}\n   params={params}")
    try:
        cur = conn.execute(stmt, params)
        rows = [r.to_dict() for r in cur.fetchall()]
        print(f"   OK rows={rows} stats={cur.stats}")
        return rows
    except Exception as e:
        print(f"   ERROR {type(e).__module__}.{type(e).__name__}: {e}")
        return None

run("create with props map", "CREATE (n:Task {id: $id}) SET n += $props RETURN n", {"id": "t1", "props": {"status": "todo", "title": "First", "n": 3, "tags": ["a", "b"]}})
run("create second", "CREATE (n:Task {id: $id}) SET n += $props", {"id": "t2", "props": {"status": "todo"}})
run("create a different label", "CREATE (n:Note {id: $id}) SET n += $props", {"id": "n1", "props": {"text": "hello"}})
run("compare-and-set MATCHING", "MATCH (n:Task {id: $id}) WHERE n.status = $expected SET n.status = $value RETURN count(n) AS c", {"id": "t1", "expected": "todo", "value": "doing"})
run("compare-and-set NON-matching", "MATCH (n:Task {id: $id}) WHERE n.status = $expected SET n.status = $value RETURN count(n) AS c", {"id": "t1", "expected": "todo", "value": "done"})
run("status after", "MATCH (n:Task {id: 't1'}) RETURN n.status AS s")
run("create relationship", "MATCH (a {id: $a}), (b {id: $b}) CREATE (a)-[:TOUCHES]->(b)", {"a": "t1", "b": "n1"})
run("create relationship with missing endpoint (no rows -> no rel)", "MATCH (a {id: $a}), (b {id: $b}) CREATE (a)-[:TOUCHES]->(b)", {"a": "t1", "b": "nope"})
run("read labels + relationships (direction, type, other end labels)",
    "MATCH (n {id: $id}) OPTIONAL MATCH (n)-[r]-(m) RETURN labels(n) AS labels, type(r) AS type, "
    "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, m.id AS other_id, labels(m) AS other_labels", {"id": "t1"})
run("read same from other end", "MATCH (n {id: $id}) OPTIONAL MATCH (n)-[r]-(m) RETURN labels(n) AS labels, type(r) AS type, "
    "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, m.id AS other_id, labels(m) AS other_labels", {"id": "n1"})
run("delete relationship", "MATCH (a {id: $a})-[r:TOUCHES]->(b {id: $b}) DELETE r", {"a": "t1", "b": "n1"})
run("detach delete", "MATCH (n {id: $id}) DETACH DELETE n", {"id": "t2"})
run("plain DELETE of connected node (expect integrity error)", "MATCH (a {id: $a}), (b {id: $b}) CREATE (a)-[:TOUCHES]->(b)", {"a": "t1", "b": "n1"})
run("  ...then delete without detach", "MATCH (n {id: $id}) DELETE n", {"id": "t1"})
evil = "x'}) DETACH DELETE n //"
run("injection-like value stored via parameter", "CREATE (n:Note {id: $id}) SET n += $props", {"id": "n2", "props": {"text": evil}})
rows = run("read it back literally", "MATCH (n:Note {id: 'n2'}) RETURN n.text AS text")
print("   literal round trip:", "PASS" if rows and rows[0]["text"] == evil else "FAIL")
run("all nodes still there", "MATCH (n) RETURN n.id AS id, labels(n) AS l ORDER BY id")
run("missing parameter", "MATCH (n {id: $nope}) RETURN n")

print("\n## explicit transaction: commit")
conn.autocommit = False
conn.execute("CREATE (:Task {id: 'tx1'})"); conn.execute("CREATE (:Task {id: 'tx2'})")
print("   commit bookmark:", conn.commit())
print("   count after commit:", conn.execute("MATCH (n:Task {id: 'tx1'}) RETURN count(n) AS c").fetchone()["c"])
print("## explicit transaction: rollback after 2 statements")
conn.execute("CREATE (:Task {id: 'rb1'})"); conn.execute("MATCH (n:Task {id: 'tx1'}) SET n.status = 'changed'")
print("   visible inside tx:", conn.execute("MATCH (n:Task {id: 'rb1'}) RETURN count(n) AS c").fetchone()["c"])
conn.rollback()
conn.autocommit = True
print("   after rollback rb1 count:", conn.execute("MATCH (n:Task {id: 'rb1'}) RETURN count(n) AS c").fetchone()["c"],
      "| tx1.status:", conn.execute("MATCH (n:Task {id: 'tx1'}) RETURN n.status AS s").fetchone()["s"])
print("## statement error inside transaction")
conn.autocommit = False
conn.execute("CREATE (:Task {id: 'e1'})")
try: conn.execute("THIS IS NOT CYPHER")
except Exception as e: print("   bad statement:", type(e).__name__, e)
try:
    conn.execute("CREATE (:Task {id: 'e2'})"); print("   next statement in same tx still runs")
except Exception as e: print("   next statement refused:", type(e).__name__, e)
conn.rollback(); conn.autocommit = True
print("   e1 count after rollback:", conn.execute("MATCH (n:Task {id: 'e1'}) RETURN count(n) AS c").fetchone()["c"])
conn.close()
