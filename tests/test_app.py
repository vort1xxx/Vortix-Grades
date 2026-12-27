import importlib.util, json, os, sqlite3, tempfile, threading, unittest
from pathlib import Path
from http.client import HTTPConnection
from app import *
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.d=Path(self.temp.name);self.db=self.d/'db';self.auth=self.d/'auth'
        init(self.db);self.auth.write_text(json.dumps({'password':password_hash('example-password-01')}));self.j=Journal(self.db,self.auth,'https://example.test:8443')
    def tearDown(self):self.temp.cleanup()
    def test_hash(self):
        s=password_hash('example-password-01')
        self.assertTrue(password_match('example-password-01',s));self.assertFalse(password_match('wrong',s));self.assertNotEqual(s,password_hash('example-password-01'))
    def test_empty(self):
        self.assertEqual(self.j.get(),{'entries':[],'students':[],'works':[]})
    def test_matrix(self):
        j=self.j
        j.mutate('students/batch','POST',{'students':['Учебный Пример']})
        j.mutate('works','POST',{'work':'Тест 1'})
        j.mutate('grades/batch','POST',{'entries':[{'fio':'Учебный Пример','work':'Тест 1','grade':'5'}]})
        p=j.get();self.assertEqual(p['entries'],[{'fio':'Учебный Пример','work':'Тест 1','grade':'5'}]);self.assertEqual(p['students'],['Учебный Пример'])
        i=j.get(True)['entries'][0]['id'];j.mutate('grades/'+str(i),'PUT',{'fio':'Учебный Пример','work':'Тест 1','grade':'4'});self.assertEqual(j.get()['entries'][0]['grade'],'4')
        for path,payload in [('works/delete',{'works':['Тест 1']}),('students/delete',{'students':['Учебный Пример']})]:
            with self.assertRaises(Problem):j.mutate(path,'POST',payload)
        j.mutate('grades/'+str(i),'DELETE',{});j.mutate('works/delete','POST',{'works':['Тест 1']});j.mutate('students/delete','POST',{'students':['Учебный Пример']});self.assertEqual(j.get(),{'entries':[],'students':[],'works':[]})
    def test_invalid_grade_or_work(self):
        for grade in ('5','10','зачёт','',None,5):
            with self.assertRaises(Problem):self.j.mutate('grades/batch','POST',{'entries':[{'fio':'Тест','work':'нет','grade':grade}]})
    def test_atomic_batch(self):
        self.j.mutate('works','POST',{'work':'Тест'})
        with self.assertRaises(Problem):self.j.mutate('grades/batch','POST',{'entries':[{'fio':'Тест','work':'Тест','grade':'5'},{'fio':'Другой','work':'Другая','grade':'5'}]})
        self.assertEqual(self.j.get()['students'],[])
    def test_backup_restore(self):
        self.j.mutate('students/batch','POST',{'students':['Пример']});b=self.d/'copy';copydb(self.db,b)
        self.assertEqual(verify(b),{'students':1,'works':0,'grade_entries':0})
        self.j.mutate('students/delete','POST',{'students':['Пример']})
        copydb(b,self.db);self.assertEqual(self.j.get()['students'],['Пример']);self.assertEqual(os.stat(self.db).st_mode&0o777,0o600)
    def test_upgrade_preserves(self):
        self.j.mutate('students/batch','POST',{'students':['Пример']});init(self.db);self.assertEqual(self.j.get()['students'],['Пример'])
    def test_bad_db(self):
        b=self.d/'bad'
        with sqlite3.connect(b) as c:c.execute('CREATE TABLE evil(val)')
        with self.assertRaises(ValueError):verify(b)
    def test_session_limit(self):
        token=self.j.login('example-password-01');self.assertTrue(self.j.session(token));self.j.logout(token);self.assertIsNone(self.j.session(token))
        for _ in range(4):self.j.login_limit.admit("127.0.0.1")
        with self.assertRaises(Problem) as e:self.j.login('example-password-01')
        self.assertEqual(e.exception.status,429);self.assertGreater(e.exception.retry_after,0)
    def test_read_snapshot_does_not_take_writer_lock(self):
        with read_tx(self.db) as reader:
            reader.execute("SELECT * FROM students").fetchall()
            writer=connect(self.db)
            try:writer.execute("BEGIN IMMEDIATE");writer.rollback()
            finally:writer.close()
    def test_rate_limits_and_expiry(self):
        t=[0];r=RateLimit(5,20,60,max_ips=8,clock=lambda:t[0])
        for _ in range(5):self.assertIsNone(r.admit("a"))
        self.assertEqual(r.admit("a"),60)
        for i in range(15):self.assertIsNone(r.admit(str(i)))
        self.assertEqual(r.admit("new"),60)
        self.assertLessEqual(len(r.clients),8);self.assertLessEqual(len(r.all),20)
        t[0]=59.1;self.assertEqual(r.admit("new"),1)
        t[0]=60;self.assertIsNone(r.admit("new"))
    def test_normal_class_load(self):
        # 26 classmates sharing one IP can load the page/assets and fetch grades.
        for _ in range(26*3):self.j.limit("/view","198.51.100.10")
        for _ in range(26*2):self.j.limit("/api/grades","198.51.100.10")
    def test_ip_spoofing(self):
        import email.message
        h=email.message.Message()
        for k,v in (("Host","example.test:8443"),("X-Forwarded-Host","example.test:8443"),("X-Forwarded-Proto","https"),("X-Forwarded-For","198.51.100.4")):h[k]=v
        self.assertEqual(client_identity("127.0.0.1",h,self.j.origin,True),"198.51.100.4")
        self.assertEqual(client_identity("127.0.0.1",h,self.j.origin,False),"127.0.0.1")
        self.assertEqual(client_identity("198.51.100.8",h,self.j.origin,True),"198.51.100.8")
        h["X-Forwarded-For"]="203.0.113.1"
        self.assertEqual(client_identity("127.0.0.1",h,self.j.origin,True),"127.0.0.1")
        del h["X-Forwarded-For"];h["X-Forwarded-For"]="203.0.113.1, 198.51.100.4"
        self.assertEqual(client_identity("127.0.0.1",h,self.j.origin,True),"127.0.0.1")
        self.assertEqual(ip_identity("::ffff:198.51.100.4"),"198.51.100.4")
        self.assertEqual(ip_identity("2001:db8:0:1::1"),ip_identity("2001:db8:0:1::ff"))
    def test_managed_caddy_detection(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        import subprocess
        cfg=self.d/"Caddyfile"
        cmd=["bash",str(Path(__file__).resolve().parents[1]/"install.sh"),"--domain","example.test","--ip","192.0.2.1","--https-port","8443","--dry-run"]
        config=subprocess.check_output(cmd,text=True).split("\n",1)[1]
        cfg.write_text(config)
        meta=SimpleNamespace(st_mode=stat.S_IFREG|0o644,st_uid=0)
        with patch.object(Path,"lstat",return_value=meta):
            self.assertTrue(trusted_managed_caddy("/etc/vortix-grades/auth.json",self.j.origin,cfg))
            self.assertFalse(trusted_managed_caddy(str(self.auth),self.j.origin,cfg))
            cfg.write_text(config+"\ntrusted_proxies static private_ranges")
            self.assertFalse(trusted_managed_caddy("/etc/vortix-grades/auth.json",self.j.origin,cfg))
            cfg.write_text(config);meta.st_mode=stat.S_IFREG|0o666
            self.assertFalse(trusted_managed_caddy("/etc/vortix-grades/auth.json",self.j.origin,cfg))
    def test_direct_health_bypasses_site_limit(self):
        self.j.site_limit=RateLimit(1,1,60);self.j.limit("/view","127.0.0.1")
        s=LimitedServer(("127.0.0.1",0),Handler);s.journal=self.j;t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        def req(headers):
            c=HTTPConnection("127.0.0.1",s.server_port,timeout=2);c.request("GET","/health",headers=headers)
            r=c.getresponse();status=r.status;r.read();c.close();return status
        try:
            self.assertEqual(req({"Host":"127.0.0.1:8765"}),200)
            self.assertEqual(req({"Host":"127.0.0.1:8765","X-Forwarded-For":"203.0.113.1"}),429)
            self.assertEqual(req({"Host":"example.test:8443"}),429)
        finally:s.shutdown();s.server_close();t.join()
    def test_hash_concurrency_bound(self):
        self.j.hash_slots.acquire();self.j.hash_slots.acquire()
        try:
            with self.assertRaises(Problem) as e:self.j.login("example-password-01","198.51.100.1")
            self.assertEqual(e.exception.status,429);self.assertEqual(e.exception.retry_after,2)
        finally:self.j.hash_slots.release();self.j.hash_slots.release()
    def test_rate_http(self):
        self.j.site_limit=RateLimit(2,10,60)
        self.j.api_limit=RateLimit(2,10,60)
        s=LimitedServer(("127.0.0.1",0),Handler);s.journal=self.j;t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        def req(path,spoof):
            c=HTTPConnection("127.0.0.1",s.server_port,timeout=2);c.request("GET",path,headers={"X-Forwarded-For":spoof});r=c.getresponse();out=(r.status,r.getheader("Retry-After"));r.read();c.close();return out
        try:
            for path in ("/view","/api/grades"):
                self.assertEqual(req(path,"198.51.100.1")[0],200)
                self.assertEqual(req(path,"198.51.100.2")[0],200)
                status,retry=req(path,"198.51.100.3");self.assertEqual(status,429);self.assertGreater(int(retry),0)
        finally:s.shutdown();s.server_close();t.join()
    def test_connection_limit_and_deadline(self):
        s=LimitedServer(("127.0.0.1",0),Handler,max_connections=1,deadline=.25);s.journal=self.j;t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        import socket
        idle=socket.create_connection(("127.0.0.1",s.server_port),timeout=2)
        try:
            idle.sendall(b"GET /view HTTP/1.1\r\n")
            deadline=time.monotonic()+1
            while s.slots.acquire(blocking=False):
                s.slots.release()
                if time.monotonic()>deadline:self.fail("Connection worker did not start")
                time.sleep(.005)
            c=HTTPConnection("127.0.0.1",s.server_port,timeout=2);c.request("GET","/view");r=c.getresponse();self.assertEqual(r.status,429);self.assertEqual(r.getheader("Retry-After"),"2");r.read();c.close()
            # Idle request expires, so the only worker is released.
            self.assertEqual(idle.recv(1024),b"")
            time.sleep(.03)
            c=HTTPConnection("127.0.0.1",s.server_port,timeout=2);c.request("GET","/view");r=c.getresponse();self.assertEqual(r.status,200);r.read();c.close()
        finally:idle.close();s.shutdown();s.server_close();t.join()
    def test_http(self):
        s=LimitedServer(('127.0.0.1',0),Handler);s.journal=self.j;t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        def request(m,p,b=None,headers=None):
            h=headers or {};c=HTTPConnection('127.0.0.1',s.server_port,timeout=3);c.request(m,p,json.dumps(b) if b is not None else None,h);r=c.getresponse();x=(r.status,dict(r.getheaders()),r.read());c.close();return x
        try:
            self.assertEqual(request('GET','/view')[0],200)
            self.assertEqual(request('GET','/editor')[0],303)
            self.assertEqual(request('GET','/api/editor/grades')[0],401)
            self.assertEqual(request('GET','/editor.js')[0],404)
            self.assertEqual(request('POST','/api/grades/batch',{})[0],404)
            self.assertEqual(request('POST','/api/editor/works',{})[0],401)
            self.assertEqual(request('POST','/api/login',{'password':'example-password-01'},{'Content-Type':'application/json'})[0],403)
            h={'Origin':'https://example.test:8443','Content-Type':'application/json'}
            st,headers,_=request('POST','/api/login',{'password':'example-password-01'},h)
            self.assertEqual(st,200);cookie=headers['Set-Cookie'];self.assertIn('Secure',cookie);self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Strict',cookie);h['Cookie']=cookie.split(';')[0]
            self.assertEqual(request('GET','/editor',headers=h)[0],200)
            self.assertEqual(request('POST','/api/editor/works',{'work':'Тест'},h)[0],403)
            h['X-CSRF-Token']=json.loads(request('GET','/api/editor/csrf',headers=h)[2])['csrf']
            self.assertEqual(request('POST','/api/editor/works',{'work':'Тест'},h)[0],200)
            self.assertEqual(json.loads(request('GET','/api/grades')[2])['works'],[{'work':'Тест'}])
            self.assertEqual(request('POST','/api/editor/works',{'work':'Чужой'},dict(h,Origin='https://evil.test'))[0],403)
            self.assertEqual(request('POST','/api/editor/logout',{},h)[0],200)
            self.assertEqual(request('GET','/api/editor/grades',headers=h)[0],401)
        finally:s.shutdown();s.server_close();t.join()
if __name__=='__main__':unittest.main()
