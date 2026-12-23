"""Полный и инкрементальный снимки каталога и настроек, контроль всей цепочки."""
import json
import re
import uuid
from sqlalchemy import delete
from store import Card,Setting,Point,ROOT,cipher,encode,digest,log

FOLDER=ROOT/"backups"
FOLDER.mkdir(exist_ok=True)
MODELS=(Card,Setting,Point)

def state(s):
    result={}
    for model in MODELS:
        for obj in s.query(model):
            values={c.name:getattr(obj,c.name) for c in model.__table__.columns}
            if model is Card: values["token"]=values["token"].decode()
            result[model.__tablename__+"/"+str(obj.id)]=values
    return result

def materialize(name):
    chain=[]; seen=set()
    while name:
        if not re.fullmatch(r"[a-f0-9]{32}",name) or name in seen: raise ValueError("Повреждена ссылка цепочки.")
        seen.add(name)
        data=json.loads(cipher.decrypt((FOLDER/(name+".bin")).read_bytes()))
        if data["id"]!=name or digest(encode(data["change"]))!=data["sha"]: raise ValueError("Ошибка SHA-256 копии.")
        chain.append(data); name=data["parent"]
    rows={}
    for data in reversed(chain):
        for k in data["change"]["removed"]: rows.pop(k,None)
        rows.update(data["change"]["put"])
        if digest(encode(rows))!=data["result"]: raise ValueError("Нарушена целостность состояния.")
    return rows

def save(s,actor,parent=""):
    current=state(s); old=materialize(parent) if parent else {}
    change={"put":{k:v for k,v in current.items() if old.get(k)!=v},"removed":sorted(old.keys()-current.keys())}
    name=uuid.uuid4().hex
    data=dict(id=name,parent=parent,sha=digest(encode(change)),result=digest(encode(current)),change=change)
    tmp=FOLDER/(name+".tmp"); tmp.write_bytes(cipher.encrypt(encode(data))); tmp.replace(FOLDER/(name+".bin"))
    log(s,actor,f"Копия {name}, изменено {len(change['put'])}, исключено {len(change['removed'])}")
    return name

def restore(s,actor,name):
    rows=materialize(name)
    for model in MODELS:
        s.execute(delete(model))
        for key,row in rows.items():
            if key.startswith(model.__tablename__+"/"):
                row=row.copy()
                if model is Card: row["token"]=row["token"].encode()
                s.add(model(**row))
    s.flush()
    if digest(encode(state(s)))!=digest(encode(rows)): raise ValueError("Не совпадает результат восстановления.")
    log(s,actor,f"Восстановлен снимок {name}")
