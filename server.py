#!/usr/bin/env python3
"""ExamPro local REST API with authenticated routes and allowlisted assets."""
import argparse
import base64
import binascii
from collections import defaultdict, deque
from http.cookies import SimpleCookie, CookieError
import http.server
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import urllib.parse
import db
import application_data

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('EXAMPRO_PORT', '8000'))
HOST = os.environ.get('EXAMPRO_HOST', '127.0.0.1')
PUBLIC_ASSETS = {'index.html','about.html','login.html','register.html','dashboard.html',
    'profile.html','test.html','result.html','admin.html','theme.css','api.js',
    'device_monitor.js','watermark_encoder.js','gaze_monitor.js','face_verify.js','watermark_demo.js','html2canvas-1.4.1.min.js',
    'AKG_front.png','AKG_logo.png','final_premium_bg.png','local-data.js'}

# Only files recorded by the pinned model installer are publicly available.
asset_manifest = ROOT / 'assets/manifest.json'
if asset_manifest.exists():
    for filename in json.loads(asset_manifest.read_text()).get('files', {}):
        if filename.startswith('assets/') and '..' not in Path(filename).parts:
            PUBLIC_ASSETS.add(filename)


class ExamProHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler):
        super().__init__(address, handler)
        self.attempts = defaultdict(deque)
        self.attempt_lock = threading.Lock()


