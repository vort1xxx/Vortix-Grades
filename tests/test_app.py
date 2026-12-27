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
        self.j.attempts=[time.monotonic()]*10
        with self.assertRaises(Problem) as e:self.j.login('example-password-01')
        self.assertEqual(e.exception.status,429)
    def test_http(self):
        s=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);s.journal=self.j;t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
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
