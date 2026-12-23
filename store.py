import os
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, String, LargeBinary
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session

ROOT=Path(os.environ.get("RETAIL_HOME","runtime")).resolve()
ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
def secret(name,maker):
    path=ROOT/name
    if not path.exists():
        with path.open("xb") as file:
            path.chmod(0o600)
            file.write(maker())
    return path.read_bytes()
cipher=Fernet(secret("data.key",Fernet.generate_key))
engine=create_engine("sqlite:///"+str(ROOT/"history.sqlite"))
def encode(obj): return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
def digest(data): return hashlib.sha256(data).hexdigest()
def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
class Base(DeclarativeBase): pass
class Card(Base):
    __tablename__="measurement"
    id:Mapped[str]=mapped_column(primary_key=True)
    label:Mapped[str]=mapped_column(String)
    owner:Mapped[str]=mapped_column(String)
    at:Mapped[str]=mapped_column(String)
    state:Mapped[str]=mapped_column(String)
    sha:Mapped[str]=mapped_column(String)
    size:Mapped[int]=mapped_column()
    token:Mapped[bytes]=mapped_column(LargeBinary)
    def report(self): return json.loads(cipher.decrypt(self.token))
class Setting(Base):
    __tablename__="setting"
    id:Mapped[str]=mapped_column(primary_key=True)
    value:Mapped[str]=mapped_column(String)
class Point(Base):
    __tablename__="point"
    id:Mapped[int]=mapped_column(primary_key=True)
    value:Mapped[str]=mapped_column(String)
class User(Base):
    __tablename__="account"
    id:Mapped[str]=mapped_column(primary_key=True)
    password:Mapped[str]=mapped_column(String)
    role:Mapped[str]=mapped_column(String)
class Log(Base):
    __tablename__="journal"
    id:Mapped[int]=mapped_column(primary_key=True)
    at:Mapped[str]=mapped_column(String)
    actor:Mapped[str]=mapped_column(String)
    action:Mapped[str]=mapped_column(String)
def log(s,actor,msg): s.add(Log(at=now(),actor=actor,action=msg))
Base.metadata.create_all(engine)