class ExamProHandler(http.server.SimpleHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def __init__(self, *args, **kwargs):
        kwargs['directory'] = str(ROOT)
        super().__init__(*args, **kwargs)

    def end_headers(self):
        for key,value in {'X-Content-Type-Options':'nosniff','Referrer-Policy':'same-origin',
            'X-Frame-Options':'DENY','Permissions-Policy':'camera=(self), microphone=()',
            'Cache-Control':'no-store'}.items():
            self.send_header(key,value)
        super().end_headers()

    def send_json(self, data, status=200, cookie=None):
        body=json.dumps(data,allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        if cookie:
            self.send_header('Set-Cookie',cookie)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_head(self):
        path=urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path == '/diagnostics.html':
            self.send_response(302)
            self.send_header('Location','/login.html')
            self.send_header('Content-Length','0')
            self.end_headers()
            return None
        relative='index.html' if path=='/' else path.lstrip('/')
        target=ROOT/relative
        if relative not in PUBLIC_ASSETS or target.is_symlink() or not target.resolve().is_relative_to(ROOT):
            self.send_error(404,'Not found')
            return None
        return super().send_head()

    def parse_json_body(self):
        if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
            raise db.AppError('Use application/json with Content-Length',415)
        try:
            length=int(self.headers.get('Content-Length','0'))
        except ValueError:
            raise db.AppError('Invalid Content-Length')
        if length<0 or length>1024*1024:
            self.close_connection=True
            raise db.AppError('Request body exceeds 1 MB',413)
        if not length:
            return {}
        try:
            raw=self.rfile.read(length)
            if len(raw)!=length:
                raise ValueError()
            def reject_constant(value):
                raise ValueError('Nonfinite JSON value')
            body=json.loads(raw.decode('utf-8'),parse_constant=reject_constant)
        except (ValueError,UnicodeError):
            raise db.AppError('Invalid JSON body')
        if not isinstance(body,dict):
            raise db.AppError('JSON body must be an object')
        return body

    def token(self):
        authorization=self.headers.get('Authorization','')
        if authorization:
            return authorization[7:] if authorization.startswith('Bearer ') else ''
        try:
            cookie=SimpleCookie(self.headers.get('Cookie',''))
            return cookie['exampro_session'].value if 'exampro_session' in cookie else ''
        except CookieError:
            return ''

    def require_user(self,admin=False):
        user=db.session_user(self.token())
        if admin and user['role']!='admin':
            raise db.AppError('Administrator permission required',403)
        return user

    def cookie(self,token='',expired=False):
        secure='; Secure' if os.environ.get('EXAMPRO_SECURE_COOKIE')=='1' else ''
        return f'exampro_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={0 if expired else 28800}{secure}'

    def rate_limit(self,action,maximum,window):
        with self.server.attempt_lock:
            now=time.monotonic()
            for key in list(self.server.attempts):
                if not self.server.attempts[key] or self.server.attempts[key][-1]<now-3600:
                    del self.server.attempts[key]
            bucket=self.server.attempts[(self.client_address[0],action)]
            while bucket and bucket[0]<=now-window:
                bucket.popleft()
            if len(bucket)>=maximum:
                raise db.AppError('Too many requests; try again later',429)
            bucket.append(now)

    def handle_api(self,operation):
        try:
            origin=self.headers.get('Origin')
            host=self.headers.get('Host','')
            if (origin and origin not in (f'http://{host}',f'https://{host}')) or self.headers.get('Sec-Fetch-Site')=='cross-site':
                raise db.AppError('Cross-origin requests are not allowed',403)
            operation()
        except db.AppError as error:
            self.send_json({'success':False,'error':str(error)},error.status)
        except sqlite3.IntegrityError:
            self.send_json({'success':False,'error':'Record conflicts with existing data'},409)
        except (sqlite3.Error,KeyError,TypeError,ValueError):
            logging.exception('API operation failed')
            self.send_json({'success':False,'error':'Unable to process request'},500)

    def do_GET(self):
        if urllib.parse.urlsplit(self.path).path.startswith('/api/'):
            self.handle_api(self.get_api)
        else:
            super().do_GET()

    def do_HEAD(self):
        if urllib.parse.urlsplit(self.path).path.startswith('/api/'):
            self.handle_api(self.get_api)
        else:
            super().do_HEAD()

    def do_OPTIONS(self):
        self.send_json({'success':False,'error':'Cross-origin access is disabled'},405)

    def get_api(self):
        path=urllib.parse.urlsplit(self.path).path
        if path=='/api/health':
            self.send_json({'success':True,'service':'ExamPro','backend':'python-sqlite'})
            return
        user=self.require_user(admin=path.startswith('/api/admin/'))
        resource=re.fullmatch(r'/api/data/([A-Za-z]+)(?:/([A-Za-z0-9_-]+))?',path)
        if resource:
            data={'records':application_data.read(user,*resource.groups())}
        elif path=='/api/biometrics':
            row=db.get_student_by_id(user['id'])
            data={'descriptor':json.loads(row['face_descriptor']) if row['biometric_consent_at'] and row['face_descriptor'] else None}
        elif path=='/api/auth/me':
            data={'user':user}
        elif path=='/api/tests':
            tests=[]
            for test in db.get_active_tests():
                try:
                    db.check_exam_available(test,user)
                    tests.append(test)
                except db.AppError:
                    pass
            data={'tests':tests}
        elif re.fullmatch(r'/api/tests/[^/]+',path):
            test=db.get_test_details(path.split('/')[3],False)
            db.check_exam_available(test,user)
            data={'test':test}
        elif path=='/api/results':
            data={'results':db.get_student_results(user['id'])}
        elif path=='/api/admin/stats':
            data={'stats':db.get_admin_dashboard_stats()}
        elif path=='/api/admin/malpractice':
            data={'logs':db.get_malpractice_logs()}
        elif path=='/api/announcements':
            conn=db.get_connection()
            try:
                data={'announcements':[dict(r) for r in conn.execute('SELECT * FROM announcements ORDER BY created_at DESC LIMIT 10')]}
            finally:
                conn.close()
        else:
            raise db.AppError('Endpoint not found',404)
        self.send_json({'success':True,**data})

    def do_POST(self):
        self.handle_api(self.post_api)

    def post_api(self):
        path=urllib.parse.urlsplit(self.path).path
        body=self.parse_json_body()
        if path=='/api/auth/register':
            self.rate_limit('registration',10,3600)
            student_id=db.create_student(body)
            self.send_json({'success':True,'student_id':student_id,'message':'Account created; sign in to continue'},201)
            return
        if path=='/api/auth/login':
            self.rate_limit('login',20,300)
            token,expires,user=db.authenticate(body.get('email'),body.get('password'))
            self.send_json({'success':True,'token':token,'expires_at':expires,'user':user},cookie=self.cookie(token))
            return
        user=self.require_user(admin=path.startswith('/api/admin/') or path.startswith('/api/forensic/'))
        resource=re.fullmatch(r'/api/data/([A-Za-z]+)(?:/([A-Za-z0-9_-]+))?',path)
        if resource:
            kind,record_id=resource.groups()
            if body.get('operation')=='delete':
                application_data.delete(user,kind,record_id)
                self.send_json({'success':True})
            else:
                record_id=application_data.write(user,kind,body.get('data'),record_id,body.get('merge',False))
                self.send_json({'success':True,'id':record_id})
            return
        if path in ('/api/biometrics/enroll','/api/biometrics/delete'):
            descriptor=None if path.endswith('/delete') else db.validate_descriptor(body.get('descriptor'),body.get('consent'))
            if not descriptor and not path.endswith('/delete'):
                raise db.AppError('A genuine face descriptor is required')
            conn=db.get_connection()
            try:
                with conn:
                    conn.execute('UPDATE students SET face_descriptor=?,biometric_consent_at=? WHERE id=?',
                        (json.dumps(descriptor) if descriptor else None,db.utcnow().isoformat() if descriptor else None,user['id']))
            finally:
                conn.close()
            self.send_json({'success':True})
            return
        if path=='/api/auth/logout':
            db.logout(self.token())
            self.send_json({'success':True},cookie=self.cookie(expired=True))
            return
        if path=='/api/auth/password':
            db.change_password(user['id'],body.get('current_password'),body.get('new_password'))
            self.send_json({'success':True,'message':'Password changed; sign in again'},cookie=self.cookie(expired=True))
            return
        if path=='/api/forensic/investigate':
            self.rate_limit('forensic',10,60)
            encoded=body.get('image_base64')
            if not isinstance(encoded,str) or not encoded:
                raise db.AppError('An image is required')
            if encoded.startswith('data:'):
                encoded=encoded.split(',',1)[-1]
            try:
                image_bytes=base64.b64decode(encoded,validate=True)
            except (ValueError,binascii.Error):
                raise db.AppError('Invalid base64 image')
            if not (image_bytes.startswith(b'\x89PNG\r\n\x1a\n') or image_bytes.startswith(b'\xff\xd8\xff')):
                raise db.AppError('Use a PNG or JPEG image')
            try:
                os.environ.setdefault('OPENCV_IO_MAX_IMAGE_PIXELS',str(4096*4096))
                import cv2
                import numpy as np
                from watermark_research import decode_array
            except ImportError:
                self.send_json({'success':False,'status':'unavailable','error':'Start the server with .venv/bin/python for watermark analysis.'},503)
                return
            try:
                image=cv2.imdecode(np.frombuffer(image_bytes,dtype=np.uint8),cv2.IMREAD_COLOR)
            except cv2.error:
                raise db.AppError('Invalid image or image dimensions exceed the supported limit')
            if image is None or min(image.shape[:2])<64 or max(image.shape[:2])>4096:
                raise db.AppError('Use an original-scale crop between 64 and 4096 pixels per side')
            conn=db.get_connection()
            try:
                rows=conn.execute('''SELECT e.id AS session_id,e.student_id AS uid,e.test_id AS exam_id,
                    e.watermark_hour AS hour_token,s.name,s.register_number FROM exam_sessions e
                    JOIN students s ON s.id=e.student_id WHERE e.watermark_hour IS NOT NULL ORDER BY e.start_time DESC LIMIT 200''').fetchall()
            finally:
                conn.close()
            result=decode_array(image,[dict(r) for r in rows])
            self.send_json({'success':True,'analysis':result})
            return
        match=re.fullmatch(r'/api/tests/([^/]+)/(start|answers|submit)',path)
        if match or path=='/api/proctor/violation':
            if user['role']!='student':
                raise db.AppError('Student account required',403)
            if body.get('student_id',user['id'])!=user['id']:
                raise db.AppError('Cannot act for another student',403)
            if match:
                test_id,action=match.groups()
                if action=='start':
                    data={'session':db.start_exam_session(user['id'],test_id)}
                elif action=='answers':
                    data=db.save_answers(body.get('session_id'),user['id'],test_id,body.get('answers'))
                else:
                    auto=body.get('auto_submitted',False)
                    if type(auto) is not bool:
                        raise db.AppError('auto_submitted must be a boolean')
                    data={'result':db.grade_and_save_result(body.get('session_id'),user['id'],test_id,body.get('answers'),auto)}
            else:
                self.rate_limit('monitoring',120,60)
                data=db.log_malpractice(user['id'],body.get('test_id'),body.get('type'),body.get('severity','warning'),body.get('details',''),body.get('session_id'),body.get('event_id'),body.get('source'),body.get('metrics'))
                data['message']='Exam terminated after three violations' if data['terminated'] else 'Monitoring event recorded'
            self.send_json({'success':True,**data})
            return
        raise db.AppError('Endpoint not found',404)


def run_server():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo',action='store_true',help='Explicitly seed sample records and demo accounts')
    args=parser.parse_args()
    db.init_db(seed_demo=args.demo)
    with ExamProHTTPServer((HOST,PORT),ExamProHandler) as httpd:
        maintenance_stop = threading.Event()
        def expire_attempts():
            while not maintenance_stop.wait(30):
                try:
                    db.finalize_expired_sessions()
                except Exception:
                    logging.exception('Expired-attempt finalization failed')
        maintenance_thread = threading.Thread(target=expire_attempts,daemon=True)
        maintenance_thread.start()
        print(f'ExamPro backend: http://{HOST}:{PORT}',flush=True)
        print('Database and source downloads are blocked. Ctrl+C stops the server.',flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            maintenance_stop.set()
            maintenance_thread.join(timeout=2)


if __name__=='__main__':
    run_server()
