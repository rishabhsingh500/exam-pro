#!/usr/bin/env python3
"""Exercise every supported API route using an isolated temporary database.

Also check the running project's public pages without authenticating or changing records.
Responses and authentication credentials are never written to the report.
"""
import argparse
import base64
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import tempfile
import threading
import urllib.parse
import uuid

import db
import server


class QuietHandler(server.ExamProHandler):
    def log_message(self, *args):
        pass


class Checker:
    def __init__(self, host, port, environment):
        self.host, self.port, self.environment = host, port, environment
        self.rows = []

    def check(self, name, method, path, expected=200, body=None, token=None, validate=None, headers=None):
        request_headers = dict(headers or {})
        if token:
            request_headers['Authorization'] = 'Bearer ' + token
        encoded = None
        if body is not None:
            encoded = json.dumps(body).encode()
            request_headers['Content-Type'] = 'application/json'
        value = None
        details = ''
        status = None
        response_headers = {}
        connection = http.client.HTTPConnection(self.host, self.port, timeout=20)
        try:
            connection.request(method, path, body=encoded, headers=request_headers)
            response = connection.getresponse()
            status = response.status
            response_headers = dict(response.getheaders())
            payload = response.read()
            try:
                value = json.loads(payload)
            except (ValueError, UnicodeError):
                value = payload
            statuses = expected if isinstance(expected, tuple) else (expected,)
            passed = status in statuses
            if passed and validate:
                passed = bool(validate(value))
                if not passed:
                    details = 'Response content did not satisfy the stated check'
            elif not passed:
                details = 'Unexpected HTTP status'
        except Exception as error:
            passed = False
            details = type(error).__name__
        finally:
            connection.close()
        self.rows.append({'environment': self.environment, 'check': name, 'method': method,
                          'route': path, 'expected_status': expected, 'actual_status': status,
                          'passed': passed, 'details': details})
        return value, response_headers


