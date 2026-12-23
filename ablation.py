"""Исключение одного индекса из пакета при тех же продажах и частотах."""
import json
import sqlite3
from monitor import create_base,CASES,INDEXES,fingerprint
def compare():
    outcomes={}
    reference={}
    for excluded in (None,0,1,2):
        db=sqlite3.connect(":memory:")
        try:
            create_base(db,60000)
            for i,ddl in enumerate(INDEXES):
                if i!=excluded:db.execute(ddl)
            db.execute("ANALYZE")
            costs={}
            for code,_,calls,sql,args in CASES:
                ticks=[0]
                def tick():
                    ticks[0]+=1
                    return 0
                db.set_progress_handler(tick,1)
                rows=db.execute(sql,args).fetchall()
                db.set_progress_handler(None,0)
                value=fingerprint(rows)
                assert reference.setdefault(code,value)==value
                costs[code]=ticks[0]*calls
            outcomes["full" if excluded is None else ("shop_day","sku_recent","by_day")[excluded]]=costs
        finally:db.close()
    return outcomes
if __name__=="__main__":print(json.dumps(compare(),indent=2))
