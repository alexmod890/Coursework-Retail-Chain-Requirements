"""Воспроизводимое сравнение планов на двух копиях одной модельной базы."""
import hashlib
import json
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

CASES = (
    ("Q1", "Продажи магазина за неделю", 96,
     "SELECT sum(amount), count(*) FROM sales WHERE shop=? AND day BETWEEN ? AND ?", (3, 10, 16)),
    ("Q2", "Последние продажи товара", 480,
     "SELECT id, day, amount FROM sales WHERE sku=? ORDER BY day DESC, id DESC LIMIT 10", (17,)),
    ("Q3", "Поиск позиции по номеру", 4800,
     "SELECT shop, day, amount FROM sales WHERE id=?", (901,)),
    ("Q4", "Выручка всей сети", 2,
     "SELECT shop, sum(amount) FROM sales GROUP BY shop ORDER BY shop", ()),
    ("Q5", "Продажи за один день", 24,
     "SELECT count(*), sum(amount) FROM sales WHERE day=?", (11,)),
)
INDEXES = (
    "CREATE INDEX shop_day ON sales(shop,day,amount)",
    "CREATE INDEX sku_recent ON sales(sku,day DESC,id DESC,amount)",
    "CREATE INDEX by_day ON sales(day,amount)",
)
def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()

def create_base(db, size):
    rng = random.Random(2026)
    db.execute("CREATE TABLE sales(id INTEGER PRIMARY KEY, shop INTEGER, day INTEGER, sku INTEGER, amount INTEGER)")
    rows = ((i, rng.randrange(24), rng.randrange(90), rng.randrange(1000), rng.randint(50,15000))
            for i in range(1,size+1))
    db.executemany("INSERT INTO sales VALUES(?,?,?,?,?)", rows)
    db.commit()

def measure(size=60000, repeats=9, threshold=100000):
    if not 1000 <= size <= 250000 or not 3 <= repeats <= 25 or threshold <= 0:
        raise ValueError("Размер 1000–250000, повторы 3–25, порог положительный.")
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder)/f"{s}.sqlite" for s in ("A","B")]
        dbs = [sqlite3.connect(path) for path in paths]
        try:
            create_base(dbs[0], size)
            dbs[0].backup(dbs[1])
            for ddl in INDEXES: dbs[1].execute(ddl)
            for db in dbs: db.execute("ANALYZE"); db.commit()
            cases = []
            for code, name, calls, sql, args in CASES:
                variants = []
                samples = [[], []]
                for db in dbs:
                    plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN "+sql,args)]
                    counter = [0]
                    def tick():
                        counter[0] += 1
                        return 0
                    db.set_progress_handler(tick, 1)
                    try: rows = db.execute(sql,args).fetchall()
                    finally: db.set_progress_handler(None,0)
                    variants.append(dict(plan=plan,steps=counter[0],rows=len(rows),sha=fingerprint(rows)))
                if variants[0]["sha"] != variants[1]["sha"]:
                    raise ValueError("Различие результатов "+code)
                for i in range(repeats):
                    for j in ((0,1) if i%2==0 else (1,0)):
                        start=time.perf_counter_ns()
                        dbs[j].execute(sql,args).fetchall()
                        samples[j].append((time.perf_counter_ns()-start)/1e6)
                for v,s in zip(variants,samples):
                    v.update(ms=statistics.median(s),low=min(s),high=max(s),samples=s,
                             heavy=v["steps"]>=threshold,load=v["steps"]*calls)
                cases.append(dict(code=code,name=name,calls=calls,sql=sql,args=args,A=variants[0],B=variants[1]))
            return dict(size=size,repeats=repeats,threshold=threshold,sqlite=sqlite3.sqlite_version,
                        bytes=[p.stat().st_size for p in paths],cases=cases)
        finally:
            for db in dbs: db.close()
if __name__=="__main__":
    print(json.dumps(measure(),ensure_ascii=False,indent=2))
