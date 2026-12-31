import sqlite3, sys
conn = sqlite3.connect("data/wardogs.db")
sql = open("queries.sql").read()
# strip comments
lines = [l for l in sql.splitlines() if not l.strip().startswith("--")]
text = "\n".join(lines)
for stmt in text.split(";"):
    if not stmt.strip():
        continue
    cur = conn.execute(stmt)
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    if cols == ["section"]:
        print()
        print(rows[0][0] if rows else "")
        continue
    print(" | ".join(cols))
    for r in rows:
        print(" | ".join("" if v is None else str(v) for v in r))
