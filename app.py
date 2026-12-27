#!/usr/bin/env python3
"""Standalone grade journal; only the local reverse proxy reaches this server."""
import argparse, contextlib, getpass, hashlib, hmac, http.cookies, http.server, json, os, re, secrets, sqlite3, threading, time, unicodedata, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit

WEB = Path(__file__).resolve().parent / "web"
SCHEMA = """
CREATE TABLE IF NOT EXISTS students(fio_key TEXT PRIMARY KEY NOT NULL,fio TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS works(id INTEGER PRIMARY KEY AUTOINCREMENT,work TEXT NOT NULL,work_key TEXT NOT NULL UNIQUE,work_date TEXT);
CREATE TABLE IF NOT EXISTS grade_entries(id INTEGER PRIMARY KEY AUTOINCREMENT,fio TEXT NOT NULL,fio_key TEXT NOT NULL,work_id INTEGER NOT NULL REFERENCES works(id),grade TEXT NOT NULL CHECK(grade IN ('1','2','3','4','5','зачёт','незачёт','н/а','нет оценки')),source TEXT NOT NULL CHECK(source IN ('photo','manual')),created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(fio_key,work_id));
PRAGMA user_version=1;
"""
class Problem(Exception):
    def __init__(self,status,msg): self.status,self.msg=status,msg
def key(s): return str(s).lower().replace('ё','е')
def normal(v):
    if not isinstance(v,str): raise Problem(400,"Неверное значение")
    s=unicodedata.normalize("NFKC",v).strip()
    if not s or len(s)>160 or any(ord(c)<32 or ord(c)==127 for c in s): raise Problem(400,"Заполни поле (до 160 символов)")
    return s
def connect(path):
    c=sqlite3.connect(path,timeout=10)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c
@contextlib.contextmanager
def tx(path):
    with contextlib.closing(connect(path)) as c:
        with c:
            c.execute("BEGIN IMMEDIATE")
            yield c
def init(path):
    with contextlib.closing(connect(path)) as c:
        if c.execute("PRAGMA user_version").fetchone()[0]>1: raise RuntimeError("Неподдерживаемая версия базы")
        c.executescript(SCHEMA)
def verify(path):
    with contextlib.closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as c:
        if c.execute("PRAGMA quick_check").fetchone()[0]!="ok" or c.execute("PRAGMA foreign_key_check").fetchone(): raise ValueError("Повреждённая SQLite")
        if c.execute("PRAGMA user_version").fetchone()[0]!=1: raise ValueError("Неизвестная версия базы")
        for table,cols in {"students":"fio_key,fio","works":"id,work,work_key,work_date","grade_entries":"id,fio,fio_key,work_id,grade,source,created_at,updated_at"}.items():
            c.execute("SELECT "+cols+" FROM "+table+" LIMIT 0")
        # No unexpected schema objects are accepted (including executable triggers/views).
        allowed={"students","works","grade_entries","sqlite_sequence"}
        for n,t in c.execute("SELECT name,type FROM sqlite_master"):
            if t=="table" and n not in allowed or t not in ("table","index") or t=="index" and not n.startswith("sqlite_autoindex_"): raise ValueError("Неожиданный объект в базе")
        return {t:c.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("students","works","grade_entries")}
def copydb(source,destination):
    if Path(source).resolve()==Path(destination).resolve(): raise ValueError("Источник совпадает с назначением")
    verify(source)
    target=Path(destination); target.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".grades-",dir=target.parent);os.close(fd)
    try:
        with contextlib.closing(sqlite3.connect(Path(source).resolve().as_uri()+"?mode=ro",uri=True)) as src, contextlib.closing(sqlite3.connect(tmp)) as dst: src.backup(dst)
        verify(tmp)
        os.chmod(tmp,0o600)
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def password_hash(password,salt=None):
    if len(password)>256: return ""
    salt=salt or secrets.token_hex(16)
    return salt+":"+hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),600_000).hex()
def password_match(password,stored):
    try:return hmac.compare_digest(password_hash(password,stored.split(":")[0]),stored)
    except (ValueError,TypeError):return False