def exercise(check):
    c = check.check
    email = 'endpoint-' + uuid.uuid4().hex + '@example.com'
    password = 'endpoint-pass-123'
    student = db.get_student_by_email('rishabh@akg.edu')
    other = db.get_student_by_email('kartik@akg.edu')
    admin = db.get_student_by_email('admin@akg.edu')
    c('Health', 'GET', '/api/health', validate=lambda d: d['success'])
    for path in ('/api/auth/me', '/api/tests', '/api/tests/test_dsa_2026', '/api/results',
                 '/api/admin/stats', '/api/admin/malpractice', '/api/announcements', '/api/biometrics'):
        c('Unauthenticated access rejected', 'GET', path, 401)
    for path in ('/api/auth/logout', '/api/auth/password', '/api/tests/test_dsa_2026/start',
                 '/api/tests/test_dsa_2026/answers', '/api/tests/test_dsa_2026/submit',
                 '/api/proctor/violation', '/api/biometrics/enroll', '/api/biometrics/delete',
                 '/api/forensic/investigate'):
        c('Unauthenticated write rejected', 'POST', path, 401, {})
    c('Register', 'POST', '/api/auth/register', 201,
      {'name': 'Endpoint test account', 'email': email, 'password': password}, validate=lambda d: bool(d['student_id']))
    c('Duplicate registration', 'POST', '/api/auth/register', 409,
      {'name': 'Duplicate', 'email': email, 'password': password})
    c('Admin self-registration rejected', 'POST', '/api/auth/register', 403,
      {'name': 'Escalation', 'email': 'escalation@example.com', 'password': password, 'role': 'admin'})
    c('Bad login', 'POST', '/api/auth/login', 401, {'email': email, 'password': 'wrong-password'})
    c('Injection-shaped login cannot authenticate', 'POST', '/api/auth/login', 401,
      {'email': "' OR 1=1--@example.com", 'password': password})
    a, _ = c('Admin login', 'POST', '/api/auth/login', body={'email': admin['email'], 'password': 'admin123'})
    s, _ = c('Student login', 'POST', '/api/auth/login', body={'email': student['email'], 'password': 'student123'})
    o, _ = c('Second student login', 'POST', '/api/auth/login', body={'email': other['email'], 'password': 'student123'})
    n, cookie_headers = c('New account login', 'POST', '/api/auth/login', body={'email': email, 'password': password})
    at, st, ot, nt = a['token'], s['token'], o['token'], n['token']
    c('Current user', 'GET', '/api/auth/me', token=st,
      validate=lambda d: d['user']['id'] == student['id'] and 'password_hash' not in d['user'] and 'face_descriptor' not in d['user'])
    c('Cookie authentication', 'GET', '/api/auth/me', headers={'Cookie': cookie_headers['Set-Cookie'].split(';')[0]})
    c('Invalid token rejected', 'GET', '/api/auth/me', 401, token='invalid-token')
    for path in ('/api/tests', '/api/announcements', '/api/results'):
        c('Student read', 'GET', path, token=st)
    c('Student questions contain no answer key', 'GET', '/api/tests/test_dsa_2026', token=st,
      validate=lambda d: all('correctIndex' not in q and 'correct_index' not in q for q in d['test']['questions']))
    c('Missing exam', 'GET', '/api/tests/no-such-exam', 404, token=st)
    for path in ('/api/admin/stats', '/api/admin/malpractice'):
        c('Administrator read', 'GET', path, token=at)
        c('Student denied admin read', 'GET', path, 403, token=st)
    record_ids = {'students': student['id'], 'tests': 'test_dsa_2026', 'announcements': '1'}
    for kind in ('students', 'tests', 'results', 'malpracticeLogs', 'announcements', 'staff', 'courses', 'notifications'):
        c('Administrator resource list', 'GET', '/api/data/' + kind, token=at)
        c('Student resource list/permission', 'GET', '/api/data/' + kind,
          403 if kind in ('staff', 'malpracticeLogs') else 200, token=st)
    c('Only own student profile is visible', 'GET', '/api/data/students', token=st,
      validate=lambda d: [r['id'] for r in d['records']] == [student['id']])
    c('Other profile not exposed', 'GET', '/api/data/students/' + other['id'], token=st,
      validate=lambda d: d['records'] == [])
    c('Student profile update', 'POST', '/api/data/students/' + student['id'],
      body={'data': {'name': 'Endpoint Student'}, 'merge': True}, token=st)
    c('Academic identity update rejected', 'POST', '/api/data/students/' + student['id'], 403,
      body={'data': {'branch': 'UNASSIGNED'}}, token=st)
    c('Other student profile write rejected', 'POST', '/api/data/students/' + other['id'], 403,
      body={'data': {'name': 'Changed'}}, token=st)
    c('Admin academic profile update', 'POST', '/api/data/students/' + student['id'],
      body={'data': {'section': 'Audit'}}, token=at)
    c('Direct account creation rejected', 'POST', '/api/data/students', 400,
      body={'data': {'name': 'No account bypass'}}, token=at)
    for kind in ('staff', 'courses', 'notifications'):
        payload={'name':'Endpoint resource', 'email':'directory@example.com', 'title':'Endpoint title'}
        created, _ = c('Create resource', 'POST', '/api/data/'+kind, body={'data':payload}, token=at)
        rid = created['id']; record_ids[kind] = rid
        c('Update resource', 'POST', '/api/data/'+kind+'/'+rid,
          body={'data':{'name':'Updated resource'},'merge':True}, token=at)
        c('Read single resource and retain untouched fields', 'GET', '/api/data/'+kind+'/'+rid, token=at,
          validate=lambda d: d['records'][0].get('email')=='directory@example.com' and d['records'][0]['name']=='Updated resource')
        c('Student cannot write resource', 'POST', '/api/data/'+kind+'/'+rid, 403, body={'data':payload}, token=st)
    announcement, _ = c('Create announcement', 'POST', '/api/data/announcements',
      body={'data':{'title':'Audit broadcast','text':'Initial announcement'}}, token=at)
    record_ids['announcements']=announcement['id']
    c('Update announcement', 'POST', '/api/data/announcements/'+announcement['id'],
      body={'data':{'text':'Updated announcement'},'merge':True}, token=at)
    c('Announcement merge retains title', 'GET', '/api/data/announcements/'+announcement['id'], token=at,
      validate=lambda d: d['records'][0]['title']=='Audit broadcast' and d['records'][0]['text']=='Updated announcement')
    test_payload={'title':'Endpoint exam','subject':'Integration','duration':30,'marksPerQuestion':5,'isActive':True,
                  'questions':[{'question':'Choose B','options':['A','B'],'correctIndex':1}]}
    exam, _ = c('Create assessment', 'POST', '/api/data/tests', body={'data':test_payload}, token=at)
    tid = exam['id']; record_ids['tests']=tid
    c('Update assessment metadata', 'POST', '/api/data/tests/'+tid,
      body={'data':{'title':'Updated endpoint exam'},'merge':True}, token=at)
    c('Admin questions include answer keys', 'GET', '/api/data/tests/'+tid, token=at,
      validate=lambda d: d['records'][0]['questions'][0]['correctIndex']==1)
    c('Student cannot create assessment', 'POST', '/api/data/tests', 403, body={'data':test_payload}, token=st)
    c('Impersonation rejected', 'POST', '/api/tests/'+tid+'/start', 403, {'student_id':other['id']}, st)
    session, _ = c('Start examination', 'POST', '/api/tests/'+tid+'/start', body={}, token=st)
    sid = session['session']['session_id']
    c('Resume same attempt', 'POST', '/api/tests/'+tid+'/start', body={}, token=st,
      validate=lambda d: d['session']['session_id']==sid)
    c('Admin cannot take student exam', 'POST', '/api/tests/'+tid+'/start', 403, {}, at)
    c('Save answers', 'POST', '/api/tests/'+tid+'/answers', body={'session_id':sid,'answers':{'0':1}}, token=st)
    c('Saved answers restored', 'POST', '/api/tests/'+tid+'/start', body={}, token=st,
      validate=lambda d: d['session']['answers']=={'0':1})
    c('Other student cannot save answers', 'POST', '/api/tests/'+tid+'/answers', 404,
      {'session_id':sid,'answers':{'0':0}}, ot)
    c('Out-of-range answer rejected', 'POST', '/api/tests/'+tid+'/answers', 400,
      {'session_id':sid,'answers':{'0':99}}, st)
    c('Changing marks after attempt rejected', 'POST', '/api/data/tests/'+tid, 409,
      {'data':{'marksPerQuestion':50}}, at)
    event={'session_id':sid,'test_id':tid,'type':'gaze_away','details':'Synthetic endpoint event; not a participant observation'}
    c('Monitoring event', 'POST', '/api/proctor/violation', body=event, token=st)
    c('Other student monitoring write rejected', 'POST', '/api/proctor/violation', 404, event, ot)
    c('Unknown monitoring event rejected', 'POST', '/api/proctor/violation', 400, {**event,'type':'invented'}, st)
    logs, _=c('Retrieve recorded event', 'GET', '/api/data/malpracticeLogs', token=at,
      validate=lambda d: any(r.get('type')=='gaze_away' for r in d['records']))
    record_ids['malpracticeLogs']=str(logs['records'][0]['id'])
    # Exercise real image matching against this recorded session.
    import cv2
    import numpy as np
    from watermark_research import embed
    original=np.full((256,384,3),35,np.uint8)
    marked=embed(original,student['id'],tid,int(session['session']['watermark_hour']))
    def image_payload(image):
        ok,encoded=cv2.imencode('.png',image)
        if not ok:raise RuntimeError('Could not encode fixture image')
        return {'image_base64':base64.b64encode(encoded.tobytes()).decode()}
    c('Real forensic positive', 'POST', '/api/forensic/investigate', body=image_payload(marked), token=at,
      validate=lambda d: d['analysis']['matched'] and d['analysis']['candidate']['session_id']==sid)
    c('Forensic negative rejected', 'POST', '/api/forensic/investigate', body=image_payload(original), token=at,
      validate=lambda d: not d['analysis']['matched'])
    c('Student forensic access denied', 'POST', '/api/forensic/investigate', 403, image_payload(marked), st)
    c('Invalid forensic image', 'POST', '/api/forensic/investigate', 400, {'image_base64':'not-an-image'}, at)
    c('Biometric initial state', 'GET', '/api/biometrics', token=nt, validate=lambda d:d['descriptor'] is None)
    descriptor=[0.12]*128  # Synthetic transport fixture, not a human face template.
    c('Enrollment needs consent', 'POST', '/api/biometrics/enroll', 400, {'descriptor':descriptor}, nt)
    c('Enroll synthetic transport fixture', 'POST', '/api/biometrics/enroll', body={'descriptor':descriptor,'consent':True}, token=nt)
    c('Own biometric retrieval', 'GET', '/api/biometrics', token=nt, validate=lambda d:d['descriptor']==descriptor)
    c('Other user cannot see fixture', 'GET', '/api/biometrics', token=ot, validate=lambda d:d['descriptor'] is None)
    c('General profile excludes biometrics', 'GET', '/api/data/students/'+n['user']['id'], token=at,
      validate=lambda d:'face_descriptor' not in d['records'][0] and 'faceDescriptor' not in d['records'][0])
    c('Delete own biometric fixture', 'POST', '/api/biometrics/delete', body={}, token=nt)
    c('Confirm biometric deletion', 'GET', '/api/biometrics', token=nt, validate=lambda d:d['descriptor'] is None)
    result,_=c('Server grades submission', 'POST', '/api/tests/'+tid+'/submit',
      body={'session_id':sid,'answers':{'0':1}}, token=st,
      validate=lambda d:d['result']['score']==5 and d['result']['percentage']==100)
    record_ids['results']=result['result']['result_id']
    c('Duplicate submission rejected', 'POST', '/api/tests/'+tid+'/submit',409, {'session_id':sid,'answers':{'0':0}},st)
    c('No-session submission rejected', 'POST', '/api/tests/'+tid+'/submit',404, {'answers':{}},ot)
    c('Submitted event write rejected', 'POST', '/api/proctor/violation',409,event,st)
    c('Results contain submitted attempt', 'GET', '/api/results', token=st,
      validate=lambda d:any(r['id']==record_ids['results'] for r in d['results']))
    c('Other student cannot see result', 'GET', '/api/data/results/'+record_ids['results'],token=ot,
      validate=lambda d:d['records']==[])
    for kind,rid in record_ids.items():
        c('Admin single resource', 'GET', '/api/data/'+kind+'/'+rid, token=at,
          validate=lambda d:len(d['records'])==1)
    for kind in ('results','malpracticeLogs'):
        c('Direct derived-record write forbidden', 'POST', '/api/data/'+kind,403, {'data':{'score':999}},at)
        c('Derived-record deletion forbidden', 'POST', '/api/data/'+kind+'/'+record_ids[kind],403, {'operation':'delete'},at)
    for kind in ('staff','courses','notifications','announcements'):
        c('Delete resource', 'POST', '/api/data/'+kind+'/'+record_ids[kind],body={'operation':'delete'},token=at)
        c('Confirm resource deletion', 'GET', '/api/data/'+kind+'/'+record_ids[kind],token=at,
          validate=lambda d:d['records']==[])
    c('Archive assessment', 'POST', '/api/data/tests/'+tid,body={'operation':'delete'},token=at)
    c('Archived assessment unavailable to student', 'GET', '/api/tests/'+tid,404,token=st)
    c('Wrong current password', 'POST', '/api/auth/password',401,
      {'current_password':'wrong','new_password':'replacement-pass-123'},nt)
    c('Password change', 'POST', '/api/auth/password',body={'current_password':password,'new_password':'replacement-pass-123'},token=nt)
    c('Password change revokes old session', 'GET', '/api/auth/me',401,token=nt)
    changed,_=c('Login with changed password', 'POST', '/api/auth/login',body={'email':email,'password':'replacement-pass-123'})
    c('Logout', 'POST', '/api/auth/logout',body={},token=changed['token'])
    c('Logged-out token rejected', 'GET', '/api/auth/me',401,token=changed['token'])
    c('Archive student', 'POST', '/api/data/students/'+n['user']['id'],body={'operation':'delete'},token=at)
    c('Archived student cannot log in', 'POST', '/api/auth/login',401,{'email':email,'password':'replacement-pass-123'})
    c('Unknown route', 'GET', '/api/no-such-route',404,token=at)
    c('Unknown resource', 'GET', '/api/data/unknown',404,token=at)
    c('Cross-origin state change rejected', 'POST', '/api/auth/logout',403,{},at,headers={'Origin':'https://untrusted.example'})
    c('OPTIONS disabled intentionally', 'OPTIONS', '/api/tests',405)
    c('HEAD API response', 'HEAD', '/api/health',validate=lambda value:value==b'')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-url',default='http://127.0.0.1:8000')
    parser.add_argument('--output',type=Path,default=Path('test-artifacts/endpoint-check.json'))
    args=parser.parse_args()
    original_db=db.DB_FILE
    with tempfile.TemporaryDirectory(prefix='exampro-endpoints-') as temporary:
        db.DB_FILE=str(Path(temporary)/'test.db')
        try:
            db.init_db(seed_demo=True)
            httpd=server.ExamProHTTPServer(('127.0.0.1',0),QuietHandler)
            thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
            check=Checker(*httpd.server_address,'isolated database')
            try:
                exercise(check)
            finally:
                httpd.shutdown();httpd.server_close();thread.join()
        finally:
            db.DB_FILE=original_db
    live_url=urllib.parse.urlsplit(args.live_url)
    live=Checker(live_url.hostname,live_url.port or 8000,'running project; read only')
    live.check('Running backend health','GET','/api/health',validate=lambda d:d['success'])
    for filename in sorted(server.PUBLIC_ASSETS):
        live.check('Public asset','GET','/'+filename)
        live.check('Public asset HEAD','HEAD','/'+filename,validate=lambda value:value==b'')
    for path in ('/exampro.db','/server.py','/db.py','/.backups/','/requirements-lock.txt'):
        for method in ('GET','HEAD'):
            live.check('Private file blocked',method,path,404)
    for path in ('/api/auth/me','/api/tests','/api/results','/api/admin/stats','/api/admin/malpractice','/api/biometrics'):
        live.check('Live private route requires login','GET',path,401)
    rows=check.rows+live.rows
    result={'checked_at':datetime.now(timezone.utc).isoformat(),'live_url':args.live_url,
            'checks':len(rows),'passed':sum(r['passed'] for r in rows),'failed':sum(not r['passed'] for r in rows),
            'policy':'Mutation checks used temporary test data. No credentials or response bodies are saved.', 'results':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k!='results'},indent=2))
    for row in rows:
        if not row['passed']:print('FAIL:',row['check'],row['method'],row['route'],row['actual_status'],row['details'])
    raise SystemExit(1 if result['failed'] else 0)


if __name__=='__main__':main()
