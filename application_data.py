"""Validated resource operations used while migrating the existing page controllers."""
import json
import re
import uuid
import db

STUDENT_FIELDS = {'register_number':'registerNumber', 'biometric_consent_at':'biometricConsentAt',
                  'created_at':'createdAt', 'last_login':'lastLogin'}
RESULT_FIELDS = {'student_id':'studentId','test_id':'testId','test_title':'testTitle',
    'total_marks':'totalMarks','correct_count':'correct','wrong_count':'wrong',
    'unanswered_count':'unanswered','auto_submitted':'autoSubmit','submitted_at':'submittedAt'}
TEST_FIELDS = {'duration_mins':'duration','total_marks':'totalMarks','marks_per_question':'marksPerQuestion',
              'is_active':'isActive','start_time':'startTime','end_time':'endTime','created_at':'createdAt'}


def mapped(row, names):
    return {names.get(k,k):v for k,v in dict(row).items()}


def admin(user):
    if user['role'] != 'admin':
        raise db.AppError('Administrator permission required',403)


def init_schema(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS supplementary_records (id TEXT PRIMARY KEY,kind TEXT NOT NULL,data TEXT NOT NULL)')


def read(user, kind, record_id=None):
    conn=db.get_connection()
    try:
        if kind=='students':
            rows=conn.execute('SELECT * FROM students' + (" WHERE role='student' AND is_disabled=0" if user['role']=='admin' and record_id is None else ('' if user['role']=='admin' else ' WHERE id=?')),
                              () if user['role']=='admin' else (user['id'],)).fetchall()
            values=[mapped(db.public_user(dict(r)),STUDENT_FIELDS) for r in rows]
        elif kind=='tests':
            values=[]
            for row in conn.execute('SELECT id FROM tests ORDER BY created_at DESC'):
                test=db.get_test_details(row['id'], user['role']=='admin')
                if user['role']!='admin':
                    try:
                        db.check_exam_available(test,user)
                    except db.AppError:
                        continue
                values.append(mapped(test,TEST_FIELDS))
        elif kind=='results':
            if user['role']=='admin':
                rows=conn.execute('SELECT r.*,t.title AS test_title FROM results r JOIN tests t ON t.id=r.test_id ORDER BY submitted_at DESC').fetchall()
            else:
                rows=db.get_student_results(user['id'])
            values=[mapped(r,RESULT_FIELDS) for r in rows]
        elif kind=='malpracticeLogs':
            admin(user)
            values=[mapped(r,{'student_id':'studentId','test_id':'testId','violation_type':'type'}) for r in db.get_malpractice_logs()]
        elif kind=='announcements':
            values=[mapped(r,{'message':'text','created_at':'createdAt'}) for r in conn.execute('SELECT * FROM announcements ORDER BY created_at DESC')]
        elif kind in {'staff','courses','notifications'}:
            if kind=='staff':
                admin(user)
            values=[{'id':r['id'],**json.loads(r['data'])} for r in conn.execute('SELECT * FROM supplementary_records WHERE kind=?',(kind,))]
        else:
            raise db.AppError('Unknown resource',404)
        return [v for v in values if record_id is None or str(v['id'])==record_id]
    finally:
        conn.close()


def safe_text(value,name,maximum=1000,required=True):
    return db.text_field(value,name,maximum,required)


def write(user,kind,data,record_id=None,merge=False):
    if not isinstance(data,dict):
        raise db.AppError('Data must be an object')
    record_id=record_id or 'rec_'+uuid.uuid4().hex
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',record_id):
        raise db.AppError('Invalid record ID')
    if kind!='students':
        admin(user)
    conn=db.get_connection()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if kind=='students':
                if user['role']!='admin' and record_id!=user['id']:
                    raise db.AppError('Cannot edit another account',403)
                existing=conn.execute('SELECT * FROM students WHERE id=?',(record_id,)).fetchone()
                if not existing:
                    raise db.AppError('Create accounts through registration, not profile import',400)
                if data.get('role',existing['role'])!=existing['role'] or 'faceDescriptor' in data or 'password_hash' in data:
                    raise db.AppError('Use the dedicated account or biometric endpoint',403)
                names={'name':'name','college':'college','course':'course','branch':'branch','department':'department',
                       'section':'section','year':'year','registerNumber':'register_number'}
                for field,column in names.items():
                    if field in data:
                        value=safe_text(data[field],field,200)
                        if user['role']!='admin' and column not in {'name','college'} and value!=existing[column]:
                            raise db.AppError('Academic identity details must be changed by an administrator',403)
                        conn.execute(f'UPDATE students SET {column}=? WHERE id=?',(value,record_id))
            elif kind=='tests':
                old=conn.execute('SELECT * FROM tests WHERE id=?',(record_id,)).fetchone()
                fields={'title':'title','subject':'subject','description':'description','duration':'duration_mins',
                        'marksPerQuestion':'marks_per_question','isActive':'is_active','startTime':'start_time','endTime':'end_time','departments':'departments'}
                if old:
                    current=mapped(dict(old),TEST_FIELDS)
                    current['departments']=json.loads(old['departments'])
                    current['courses']=json.loads(old['courses'])
                    current['branches']=json.loads(old['branches'])
                    current.update(data)
                    data=current
                title=safe_text(data.get('title'),'title',200)
                subject=safe_text(data.get('subject','General'),'subject',200)
                description=safe_text(data.get('description',''),'description',5000,False)
                duration,mpq=data.get('duration',30),data.get('marksPerQuestion',5)
                if type(duration) is not int or not 1<=duration<=360 or type(mpq) is not int or not 1<=mpq<=100:
                    raise db.AppError('Invalid duration or marks per question')
                if type(data.get('isActive',False)) is not bool and data.get('isActive') not in (0,1):
                    raise db.AppError('isActive must be a boolean')
                departments=data.get('departments',['ALL'])
                if not isinstance(departments,list) or not departments or len(departments)>50:
                    raise db.AppError('Select exam departments')
                departments=[safe_text(d,'department',100) for d in departments]
                audiences = {}
                for field in ('courses','branches'):
                    values = data.get(field,['ALL'])
                    if not isinstance(values,list) or not values or len(values)>50:
                        raise db.AppError('Select exam ' + field)
                    audiences[field] = [safe_text(v,field,100) for v in values]
                start,end=db.parse_time(data.get('startTime')),db.parse_time(data.get('endTime'))
                if start and end and start>=end:
                    raise db.AppError('Exam end must follow its start')
                questions=data.get('questions')
                attempted=old and (conn.execute('SELECT 1 FROM exam_sessions WHERE test_id=?',(record_id,)).fetchone() or
                                   conn.execute('SELECT 1 FROM results WHERE test_id=?',(record_id,)).fetchone())
                if attempted and mpq!=old['marks_per_question']:
                    raise db.AppError('Marking is locked after the first attempt',409)
                if questions is not None:
                    if not isinstance(questions,list) or not questions or any(not isinstance(q,dict) for q in questions):
                        raise db.AppError('Questions must be a nonempty list of objects')
                    if conn.execute('SELECT 1 FROM exam_sessions WHERE test_id=?',(record_id,)).fetchone() or conn.execute('SELECT 1 FROM results WHERE test_id=?',(record_id,)).fetchone():
                        # Allow metadata edits only if the supplied questions are identical.
                        previous=db.get_test_details(record_id,True)['questions']
                        trim=lambda qs:[(q.get('question'),q.get('options'),q.get('correctIndex')) for q in qs]
                        if trim(previous)!=trim(questions) or mpq!=old['marks_per_question']:
                            raise db.AppError('Questions and marking are locked after the first attempt; create a new exam',409)
                        questions=None
                    else:
                        if not isinstance(questions,list) or not 1<=len(questions)<=200:
                            raise db.AppError('An exam requires 1–200 questions')
                        for q in questions:
                            if not isinstance(q,dict):
                                raise db.AppError('Invalid question')
                            safe_text(q.get('question'),'question',5000)
                            opts=q.get('options')
                            if not isinstance(opts,list) or not 2<=len(opts)<=8:
                                raise db.AppError('Each question needs 2–8 options')
                            for option in opts:
                                safe_text(option,'option',2000)
                            if type(q.get('correctIndex')) is not int or not 0<=q['correctIndex']<len(opts):
                                raise db.AppError('Select a valid correct answer')
                if not old and questions is None:
                    raise db.AppError('Questions are required')
                count=len(questions) if questions else conn.execute('SELECT COUNT(*) FROM questions WHERE test_id=?',(record_id,)).fetchone()[0]
                values=(title,subject,description,duration,count*mpq,mpq,json.dumps(departments),int(bool(data.get('isActive',False))),
                        start.isoformat() if start else None,end.isoformat() if end else None)
                if old:
                    conn.execute('UPDATE tests SET title=?,subject=?,description=?,duration_mins=?,total_marks=?,marks_per_question=?,departments=?,is_active=?,start_time=?,end_time=? WHERE id=?',(*values,record_id))
                else:
                    conn.execute('INSERT INTO tests (id,title,subject,description,duration_mins,total_marks,marks_per_question,departments,is_active,start_time,end_time) VALUES (?,?,?,?,?,?,?,?,?,?,?)',(record_id,*values))
                conn.execute('UPDATE tests SET courses=?,branches=? WHERE id=?', (json.dumps(audiences['courses']),json.dumps(audiences['branches']),record_id))
                if questions is not None:
                    conn.execute('DELETE FROM questions WHERE test_id=?',(record_id,))
                    for q in questions:
                        conn.execute('INSERT INTO questions (test_id,question_text,options,correct_index) VALUES (?,?,?,?)',
                                     (record_id,q['question'],json.dumps(q['options']),q['correctIndex']))
            elif kind=='announcements':
                if record_id.isdigit() and merge:
                    existing=conn.execute('SELECT * FROM announcements WHERE id=?',(record_id,)).fetchone()
                    if not existing:
                        raise db.AppError('Announcement not found',404)
                    data={**mapped(existing,{'message':'text'}),**data}
                title=safe_text(data.get('title','Announcement'),'title',200)
                message=safe_text(data.get('text',data.get('message')),'announcement',5000)
                if record_id.isdigit():
                    conn.execute('UPDATE announcements SET title=?,message=? WHERE id=?',(title,message,record_id))
                else:
                    record_id=str(conn.execute('INSERT INTO announcements (title,message,author) VALUES (?,?,?)',(title,message,user['name'])).lastrowid)
            elif kind in {'staff','courses','notifications'}:
                # Staff records are directory entries, not administrator login accounts.
                clean={k:safe_text(v,k,1000,False) for k,v in data.items() if k in {'name','email','department','designation','title','description','message','text','subject','branch'}}
                if not clean:
                    raise db.AppError('No supported fields supplied')
                existing=conn.execute('SELECT kind,data FROM supplementary_records WHERE id=?',(record_id,)).fetchone()
                if existing and existing['kind']!=kind:
                    raise db.AppError('Record ID is already used by another resource',409)
                if merge and existing:
                    clean={**json.loads(existing['data']),**clean}
                conn.execute('INSERT INTO supplementary_records VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data WHERE kind=excluded.kind',
                             (record_id,kind,json.dumps(clean)))
            else:
                raise db.AppError('Resource cannot be edited',403)
        return record_id
    finally:
        conn.close()


def delete(user,kind,record_id):
    admin(user)
    conn=db.get_connection()
    try:
        with conn:
            if kind=='tests':
                # Archive assessments to preserve their evidence and results.
                conn.execute('UPDATE tests SET is_active=0 WHERE id=?',(record_id,))
            elif kind=='students':
                if record_id==user['id']:
                    raise db.AppError('Cannot archive your own administrator account',403)
                row=conn.execute('SELECT role FROM students WHERE id=?',(record_id,)).fetchone()
                if not row or row['role']!='student':
                    raise db.AppError('Student not found',404)
                conn.execute('UPDATE students SET is_disabled=1 WHERE id=?',(record_id,))
                conn.execute('DELETE FROM auth_sessions WHERE student_id=?',(record_id,))
            elif kind=='announcements':
                conn.execute('DELETE FROM announcements WHERE id=?',(record_id,))
            elif kind in {'staff','courses','notifications'}:
                conn.execute('DELETE FROM supplementary_records WHERE id=? AND kind=?',(record_id,kind))
            else:
                raise db.AppError('Resource cannot be deleted',403)
    finally:
        conn.close()
