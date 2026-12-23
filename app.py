import dbm.dumb
import getpass
import json
import secrets
import sys
import uuid
from datetime import date
from threading import RLock
from flask import Flask,abort,request,session,redirect,render_template,Response
from werkzeug.security import generate_password_hash,check_password_hash
from werkzeug.exceptions import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from cryptography.fernet import InvalidToken
import backup
from store import ROOT,Card,Setting,User,Log,Session,engine,now,log,encode,digest,cipher,secret
from monitor import measure

app=Flask(__name__)
app.secret_key=secret("session.key",lambda:secrets.token_bytes(32))
lock=RLock()
def register(s,name,pw,role):
    if not 1<=len(name)<=80 or not 10<=len(pw)<=256: raise ValueError("Логин 1–80 символов, пароль 10–256.")
    if s.get(User,name): raise ValueError("Логин уже занят.")
    s.add(User(id=name,password=generate_password_hash(pw),role=role))
    log(s,name,"Регистрация")
def check(role,*allowed):
    if role not in allowed: abort(403)
@app.before_request
def guard():
    session.setdefault("csrf",secrets.token_urlsafe(24))
    if request.method=="POST" and request.form.get("csrf")!=session["csrf"]: abort(400)
    if request.endpoint!="login" and not session.get("user"): return redirect("/login")
@app.errorhandler(Exception)
def error(exc):
    if isinstance(exc,HTTPException): return render_template("error.html",message=exc.description),exc.code
    if isinstance(exc,(ValueError,SQLAlchemyError,InvalidToken,OSError)):
        return render_template("error.html",message=str(exc) if isinstance(exc,ValueError) else "Проверьте доступность и целостность файлов."),400
    app.logger.exception("Ошибка")
    return render_template("error.html",message="Операция прервана."),500
@app.route("/login",methods=["GET","POST"])
def login():
    if request.method=="POST":
        f=request.form
        with lock,Session(engine) as s:
            name=f["name"].strip()
            if f.get("action")=="register":
                register(s,name,f["pw"],"analyst")
            else:
                u=s.get(User,name)
                if not u or not check_password_hash(u.password,f["pw"]): raise ValueError("Проверьте логин и пароль.")
            log(s,name,"Вход");s.commit()
            session.clear();session.update(user=name,csrf=secrets.token_urlsafe(24))
        return redirect("/")
    return render_template("login.html")
@app.route("/",methods=["GET","POST"])
def home():
    with lock,Session(engine) as s:
        user=s.get(User,session["user"])
        if not user: abort(403)
        f=request.form; role=user.role
        policy=s.get(Setting,"days")
        days=int(policy.value) if policy else 365
        for row in s.query(Card).filter_by(state="active"):
            if (date.today()-date.fromisoformat(row.at[:10])).days>days:
                row.state="archive";log(s,"регламент","Архив "+row.id)
        if request.method=="POST":
            act=f["action"]
            if act=="logout": session.clear();return redirect("/login")
            if act=="run":
                check(role,"analyst","admin")
                report=measure(int(f["size"]),int(f["repeats"]),int(f["threshold"]))
                raw=encode(report);ident=uuid.uuid4().hex
                s.add(Card(id=ident,label=f["label"][:100] or "Опыт",owner=user.id,at=now(),state="active",sha=digest(raw),size=len(raw),token=cipher.encrypt(raw)))
            elif act in ("rename","archive","delete"):
                row=s.get(Card,f["id"])
                if not row: abort(404)
                check(role,"admin","analyst")
                if role!="admin" and row.owner!=user.id: abort(403)
                if act=="rename":row.label=f["label"][:100] or "Опыт"
                elif f.get("confirm")!="yes":raise ValueError("Подтвердите операцию.")
                elif act=="archive":row.state="archive"
                elif role=="admin" and row.state=="archive" and (date.today()-date.fromisoformat(row.at[:10])).days>days:s.delete(row)
                else:raise ValueError("Удаление доступно администратору после архива и истечения срока.")
            elif act in ("save","verify","restore","role","policy"):
                check(role,"admin")
                if act=="save":backup.save(s,user.id,f.get("copy",""))
                elif act=="verify":backup.materialize(f["copy"] or "invalid")
                elif act=="restore":
                    if not f["copy"] or f.get("confirm")!="yes":raise ValueError("Выберите снимок и подтвердите замену.")
                    backup.restore(s,user.id,f["copy"])
                elif act=="policy":
                    days=int(f["days"])
                    if days<1:raise ValueError("Срок должен быть положительным.")
                    s.merge(Setting(id="days",value=str(days)))
                else:
                    other=s.get(User,f["name"])
                    if not other or other.id==user.id or f["role"] not in ("admin","analyst","auditor"):raise ValueError("Проверьте пользователя и роль.")
                    other.role=f["role"]
            else:abort(400)
            log(s,user.id,act+" "+f.get("id",""));s.commit()
            return redirect("/?id="+ident if act=="run" else "/")
        rows=s.query(Card).order_by(Card.at.desc(),Card.id).all()
        query=request.args.get("q","").casefold()
        visible=[r for r in rows if query in (r.label+" "+r.owner+" "+r.at+" "+r.state+" "+str(r.size)).casefold()]
        if request.args.get("sort")=="size":visible.sort(key=lambda r:r.size,reverse=True)
        picked=s.get(Card,request.args["id"]) if request.args.get("id") else (visible[0] if visible else None)
        report=picked.report() if picked else None
        if report:
            with dbm.dumb.open(str(ROOT/"plans"),"c") as kv:
                for c in report["cases"]:
                    for mode in ("A","B"):
                        plan=encode(c[mode]["plan"]);kv[digest(plan).encode()]=cipher.encrypt(plan)
            if request.args.get("export"):
                log(s,user.id,"Экспорт "+picked.id);s.commit()
                return Response(encode(report),mimetype="application/json",headers={"Content-Disposition":"attachment; filename=report.json"})
        s.commit()
        return render_template("main.html",role=role,rows=visible,p=picked,r=report,days=days,
            copies=sorted(x.stem for x in backup.FOLDER.glob("*.bin")),users=s.query(User).all() if role=="admin" else [],
            logs=s.query(Log).order_by(Log.id.desc()).limit(80) if role in ("admin","auditor") else [])
if __name__=="__main__":
    if sys.argv[1:]==["init-admin"]:
        with Session(engine) as s:
            try:register(s,input("Логин: ").strip(),getpass.getpass("Пароль 10–256 символов: "),"admin");s.commit()
            except ValueError as e:sys.exit(str(e))
    else:app.run(host="127.0.0.1",port=5051,debug=False)
