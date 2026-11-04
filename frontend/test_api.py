import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json, time, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PySide6.QtTest import QTest
from test_app import app
from app import Window

def wait(ms):
    until = time.monotonic() + ms / 1000
    while time.monotonic() < until:
        app.processEvents(); time.sleep(.01)

class Handler(BaseHTTPRequestHandler):
    response = {'action': 'silent', 'text': None}
    delay = 0
    requests = []
    def log_message(self, *args): pass
    def do_GET(self): self.output({'ok': True})
    def do_POST(self):
        Handler.requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
        time.sleep(Handler.delay); self.output(Handler.response)
    def output(self, data):
        try:
            self.send_response(200); self.send_header('Content-Type','application/json'); self.end_headers()
            self.wfile.write(json.dumps(data).encode())
        except (BrokenPipeError, ConnectionResetError): pass

class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever,daemon=True); cls.thread.start()
    @classmethod
    def tearDownClass(cls): cls.server.shutdown(); cls.server.server_close()
    def setUp(self):
        os.environ['SEATMATE_MODE']='server'
        os.environ['SEATMATE_API_URL']=f'http://127.0.0.1:{self.server.server_port}'
        Handler.delay=0; Handler.response={'action':'silent','text':None}
        self.w=Window(); self.w.mute.setChecked(True); wait(150)
    def tearDown(self):
        self.w.close(); os.environ['SEATMATE_MODE']='mock'; os.environ.pop('SEATMATE_API_URL',None)
    def test_health_silent_payload(self):
        self.assertIn('서버 연결됨',self.w.connection.text())
        self.w.request_reply('안녕'); wait(200)
        self.assertIn('조용히',self.w.body.text())
        self.assertEqual(Handler.requests[-1]['vehicle']['source'],'mock')
    def test_speak_and_permission(self):
        Handler.response={'action':'speak','text':'반가워요'}
        self.w.request_reply(); wait(200); self.assertEqual(self.w.body.text(),'반가워요')
        Handler.response={'action':'ask_permission','text':'이야기해도 될까요?'}
        self.w.request_reply(); wait(200); self.assertTrue(self.w.permission_pending)
        Handler.response={'action':'speak','text':'시작할게요'}
        self.w.choose(0); wait(200)
        self.assertTrue(Handler.requests[-1]['permissionGranted'])
        self.assertEqual(self.w.body.text(),'시작할게요')
    def test_decline_and_late_response(self):
        Handler.response={'action':'ask_permission','text':'이야기할까요?'}
        self.w.request_reply(); wait(200); self.w.choose(1)
        self.assertTrue(self.w.ctx.quiet)
        self.w.ctx.quiet=False; Handler.delay=.4; Handler.response={'action':'speak','text':'오래된 답변'}
        self.w.request_reply(); wait(80); self.w.stop(); before=self.w.body.text()
        wait(500); self.assertEqual(self.w.body.text(),before)
    def test_invalid_and_offline(self):
        Handler.response={'action':'invalid'}; self.w.request_reply(); wait(200)
        self.assertIn('형식 오류',self.w.badge.text())
        self.w.api.base_url='http://127.0.0.1:1'; self.w.request_reply(); wait(200)
        self.assertIn('연결 실패',self.w.body.text())

if __name__=='__main__': unittest.main()
