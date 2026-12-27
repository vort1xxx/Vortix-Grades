import os, subprocess, unittest, pathlib, shutil, tempfile, json
ROOT=pathlib.Path(__file__).resolve().parents[1]
def dry(*args):
 return subprocess.run(['bash',str(ROOT/'install.sh'),'--domain','example.org','--ip','192.0.2.1','--dry-run',*args],capture_output=True,text=True)
class Installer(unittest.TestCase):
 def test_default(self):
  r=dry("--https-port","443");self.assertEqual(r.returncode,0,r.stderr);self.assertIn('https://example.org {',r.stdout);self.assertIn('redir https://example.org{uri} 308',r.stdout);self.assertNotIn('disable_tlsalpn_challenge',r.stdout)
 def test_8443(self):
  r=dry('--https-port','8443');self.assertEqual(r.returncode,0,r.stderr);self.assertIn('https://example.org:8443 {',r.stdout);self.assertIn('http://example.org {',r.stdout);self.assertIn('redir https://example.org:8443{uri} 308',r.stdout);self.assertIn('disable_tlsalpn_challenge',r.stdout);self.assertNotIn('Strict-Transport-Security',r.stdout);self.assertIn('issuer acme https://acme-v02.api.letsencrypt.org/directory',r.stdout)
 def test_invalid_port(self):
  for p in ['0','80','8765','65536','8443;echo','08443','abc']:
   with self.subTest(p=p):self.assertNotEqual(dry('--https-port',p).returncode,0)
 def test_proxy_mode(self):
  r=dry('--https-port','8443','--proxy-only');self.assertEqual(r.returncode,0);self.assertNotIn('reverse_proxy',r.stdout);self.assertIn('https://example.org:8443',r.stdout)
 def test_scripts(self):
  for script in ('install.sh','update.sh','grades'):
   subprocess.run(['bash','-n',str(ROOT/script)],check=True)
  res=subprocess.run(['bash',str(ROOT/'grades'),'help'],capture_output=True,text=True,check=True)
  for cmd in ('status','update','restart','logs','backup','restore','auto-update on','auto-update off','auto-update status'):self.assertIn('grades '+cmd,res.stdout)
 def test_manage_dialog_spacing(self):
  html=(ROOT/'web/editor.html').read_text()
  dialog=html.split('<dialog id="manageDialog">',1)[1].split('</dialog>',1)[0]
  self.assertEqual(dialog.count('class="manage-section"'),3)
  for control in ('newStudent','saveStudent','removeStudent','deleteStudent','removeWork','deleteWork','manageError','closeManage'):
   self.assertEqual(dialog.count(f'id="{control}"'),1)
  self.assertIn('#manageDialog .manage-stack{display:grid;gap:16px}',html)
  self.assertIn('#manageDialog .manage-section{display:grid;gap:10px;',html)
 @unittest.skipUnless(shutil.which('caddy'),'Caddy not installed')
 def test_caddy_adapt(self):
  for port in ['443','8443']:
   with tempfile.TemporaryDirectory() as td:
    p=pathlib.Path(td)/'Caddyfile';p.write_text(dry('--https-port',port).stdout.split('\n',1)[1]);r=subprocess.run(['caddy','adapt','--config',str(p),'--adapter','caddyfile'],capture_output=True,text=True,check=True)
    data=json.loads(r.stdout);listeners=[x for s in data['apps']['http']['servers'].values() for x in s['listen']];self.assertIn(':80',listeners);self.assertIn(':'+port,listeners)
    if port=='8443':self.assertNotIn(':443',listeners)
if __name__=='__main__':unittest.main()
