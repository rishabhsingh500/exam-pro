#!/usr/bin/env python3
"""Security and examination regression tests. Never write to the project's database."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest
import uuid
import db
import server


class QuietHandler(server.ExamProHandler):
    def log_message(self, *args):
        pass


class TestExamProSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_db = db.DB_FILE
        cls.tmp = tempfile.TemporaryDirectory(prefix='exampro-tests-')
        db.DB_FILE = str(Path(cls.tmp.name) / 'test.db')
        try:
            db.init_db(seed_demo=True)
            cls.student = db.get_student_by_email('rishabh@akg.edu')
            cls.other = db.get_student_by_email('kartik@akg.edu')
            cls.admin_token = db.authenticate('admin@akg.edu', 'admin123')[0]
            cls.student_token = db.authenticate('rishabh@akg.edu', 'student123')[0]
            cls.other_token = db.authenticate('kartik@akg.edu', 'student123')[0]
            cls.httpd = server.ExamProHTTPServer(('127.0.0.1', 0), QuietHandler)
            cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
            cls.thread.start()
        except Exception:
            db.DB_FILE = cls.original_db
            cls.tmp.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join()
        db.DB_FILE = cls.original_db
        cls.tmp.cleanup()

    def setUp(self):
        with self.httpd.attempt_lock:
            self.httpd.attempts.clear()
        self.test_id = 'test_' + uuid.uuid4().hex
        conn = db.get_connection()
        with conn:
            conn.execute('INSERT INTO tests (id,title,subject,duration_mins,total_marks,marks_per_question) VALUES (?,?,?,?,?,?)',
                         (self.test_id, 'Regression exam', 'Computer science', 30, 10, 5))
            for i in range(2):
                conn.execute('INSERT INTO questions (test_id,question_text,options,correct_index) VALUES (?,?,?,?)',
                             (self.test_id, f'Question {i}', '["A","B"]', 1))
        conn.close()

    def req(self, path, body=None, token=None, method=None, headers=None, raw=None):
        request_headers = dict(headers or {})
        if token:
            request_headers['Authorization'] = 'Bearer ' + token
        if body is not None:
            raw = json.dumps(body).encode()
            request_headers['Content-Type'] = 'application/json'
        conn = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        try:
            conn.request(method or ('POST' if body is not None or raw is not None else 'GET'), path,
                         body=raw, headers=request_headers)
            response = conn.getresponse()
            payload = response.read()
            try:
                value = json.loads(payload)
            except (ValueError, UnicodeError):
                value = payload
            return response.status, value, dict(response.getheaders())
        finally:
            conn.close()

    def start(self, token=None):
        status, value, _ = self.req(f'/api/tests/{self.test_id}/start', {}, token or self.student_token)
        self.assertEqual(status, 200, value)
        return value['session']['session_id']

    def test_course_and_branch_audience(self):
        import application_data
        admin = db.get_student_by_email('admin@akg.edu')
        student = db.get_student_by_email('rishabh@akg.edu')
        application_data.write(admin, 'students', {'course':'BTech','branch':'CSE'}, student['id'])
        student = db.get_student_by_id(student['id'])
        test_id = application_data.write(admin, 'tests', {
            'title':'Audience check','subject':'DBMS','isActive':True,
            'courses':['BTech'],'branches':['CSE'],'departments':['ALL'],
            'questions':[{'question':'Sample?','options':['Yes','No'],'correctIndex':0}]})
        test = db.get_test_details(test_id)
        self.assertEqual(test['courses'], ['BTech'])
        self.assertEqual(test['branches'], ['CSE'])
        db.check_exam_available(test, student)
        db.check_exam_available(test, {**student, 'course':'B.Tech', 'branch':'cse'})
        for changes in ({'course':'MTech'}, {'branch':'IT'}, {'course':''}):
            with self.assertRaises(db.AppError):
                db.check_exam_available(test, {**student, **changes})
        self.assertIn(test_id, [t['id'] for t in application_data.read(student,'tests')])
        self.assertNotIn(test_id, [t['id'] for t in application_data.read({**student,'branch':'IT'},'tests')])
        with self.assertRaises(db.AppError):
            application_data.write(student,'students',{'course':'MTech'}, student['id'])
        # Metadata-only edits preserve both filters.
        application_data.write(admin,'tests',{'title':'Audience updated'},test_id)
        self.assertEqual(db.get_test_details(test_id)['branches'], ['CSE'])

    def test_device_alerts_share_three_strike_policy(self):
        session = self.start()
        for index, kind in enumerate(('phone_detected','laptop_detected','screen_detected'),1):
            status, response, _ = self.req('/api/proctor/violation', {
                'test_id':self.test_id,'session_id':session,'type':kind,
                'event_id':'device_event_'+str(index),'source':'coco_ssd_devices',
                'metrics':{'detection_score':.88,'object_count':1,'observed_seconds':1.5,'inference_ms':100}
            }, self.student_token)
            self.assertEqual(status,200,response)
            self.assertEqual(response['violation_count'],index)
            self.assertEqual(response['terminated'],index==3)
        status, _, _ = self.req(f'/api/tests/{self.test_id}/answers', {'session_id':session,'answers':{}}, self.student_token)
        self.assertEqual(status,409)

    def test_simplified_exam_and_login_flow(self):
        status,page,_=self.req('/test.html')
        self.assertEqual(status,200)
        page=page.decode()
        for removed in ('watermarkDemoEnabled','watermarkDemoTools','downloadWatermarkDemo'):
            self.assertNotIn(removed,page)
        self.assertIn('id="examproWatermark"',page)
        self.assertNotIn('WatermarkEngine.applyToBackground',page)
        self.assertIn('navigator.mediaDevices.getUserMedia',page)
        self.assertNotIn('Forensic Watermark',self.req('/admin.html')[1].decode())
        login=self.req('/login.html')[1].decode()
        self.assertNotIn('Monitoring checks',login)
        status,_,headers=self.req('/diagnostics.html')
        self.assertEqual(status,302)
        self.assertEqual(headers['Location'],'/login.html')

    def test_exam_has_visible_exampro_brand_without_identity_markers(self):
        status, started, _ = self.req(f'/api/tests/{self.test_id}/start',{},self.student_token)
        self.assertEqual(status,200)
        self.assertNotIn('session_marker',started['session'])
        page=self.req('/test.html')[1].decode()
        for removed in ('id="sessionMarker"','id="sessionMarkerPanel"','id="visibleExamWatermark"','id="examTraceLabel"','class="exam-assistance-notice"'):
            self.assertNotIn(removed,page)
        self.assertIn('id="examproWatermark"',page)
        self.assertNotIn('WatermarkEngine.applyToBackground',page)
        self.assertEqual(self.req('/assets/../exampro.db')[0],404)

    def test_expired_attempt_finalizes_without_browser(self):
        session=self.start()
        db.save_answers(session,self.student['id'],self.test_id,{'0':1})
        conn=db.get_connection()
        with conn: conn.execute("UPDATE exam_sessions SET deadline='2000-01-01T00:00:00+00:00' WHERE id=?",(session,))
        conn.close()
        self.assertGreaterEqual(db.finalize_expired_sessions(),1)
        self.assertEqual(db.finalize_expired_sessions(),0)
        conn=db.get_connection()
        try:
            result=conn.execute('SELECT * FROM results WHERE session_id=?',(session,)).fetchone()
            self.assertEqual(result['score'],5)
            self.assertEqual(result['auto_submitted'],1)
        finally: conn.close()

    def test_retention_preview_is_not_destructive(self):
        import maintenance
        conn=db.get_connection()
        with conn:
            conn.execute("UPDATE students SET face_descriptor='[0.1]',biometric_consent_at='2000-01-01T00:00:00+00:00' WHERE id=?",(self.other['id'],))
        conn.close()
        report=maintenance.retention_report(90,365000,False)
        self.assertGreaterEqual(report['expired_biometric_templates'],1)
        self.assertIsNotNone(db.get_student_by_id(self.other['id'])['face_descriptor'])
        maintenance.retention_report(90,365000,True)
        self.assertIsNone(db.get_student_by_id(self.other['id'])['face_descriptor'])

    def test_public_assets_and_private_get_head(self):
        self.assertEqual(self.req('/')[0], 200)
        for asset in ('watermark_demo.js','html2canvas-1.4.1.min.js'):
            self.assertEqual(self.req('/'+asset)[0],200)
        for method in ('GET', 'HEAD'):
            for path in ('/exampro.db', '/db.py', '/server.py', '/firestore.rules', '/requirements.txt',
                         '/.backups/', '/%65xampro.db', '/../db.py', '/Research_Plan_ExamPro_AKG.pdf'):
                self.assertEqual(self.req(path, method=method)[0], 404, (method, path))

    def test_private_api_requires_real_token(self):
        for path in ('/api/tests', '/api/admin/stats', '/api/admin/malpractice', '/api/results', '/api/auth/me'):
            self.assertEqual(self.req(path)[0], 401)
            self.assertEqual(self.req(path, token='tok_forged')[0], 401)

    def test_roles_are_enforced(self):
        self.assertEqual(self.req('/api/admin/stats', token=self.student_token)[0], 403)
        self.assertEqual(self.req('/api/admin/malpractice', token=self.admin_token)[0], 200)
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/start', {}, self.admin_token)[0], 403)

    def test_resource_permissions_and_answer_keys(self):
        for kind in ('students','tests','announcements','staff'):
            self.assertEqual(self.req('/api/data/'+kind,{'data':{}},self.student_token)[0],403)
        student_data=self.req('/api/data/students',token=self.student_token)[1]['records']
        self.assertEqual([s['id'] for s in student_data],[self.student['id']])
        for s in self.req('/api/data/students',token=self.admin_token)[1]['records']:
            self.assertNotIn('face_descriptor',s)
            self.assertNotIn('password_hash',s)
        student_test=self.req('/api/data/tests/'+self.test_id,token=self.student_token)[1]['records'][0]
        admin_test=self.req('/api/data/tests/'+self.test_id,token=self.admin_token)[1]['records'][0]
        self.assertNotIn('correctIndex',student_test['questions'][0])
        self.assertIn('correctIndex',admin_test['questions'][0])

    def test_admin_assessment_creation_edit_lock_and_archive(self):
        data={'title':'API exam','subject':'Testing','duration':10,'marksPerQuestion':3,'isActive':True,
              'questions':[{'question':'Choose B','options':['A','B'],'correctIndex':1}]}
        status,result,_=self.req('/api/data/tests',{'data':data},self.admin_token)
        self.assertEqual(status,200,result)
        test_id=result['id']
        self.assertEqual(self.req('/api/data/tests/'+test_id,token=self.admin_token)[1]['records'][0]['totalMarks'],3)
        self.assertEqual(self.req('/api/tests/'+test_id+'/start',{},self.student_token)[0],200)
        self.assertEqual(self.req('/api/data/tests/'+test_id,{'data':{'marksPerQuestion':20}},self.admin_token)[0],409)
        data['questions'][0]['correctIndex']=0
        self.assertEqual(self.req('/api/data/tests/'+test_id,{'data':data},self.admin_token)[0],409)
        self.assertEqual(self.req('/api/data/tests/'+test_id,{'operation':'delete'},self.admin_token)[0],200)
        self.assertEqual(self.req('/api/tests/'+test_id,token=self.student_token)[0],404)

    def test_resource_partial_updates_preserve_existing_fields(self):
        for kind in ('staff','courses','notifications'):
            status,created,_=self.req('/api/data/'+kind,{'data':{'name':'Original','email':'directory@example.com'}},self.admin_token)
            self.assertEqual(status,200)
            path='/api/data/'+kind+'/'+created['id']
            self.assertEqual(self.req(path,{'data':{'name':'Updated'},'merge':True},self.admin_token)[0],200)
            record=self.req(path,token=self.admin_token)[1]['records'][0]
            self.assertEqual(record['name'],'Updated')
            self.assertEqual(record['email'],'directory@example.com')
        _,created,_=self.req('/api/data/announcements',{'data':{'title':'Original title','text':'First message'}},self.admin_token)
        path='/api/data/announcements/'+created['id']
        self.assertEqual(self.req(path,{'data':{'text':'Updated message'},'merge':True},self.admin_token)[0],200)
        record=self.req(path,token=self.admin_token)[1]['records'][0]
        self.assertEqual(record['title'],'Original title')
        self.assertEqual(record['text'],'Updated message')

    def test_archived_account_cannot_login_or_keep_session(self):
        email='archive-'+uuid.uuid4().hex+'@example.com'
        student_id=db.create_student({'name':'Archive trial','email':email,'password':'archive-pass-123'})
        token=db.authenticate(email,'archive-pass-123')[0]
        self.assertEqual(self.req('/api/data/students/'+student_id,{'operation':'delete'},self.admin_token)[0],200)
        self.assertEqual(self.req('/api/auth/me',token=token)[0],401)
        self.assertEqual(self.req('/api/auth/login',{'email':email,'password':'archive-pass-123'})[0],401)

    def test_private_biometrics_and_deletion(self):
        self.assertEqual(self.req('/api/biometrics')[0],401)
        self.assertEqual(self.req('/api/biometrics/enroll',{'descriptor':[0.12]*128,'consent':True},self.student_token)[0],200)
        self.assertEqual(len(self.req('/api/biometrics',token=self.student_token)[1]['descriptor']),128)
        self.assertIsNone(self.req('/api/biometrics',token=self.other_token)[1]['descriptor'])
        self.assertEqual(self.req('/api/biometrics/delete',{},self.student_token)[0],200)
        self.assertIsNone(self.req('/api/biometrics',token=self.student_token)[1]['descriptor'])

    def test_password_change_revokes_all_sessions(self):
        email='password-'+uuid.uuid4().hex+'@example.com'
        db.create_student({'name':'Password trial','email':email,'password':'old-password-123'})
        first=db.authenticate(email,'old-password-123')[0]
        second=db.authenticate(email,'old-password-123')[0]
        self.assertEqual(self.req('/api/auth/password',{'current_password':'old-password-123','new_password':'new-password-123'},first)[0],200)
        for token in (first,second):
            self.assertEqual(self.req('/api/auth/me',token=token)[0],401)
        self.assertEqual(self.req('/api/auth/login',{'email':email,'password':'new-password-123'})[0],200)

    def test_cannot_self_register_admin(self):
        status, _, _ = self.req('/api/auth/register', {'name': 'Attacker', 'email': 'attacker@example.com',
                                   'password': 'secure-pass-123', 'role': 'admin'})
        self.assertEqual(status, 403)
        self.assertIsNone(db.get_student_by_email('attacker@example.com'))

    def test_registration_normalization_and_duplicate(self):
        payload = {'name': 'New Student', 'email': ' NEW@example.com ', 'password': 'secure-pass-123'}
        self.assertEqual(self.req('/api/auth/register', payload)[0], 201)
        user = db.get_student_by_email('new@example.com')
        self.assertEqual(user['role'], 'student')
        self.assertEqual(self.req('/api/auth/register', payload)[0], 409)

    def test_passwords_use_unique_salts(self):
        a, b = db.hash_password('same-password'), db.hash_password('same-password')
        self.assertNotEqual(a, b)
        self.assertTrue(db.verify_password('same-password', a))
        self.assertFalse(db.verify_password('wrong-password', a))

    def test_legacy_password_upgraded_at_login(self):
        legacy = hashlib.sha256(('student123' + 'exampro_akg_secure_salt_2026').encode()).hexdigest()
        conn = db.get_connection()
        with conn:
            conn.execute('UPDATE students SET password_hash=? WHERE id=?', (legacy, self.other['id']))
        conn.close()
        status, data, _ = self.req('/api/auth/login', {'email': self.other['email'], 'password': 'student123'})
        self.assertEqual(status, 200, data)
        self.assertTrue(db.get_student_by_id(self.other['id'])['password_hash'].startswith('pbkdf2_sha256$'))

    def test_cookie_private_profile_and_logout(self):
        status, data, headers = self.req('/api/auth/login', {'email': self.student['email'], 'password': 'student123'})
        self.assertEqual(status, 200)
        cookie = headers['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        self.assertEqual(self.req('/api/auth/me', headers={'Cookie': cookie.split(';')[0]})[0], 200)
        self.assertNotIn('password_hash', data['user'])
        self.assertNotIn('face_descriptor', data['user'])
        self.assertEqual(self.req('/api/auth/logout', {}, data['token'])[0], 200)
        self.assertEqual(self.req('/api/auth/me', token=data['token'])[0], 401)

    def test_session_tokens_hashed_and_expire(self):
        token = db.authenticate(self.student['email'], 'student123')[0]
        conn = db.get_connection()
        with conn:
            row = conn.execute('SELECT * FROM auth_sessions WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
            self.assertIsNotNone(row)
            self.assertNotEqual(row['token_hash'], token)
            conn.execute("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00+00:00' WHERE token_hash=?", (row['token_hash'],))
        conn.close()
        self.assertEqual(self.req('/api/auth/me', token=token)[0], 401)

    def test_invalid_login_and_input_validation(self):
        self.assertEqual(self.req('/api/auth/login', {'email': self.student['email'], 'password': 'wrong'})[0], 401)
        for payload in ({'name': [], 'email': 'x', 'password': '12345678'},
                        {'name': 'X', 'email': 'bad', 'password': '12345678'},
                        {'name': 'X', 'email': 'x@example.com', 'password': 'short'}):
            self.assertEqual(self.req('/api/auth/register', payload)[0], 400)

    def test_malformed_body_and_cross_origin(self):
        for raw in (b'{', b'[]', b'{"n":NaN}', b'\xff'):
            self.assertEqual(self.req('/api/auth/login', raw=raw, headers={'Content-Type': 'application/json'})[0], 400)
        self.assertEqual(self.req('/api/auth/login', raw=b'email=x')[0], 415)
        self.assertEqual(self.req('/api/auth/logout', {}, self.student_token, headers={'Origin': 'https://untrusted.example'})[0], 403)
        self.assertEqual(self.req('/api/auth/login', raw=b'', headers={'Content-Type':'application/json','Content-Length':'1048577'})[0], 413)

    def test_questions_hide_answers(self):
        status, data, _ = self.req(f'/api/tests/{self.test_id}', token=self.student_token)
        self.assertEqual(status, 200)
        for q in data['test']['questions']:
            self.assertNotIn('correctIndex', q)
            self.assertNotIn('correct_index', q)

    def test_start_resumes_existing_attempt(self):
        self.assertEqual(self.start(), self.start())

    def test_cannot_impersonate_or_submit_without_session(self):
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/start', {'student_id': self.other['id']}, self.student_token)[0], 403)
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/submit', {'answers': {}}, self.student_token)[0], 404)

    def test_other_student_cannot_modify_attempt(self):
        session = self.start()
        for action in ('answers', 'submit'):
            self.assertEqual(self.req(f'/api/tests/{self.test_id}/{action}', {'session_id':session,'answers':{'0':1}}, self.other_token)[0], 404)

    def test_save_resume_grade_and_duplicate_submission(self):
        session = self.start()
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/answers', {'session_id':session,'answers':{'0':1}}, self.student_token)[0], 200)
        resumed = self.req(f'/api/tests/{self.test_id}/start', {}, self.student_token)[1]['session']
        self.assertEqual(resumed['answers'], {'0':1})
        payload = {'session_id':session, 'answers':{'0':1,'1':0}, 'malpractice':True}
        status, data, _ = self.req(f'/api/tests/{self.test_id}/submit', payload, self.student_token)
        self.assertEqual(status, 200)
        self.assertEqual((data['result']['score'], data['result']['percentage']), (5,50.0))
        self.assertFalse(data['result']['malpractice'])
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/submit', payload, self.student_token)[0], 409)
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/start', {}, self.student_token)[0], 409)

    def test_invalid_answers_rejected(self):
        session = self.start()
        for answers in ([], {'99':1}, {'0':True}, {'0':-1}, {'0':2}, {'00':1}, {'0':'1'}):
            self.assertEqual(self.req(f'/api/tests/{self.test_id}/answers', {'session_id':session,'answers':answers}, self.student_token)[0], 400)

    def test_deadline_grades_only_saved_answers(self):
        session = self.start()
        db.save_answers(session, self.student['id'], self.test_id, {'0':1})
        conn = db.get_connection()
        with conn:
            conn.execute("UPDATE exam_sessions SET deadline='2000-01-01T00:00:00+00:00' WHERE id=?", (session,))
        conn.close()
        payload = {'session_id':session,'answers':{'0':1,'1':1}}
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/answers',payload,self.student_token)[0],409)
        status, data, _ = self.req(f'/api/tests/{self.test_id}/submit',payload,self.student_token)
        self.assertEqual(status,200)
        self.assertEqual(data['result']['score'],5)
        self.assertTrue(data['result']['auto_submitted'])

    def test_unavailable_and_wrong_department_exams(self):
        for assignments in ("is_active=0", "start_time='2099-01-01'", "end_time='2000-01-01'", "departments='[\"ECE\"]'"):
            conn=db.get_connection()
            with conn:
                conn.execute('UPDATE tests SET '+assignments+' WHERE id=?',(self.test_id,))
            conn.close()
            self.assertIn(self.req(f'/api/tests/{self.test_id}/start',{},self.student_token)[0],(403,404))

    def test_monitoring_requires_owner_and_valid_type(self):
        session=self.start()
        payload={'session_id':session,'test_id':self.test_id,'type':'gaze_away','details':'Looking left'}
        self.assertEqual(self.req('/api/proctor/violation',payload,self.other_token)[0],404)
        self.assertEqual(self.req('/api/proctor/violation',payload,self.student_token)[0],200)
        payload['type']='invented'
        self.assertEqual(self.req('/api/proctor/violation',payload,self.student_token)[0],400)

    def test_third_violation_atomically_terminates_and_grades_saved_answers(self):
        session=self.start()
        db.save_answers(session,self.student['id'],self.test_id,{'0':1})
        for index,event_type in enumerate(('tab_switch','gaze_away','face_absent'),1):
            payload={'session_id':session,'test_id':self.test_id,'type':event_type,'event_id':'policy_event_'+str(index)}
            status,data,_=self.req('/api/proctor/violation',payload,self.student_token)
            self.assertEqual(status,200,data)
            self.assertEqual(data['violation_count'],index)
            self.assertEqual(data['terminated'],index==3)
            if index==2:
                resumed=self.req(f'/api/tests/{self.test_id}/start',{},self.student_token)[1]['session']
                self.assertEqual(resumed['violation_count'],2)
        results=db.get_student_results(self.student['id'])
        result=next(r for r in results if r['session_id']==session)
        self.assertEqual(result['score'],5)
        self.assertEqual(result['auto_submitted'],1)
        self.assertEqual(result['malpractice'],0)
        self.assertTrue(result['termination_reason'])
        self.assertEqual(result['id'],data['result_id'])
        for action in ('answers','submit'):
            self.assertEqual(self.req(f'/api/tests/{self.test_id}/{action}',{'session_id':session,'answers':{'0':0}},self.student_token)[0],409)
        self.assertEqual(self.req(f'/api/tests/{self.test_id}/start',{},self.student_token)[0],409)
        # A network retry of the terminating event returns the same final result.
        status,retried,_=self.req('/api/proctor/violation',payload,self.student_token)
        self.assertEqual(status,200)
        self.assertTrue(retried['duplicate'])
        self.assertEqual(retried['result_id'],result['id'])

    def test_monitoring_retries_and_nonviolations_do_not_add_strikes(self):
        session=self.start()
        payload={'session_id':session,'test_id':self.test_id,'type':'gaze_away','event_id':'repeat_event_1'}
        for _ in range(2):
            data=self.req('/api/proctor/violation',payload,self.student_token)[1]
            self.assertEqual(data['violation_count'],1)
            self.assertFalse(data['terminated'])
        for event_type in ('module_unavailable','eyes_closed'):
            data=self.req('/api/proctor/violation',{**payload,'type':event_type,'event_id':event_type+'_event'},self.student_token)[1]
            self.assertEqual(data['violation_count'],1)
            self.assertFalse(data['terminated'])

    def test_monitoring_type_source_and_measurements_survive_to_admin(self):
        session=self.start()
        observations=[('head_turn','mediapipe_face_mesh',{'yaw_deg':34.5,'observed_seconds':1.3}),
                      ('face_absent','mediapipe_face_mesh',{'face_count':0,'observed_seconds':2.1}),
                      ('tab_switch','browser_visibility',{})]
        for i,(event_type,source,metrics) in enumerate(observations):
            status,data,_=self.req('/api/proctor/violation',{'session_id':session,'test_id':self.test_id,
                'type':event_type,'source':source,'metrics':metrics,'event_id':f'mixed_event_{i}'},self.student_token)
            self.assertEqual(status,200,data)
        logs=self.req('/api/data/malpracticeLogs',token=self.admin_token)[1]['records']
        rows={r['type']:r for r in logs if r['session_id']==session}
        self.assertEqual(set(rows),{item[0] for item in observations})
        for event_type,source,metrics in observations:
            self.assertEqual(rows[event_type]['source'],source)
            self.assertEqual(rows[event_type]['metrics'],metrics)
            self.assertTrue(rows[event_type]['event_label'])
            self.assertTrue(rows[event_type]['source_label'])
            self.assertTrue(rows[event_type]['timestamp'].endswith('+00:00'))

    def test_wrong_detector_or_invalid_measurements_rejected(self):
        session=self.start()
        payload={'session_id':session,'test_id':self.test_id,'type':'face_absent','source':'browser_visibility'}
        self.assertEqual(self.req('/api/proctor/violation',payload,self.student_token)[0],400)
        payload.update(source='mediapipe_face_mesh',metrics={'face_descriptor':[.12]*128})
        self.assertEqual(self.req('/api/proctor/violation',payload,self.student_token)[0],400)
    def test_concurrent_threshold_events_create_one_result(self):
        session=self.start()
        db.log_malpractice(self.student['id'],self.test_id,'tab_switch',session_id=session,event_id='initial_event')
        def send(i):
            return self.req('/api/proctor/violation',{'session_id':session,'test_id':self.test_id,'type':'gaze_away','event_id':f'concurrent_{i}'},self.student_token)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(send,range(2)))
        self.assertEqual(sorted(r[1]['violation_count'] for r in responses),[2,3])
        self.assertEqual(sum(r[1]['terminated'] for r in responses),1)
        self.assertEqual(len([r for r in db.get_student_results(self.student['id']) if r['session_id']==session]),1)

    def test_result_privacy(self):
        session=self.start()
        db.grade_and_save_result(session,self.student['id'],self.test_id,{'0':1})
        own=self.req('/api/results',token=self.student_token)[1]['results']
        others=self.req('/api/results',token=self.other_token)[1]['results']
        self.assertTrue(any(r['test_id']==self.test_id for r in own))
        self.assertFalse(any(r['test_id']==self.test_id for r in others))

    def test_concurrent_submissions_only_one_result(self):
        session=self.start()
        payload={'session_id':session,'answers':{'0':1}}
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(lambda _:self.req(f'/api/tests/{self.test_id}/submit',payload,self.student_token)[0],range(2)))
        self.assertEqual(sorted(statuses),[200,409])

    def test_forensic_never_fabricates_match(self):
        self.assertEqual(self.req('/api/forensic/investigate',{},self.student_token)[0],403)
        status,data,_=self.req('/api/forensic/investigate',{'image_base64':'invalid'},self.admin_token)
        self.assertEqual(status,400)
        self.assertNotIn('attribution',data)

    def test_biometric_consent_and_validation(self):
        payload={'name':'Biometric User','email':'biometric@example.com','password':'secure-pass-123','face_descriptor':[0.12]*128}
        self.assertEqual(self.req('/api/auth/register',payload)[0],400)
        payload.update(biometric_consent=True,face_descriptor=[0.12]*127)
        self.assertEqual(self.req('/api/auth/register',payload)[0],400)

    def test_rate_limit(self):
        for _ in range(20):
            self.rate_probe()
        self.assertEqual(self.req('/api/auth/login',{'email':'bad','password':'bad'})[0],429)

    def rate_probe(self):
        # Invalid syntax avoids expensive KDF while still exercising the HTTP limiter.
        self.assertEqual(self.req('/api/auth/login',{'email':[],'password':'bad'})[0],400)

    def test_schema_migration_preserves_original_records(self):
        source=Path(self.original_db)
        if not source.exists():
            self.skipTest('No pre-existing database to migrate')
        fixture=Path(self.tmp.name)/'migration.db'
        with sqlite3.connect('file:'+str(source)+'?mode=ro',uri=True) as src,sqlite3.connect(fixture) as dst:
            src.backup(dst)
            before={table:src.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('students','tests','questions','results','malpractice_logs')}
        current=db.DB_FILE
        try:
            db.DB_FILE=str(fixture)
            db.init_db()
            db.init_db()
            conn=db.get_connection()
            after={table:conn.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in before}
            self.assertEqual(before,after)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(),[])
            conn.close()
        finally:
            db.DB_FILE=current


if __name__=='__main__':
    unittest.main(verbosity=2)
