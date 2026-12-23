import os
import tempfile
os.environ["RETAIL_HOME"]=tempfile.mkdtemp(prefix="retail-test-")
from app import app,Session,engine,register,backup,Card
with Session(engine) as db:
    register(db,"test","temporary-only","admin");db.commit()
with app.test_client() as c:
    assert c.get("/").status_code==302
    c.get("/login")
    def post(url,**data):
        with c.session_transaction() as b:data["csrf"]=b["csrf"]
        return c.post(url,data=data,follow_redirects=True)
    assert post("/login",name="test",pw="temporary-only").status_code==200
    assert post("/",action="run",size=5000,repeats=3,threshold=10000,label="test").status_code==200
    assert post("/",action="save",copy="").status_code==200
    base=next(backup.FOLDER.glob("*.bin")).stem
    with Session(engine) as db:ident=db.query(Card).one().id
    assert post("/",action="rename",id=ident,label="edited").status_code==200
    assert post("/",action="save",copy=base).status_code==200
    child=next(p.stem for p in backup.FOLDER.glob("*.bin") if p.stem!=base)
    for name,label in [(base,"test"),(child,"edited")]:
        assert post("/",action="restore",copy=name,confirm="yes").status_code==200
        with Session(engine) as db:assert db.get(Card,ident).label==label
    assert len(c.get("/?id="+ident+"&export=1").get_json(force=True)["cases"])==5
print("Контрольный сценарий пройден.")