def set_password(path):
    p=getpass.getpass("Пароль редактора (не менее 12 символов): ")
    if len(p)<12 or len(p)>256 or p!=getpass.getpass("Повтори пароль: "): raise ValueError("Пароли не совпадают или имеют неверную длину")
    target=Path(path);fd,tmp=tempfile.mkstemp(prefix=".auth-",dir=target.parent)
    try:
        with os.fdopen(fd,"w") as f:json.dump({"password":password_hash(p)},f)
        os.chmod(tmp,0o640)
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
class Journal:
    def __init__(self,db,auth,origin):
        self.db=db;self.auth=Path(auth);self.origin=origin;self.sessions={};self.lock=threading.Lock();self.attempts=[]
    def login(self,p):
        if not isinstance(p,str):raise Problem(400,"Неверный пароль")
        with self.lock:
            now=time.monotonic()
            self.attempts=[a for a in self.attempts if now-a<60]
            if len(self.attempts)>=10:raise Problem(429,"Повтори через минуту")
            self.attempts.append(now)
            if not password_match(p,json.loads(self.auth.read_text())["password"]):raise Problem(401,"Неверный пароль")
            self.sessions={k:v for k,v in self.sessions.items() if v[1]>now}
            if len(self.sessions)>=64:self.sessions.pop(next(iter(self.sessions)))
            token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32);self.sessions[hashlib.sha256(token.encode()).digest()]=(csrf,now+8*3600)
            return token
    def session(self,token):
        with self.lock:
            k=hashlib.sha256(token.encode()).digest()
            v=self.sessions.get(k)
            return v[0] if v and v[1]>time.monotonic() else None
    def logout(self,token):
        with self.lock:self.sessions.pop(hashlib.sha256(token.encode()).digest(),None)
    def get(self,private=False):
        with tx(self.db) as c:
            fields="g.id,g.fio,w.work,g.grade,g.source,g.created_at,g.updated_at" if private else "g.fio,w.work,CASE WHEN g.grade IN ('1','2','3','4','5') THEN g.grade ELSE NULL END AS grade"
            return {"entries":[dict(x) for x in c.execute("SELECT "+fields+" FROM grade_entries g JOIN works w ON w.id=g.work_id ORDER BY w.work_key,g.fio_key,g.id")],"students":[x[0] for x in c.execute("SELECT fio FROM students ORDER BY fio_key")],"works":[dict(x) for x in c.execute("SELECT work FROM works ORDER BY work_key")]}
    def row(self,c,p):
        if not isinstance(p,dict):raise Problem(400,"Неверная запись")
        fio,work=normal(p.get("fio")),normal(p.get("work"))
        grade=p.get("grade")
        if not isinstance(grade,str) or grade not in "12345" or len(grade)!=1:raise Problem(400,"Допустимы оценки 1–5")
        w=c.execute("SELECT id FROM works WHERE work_key=?",(key(work),)).fetchone()
        if not w:raise Problem(400,"Выбери существующую работу")
        source=p.get("source","manual")
        if source not in ("manual","photo"):raise Problem(400,"Неверный источник")
        c.execute("INSERT OR IGNORE INTO students(fio_key,fio) VALUES(?,?)",(key(fio),fio))
        return (fio,key(fio),w[0],grade,source)
    def mutate(self,path,method,p):
        with tx(self.db) as c:
            if path=="works" and method=="POST":
                work=normal(p.get("work"));c.execute("INSERT OR IGNORE INTO works(work,work_key) VALUES(?,?)",(work,key(work)));return {"work":work}
            if path in ("works/delete","students/delete") and method=="POST":
                table=path.split("/")[0];col="work_key" if table=="works" else "fio_key";items=p.get(table)
                if not isinstance(items,list) or not 1<=len(items)<=150:raise Problem(400,"Выбери записи")
                ks=list(set(key(normal(v)) for v in items));marks=",".join("?" for _ in ks)
                q=("SELECT 1 FROM grade_entries g JOIN works w ON w.id=g.work_id WHERE w.work_key IN (" if table=="works" else "SELECT 1 FROM grade_entries WHERE fio_key IN (")+marks+")"
                if c.execute(q,ks).fetchone():raise Problem(409,"Сначала удали связанные оценки")
                return {"deleted":c.execute("DELETE FROM "+table+" WHERE "+col+" IN ("+marks+")",ks).rowcount}
            if path=="students/batch" and method=="POST":
                items=p.get("students")
                if not isinstance(items,list) or not 1<=len(items)<=150:raise Problem(400,"Нужны ФИО")
                for v in items:
                    fio=normal(v);c.execute("INSERT OR IGNORE INTO students(fio_key,fio) VALUES(?,?)",(key(fio),fio))
                return {"saved":len(items)}
            if path=="grades/batch" and method=="POST":
                rows=p.get("entries")
                if not isinstance(rows,list) or not 1<=len(rows)<=150:raise Problem(400,"Нужны оценки")
                for row in rows:c.execute("INSERT INTO grade_entries(fio,fio_key,work_id,grade,source) VALUES(?,?,?,?,?) ON CONFLICT(fio_key,work_id) DO UPDATE SET grade=excluded.grade,source=excluded.source,updated_at=CURRENT_TIMESTAMP",self.row(c,row))
                return {"saved":len(rows)}
            m=re.fullmatch(r"grades/(\d{1,12})",path)
            if m and method in ("PUT","DELETE"):
                i=int(m[1])
                if not c.execute("SELECT 1 FROM grade_entries WHERE id=?",(i,)).fetchone():raise Problem(404,"Запись не найдена")
                if method=="DELETE":c.execute("DELETE FROM grade_entries WHERE id=?",(i,));return {"deleted":i}
                c.execute("UPDATE grade_entries SET fio=?,fio_key=?,work_id=?,grade=?,source=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(*self.row(c,p),i));return {"saved":i}
            raise Problem(404,"Не найдено")
class Handler(http.server.BaseHTTPRequestHandler):
    server_version="GradeJournal";sys_version=""
    def log_message(self,*a):pass
    def reply(self,status,data,typ="application/json; charset=utf-8",extra=None):
        b=json.dumps(data,ensure_ascii=False).encode() if typ.startswith("application/json") else (data.encode() if isinstance(data,str) else data)
        self.send_response(status)
        for k,v in {"Content-Type":typ,"Content-Length":str(len(b)),"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","X-Robots-Tag":"noindex, nofollow","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",**(extra or {})}.items():self.send_header(k,v)
        self.end_headers();self.wfile.write(b)
    def body_json(self):
        if self.headers.get("Content-Type","").split(";")[0]!="application/json":raise Problem(415,"Требуется JSON")
        try:n=int(self.headers.get("Content-Length","0"))
        except ValueError:raise Problem(400,"Неверный запрос")
        if n<1 or n>150000:raise Problem(413,"Слишком много данных")
        try:p=json.loads(self.rfile.read(n))
        except (ValueError,UnicodeError):raise Problem(400,"Неверный JSON")
        if not isinstance(p,dict):raise Problem(400,"Неверный запрос")
        return p
    def run(self):
        j=self.server.journal;path=urlsplit(self.path).path;method=self.command
        try:
            jar=http.cookies.SimpleCookie(self.headers.get("Cookie",""));token=jar["grades_session"].value if "grades_session" in jar else ""
            csrf=j.session(token)
            origin_ok=self.headers.get("Origin")==j.origin and self.headers.get("Sec-Fetch-Site")!="cross-site"
            if method=="GET":
                static={"/":"view.html","/view":"view.html","/view.js":"view.js","/login":"login.html","/login.js":"login.js"}
                if path=="/editor" and not csrf:self.reply(303,"","text/plain",{"Location":"/login"});return
                if csrf:static.update({"/editor":"editor.html","/editor.js":"editor.js"})
                if path in static:
                    file=WEB/static[path];self.reply(200,file.read_bytes(),"text/html; charset=utf-8" if file.suffix==".html" else "text/javascript; charset=utf-8");return
                if path=="/api/grades":self.reply(200,j.get());return
                if path=="/health":self.reply(200,{"ok":True});return
                if path=="/robots.txt":self.reply(200,"User-agent: *\nDisallow: /\n","text/plain");return
                if path.startswith("/api/editor/"):
                    if not csrf:raise Problem(401,"Войди в редактор")
                    if path=="/api/editor/grades":self.reply(200,j.get(True));return
                    if path=="/api/editor/csrf":self.reply(200,{"csrf":csrf});return
            if method=="POST" and path=="/api/login":
                if not origin_ok:raise Problem(403,"Запрос запрещён")
                token=j.login(self.body_json().get("password"))
                self.reply(200,{"ok":True},extra={"Set-Cookie":"grades_session="+token+"; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800"});return
            if method in ("POST","PUT","DELETE") and path.startswith("/api/editor/"):
                if not csrf:raise Problem(401,"Войди в редактор")
                if not origin_ok or not hmac.compare_digest(csrf,self.headers.get("X-CSRF-Token","")):raise Problem(403,"Запрос запрещён")
                if path=="/api/editor/logout" and method=="POST":
                    j.logout(token);self.reply(200,{"ok":True},extra={"Set-Cookie":"grades_session=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"});return
                self.reply(200,j.mutate(path[len("/api/editor/"):],method,self.body_json() if method!="DELETE" else {}));return
            raise Problem(404,"Не найдено")
        except Problem as e:self.reply(e.status,{"error":e.msg})
        except sqlite3.IntegrityError:self.reply(409,{"error":"Такая запись уже существует"})
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception:self.reply(500,{"error":"Ошибка журнала"})
    do_GET=do_POST=do_PUT=do_DELETE=run
def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest="cmd",required=True)
    for name in ("init","verify"):
        p=sub.add_parser(name);p.add_argument("db")
    p=sub.add_parser("passwd");p.add_argument("auth")
    for name in ("backup","restore"):
        p=sub.add_parser(name);p.add_argument("source");p.add_argument("destination")
    p=sub.add_parser("serve");p.add_argument("--db",required=True);p.add_argument("--auth",required=True);p.add_argument("--origin",required=True);p.add_argument("--port",type=int,default=8765)
    a=parser.parse_args()
    if a.cmd=="init":init(a.db)
    elif a.cmd=="verify":print(json.dumps(verify(a.db)))
    elif a.cmd=="passwd":set_password(a.auth)
    elif a.cmd in ("backup","restore"):copydb(a.source,a.destination)
    else:
        verify(a.db);s=http.server.ThreadingHTTPServer(("127.0.0.1",a.port),Handler);s.journal=Journal(a.db,a.auth,a.origin);s.serve_forever()
if __name__=="__main__":main()
