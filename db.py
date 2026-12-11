#!/usr/bin/env python3
"""
db.py — SQLite Database Layer & Repository
ExamPro AKG — AI-Driven Online Exam Integrity & Malpractice Prevention
================================================================================
Manages persistent storage using SQLite. Completely zero-dependency (built-in sqlite3).
Enforces security: Correct question answers are NEVER sent to candidate browsers
and are evaluated exclusively on the server.
"""

import sqlite3
import json
import hashlib
import uuid
import os
import secrets
import hmac
import re
import math
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple, Any
import exam_policy

DB_FILE = str(Path(os.environ.get('EXAMPRO_DB', Path(__file__).with_name('exampro.db'))).resolve())
PASSWORD_ITERATIONS = 600_000


class AppError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def utcnow():
    return datetime.now(timezone.utc)


def parse_time(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        raise AppError('Invalid date/time')


def text_field(value, name, maximum=200, required=True):
    if not isinstance(value, str) or len(value.strip()) > maximum or '\x00' in value:
        raise AppError(f'Invalid {name}')
    value = value.strip()
    if required and not value:
        raise AppError(f'{name} is required')
    return value

def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def hash_password(password: str) -> str:
    """Random per-password salt and a deliberately expensive standard-library KDF."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), PASSWORD_ITERATIONS)
    return f'pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest.hex()}'


def verify_password(password, encoded):
    if not isinstance(password, str) or len(password) > 128:
        return False
    try:
        if encoded.startswith('pbkdf2_sha256$'):
            _, iterations, salt, expected = encoded.split('$')
            digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations)).hex()
        else:
            # Compatibility only: successful legacy login upgrades this record.
            digest = hashlib.sha256((password + 'exampro_akg_secure_salt_2026').encode()).hexdigest()
            expected = encoded
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError):
        return False


def validate_password(password):
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise AppError('Password must contain 8 to 128 characters')


def public_user(user):
    return {**{k: v for k, v in dict(user).items() if k not in ('password_hash', 'face_descriptor')},
            'has_face_enrolled': bool(user.get('biometric_consent_at') and user['face_descriptor'] and user['face_descriptor'] != '[]')}

def init_db(seed_demo=False):
    """Initializes schema and tables if they do not exist."""
    conn = get_connection()
    cur = conn.cursor()

    # 1. Students & Users
    cur.execute("""
    CREATE TABLE IF NOT EXISTS students (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        register_number TEXT UNIQUE NOT NULL,
        college TEXT NOT NULL,
        branch TEXT NOT NULL,
        department TEXT NOT NULL,
        year TEXT NOT NULL,
        section TEXT NOT NULL,
        face_descriptor TEXT,  -- JSON string of 128 float values
        role TEXT NOT NULL DEFAULT 'student',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_login TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 2. Tests / Assessments
    cur.execute("""
    CREATE TABLE IF NOT EXISTS tests (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        subject TEXT NOT NULL,
        description TEXT,
        duration_mins INTEGER NOT NULL DEFAULT 30,
        total_marks INTEGER NOT NULL DEFAULT 100,
        marks_per_question INTEGER NOT NULL DEFAULT 5,
        departments TEXT NOT NULL DEFAULT '["ALL"]',
        is_active INTEGER NOT NULL DEFAULT 1,
        start_time TIMESTAMP,
        end_time TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 3. Questions (Server-side answer repository)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        test_id TEXT NOT NULL,
        question_text TEXT NOT NULL,
        image_url TEXT,
        options TEXT NOT NULL, -- JSON array of strings
        correct_index INTEGER NOT NULL, -- NEVER leaked to student browser
        FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE
    )
    """)

    # 4. Exam Sessions (Tracks live candidate attempts & watermark seeds)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS exam_sessions (
        id TEXT PRIMARY KEY,
        test_id TEXT NOT NULL,
        student_id TEXT NOT NULL,
        watermark_token TEXT NOT NULL,
        start_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        end_time TIMESTAMP,
        status TEXT NOT NULL DEFAULT 'in_progress', -- 'in_progress', 'submitted', 'terminated_malpractice'
        FOREIGN KEY (test_id) REFERENCES tests(id),
        FOREIGN KEY (student_id) REFERENCES students(id)
    )
    """)

    # 5. Exam Results & Scorecards
    cur.execute("""
    CREATE TABLE IF NOT EXISTS results (
        id TEXT PRIMARY KEY,
        session_id TEXT,
        student_id TEXT NOT NULL,
        test_id TEXT NOT NULL,
        score INTEGER NOT NULL,
        total_marks INTEGER NOT NULL,
        correct_count INTEGER NOT NULL,
        wrong_count INTEGER NOT NULL,
        unanswered_count INTEGER NOT NULL,
        percentage REAL NOT NULL,
        answers TEXT NOT NULL, -- JSON map: {"0": 1, "1": 3, ...}
        auto_submitted INTEGER NOT NULL DEFAULT 0,
        malpractice INTEGER NOT NULL DEFAULT 0,
        submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (student_id) REFERENCES students(id),
        FOREIGN KEY (test_id) REFERENCES tests(id)
    )
    """)

    # 6. Malpractice Incident Logs
    cur.execute("""
    CREATE TABLE IF NOT EXISTS malpractice_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT,
        student_id TEXT NOT NULL,
        test_id TEXT NOT NULL,
        violation_type TEXT NOT NULL, -- 'gaze_away', 'tab_switch', 'face_absent', 'multiple_persons', 'identity_mismatch', 'spoof_attempt', 'watermark_leak'
        severity TEXT NOT NULL DEFAULT 'warning', -- 'warning', 'violation', 'critical'
        details TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (student_id) REFERENCES students(id),
        FOREIGN KEY (test_id) REFERENCES tests(id)
    )
    """)

    # 7. Broadcast Announcements
    cur.execute("""
    CREATE TABLE IF NOT EXISTS announcements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        author TEXT NOT NULL DEFAULT 'Dean Academics',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS auth_sessions (
        token_hash TEXT PRIMARY KEY,
        student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS saved_answers (
        session_id TEXT PRIMARY KEY REFERENCES exam_sessions(id),
        answers TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS schema_versions (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
    """)
    columns = {row[1] for row in cur.execute('PRAGMA table_info(exam_sessions)')}
    for name in ('deadline', 'watermark_hour'):
        if name not in columns:
            cur.execute(f'ALTER TABLE exam_sessions ADD COLUMN {name} TEXT')
    columns = {row[1] for row in cur.execute('PRAGMA table_info(students)')}
    if 'biometric_consent_at' not in columns:
        cur.execute('ALTER TABLE students ADD COLUMN biometric_consent_at TEXT')
    if 'is_disabled' not in columns:
        cur.execute('ALTER TABLE students ADD COLUMN is_disabled INTEGER NOT NULL DEFAULT 0')
    if 'course' not in columns:
        cur.execute("ALTER TABLE students ADD COLUMN course TEXT NOT NULL DEFAULT ''")
    test_columns = {row[1] for row in cur.execute('PRAGMA table_info(tests)')}
    for field in ('courses', 'branches'):
        if field not in test_columns:
            cur.execute(f"ALTER TABLE tests ADD COLUMN {field} TEXT NOT NULL DEFAULT '[\"ALL\"]'")
    # Split legacy course labels from the old mixed audience without broadening access.
    if not cur.execute('SELECT 1 FROM schema_versions WHERE version=2').fetchone():
        course_names = {'BTech','MTech','BCA','MCA','BSc CS','BSc IT','BBA','BCom','MBA'}
        for test in cur.execute('SELECT id,departments FROM tests').fetchall():
            audience = json.loads(test['departments'])
            if 'ALL' in audience:
                continue
            courses = [v for v in audience if v in course_names]
            remaining = [v for v in audience if v not in course_names]
            if courses:
                cur.execute('UPDATE tests SET courses=?,departments=? WHERE id=?',
                            (json.dumps(courses),json.dumps(remaining or ['ALL']),test['id']))
        cur.execute('INSERT INTO schema_versions VALUES (2,?)',(utcnow().isoformat(),))
    columns = {row[1] for row in cur.execute('PRAGMA table_info(malpractice_logs)')}
    if 'event_id' not in columns:
        cur.execute('ALTER TABLE malpractice_logs ADD COLUMN event_id TEXT')
    if 'counted_violation' not in columns:
        cur.execute('ALTER TABLE malpractice_logs ADD COLUMN counted_violation INTEGER NOT NULL DEFAULT 0')
    if 'source' not in columns:
        cur.execute("ALTER TABLE malpractice_logs ADD COLUMN source TEXT NOT NULL DEFAULT 'legacy_unspecified'")
    if 'metrics' not in columns:
        cur.execute('ALTER TABLE malpractice_logs ADD COLUMN metrics TEXT')
    cur.execute('CREATE UNIQUE INDEX IF NOT EXISTS monitoring_event_id ON malpractice_logs(session_id,event_id) WHERE event_id IS NOT NULL')
    columns = {row[1] for row in cur.execute('PRAGMA table_info(results)')}
    if 'termination_reason' not in columns:
        cur.execute('ALTER TABLE results ADD COLUMN termination_reason TEXT')
    cur.execute('INSERT OR IGNORE INTO schema_versions VALUES (1, ?)', (utcnow().isoformat(),))
    import application_data
    application_data.init_schema(conn)
    conn.commit()
    if seed_demo:
        seed_initial_data(conn)
    conn.close()

def seed_initial_data(conn: sqlite3.Connection):
    """Populates realistic initial mock data if the database is newly initialized."""
    cur = conn.cursor()

    # Check if admin already exists
    cur.execute("SELECT id FROM students WHERE email = 'admin@akg.edu'")
    if cur.fetchone():
        return

    print("[DB] Seeding initial database records...")

    # 1. Admin Account
    admin_id = "admin_" + uuid.uuid4().hex[:8]
    cur.execute("""
    INSERT INTO students (id, name, email, password_hash, register_number, college, branch, department, year, section, role)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        admin_id, "System Administrator", "admin@akg.edu", hash_password("admin123"),
        "AKG_ADMIN_001", "AKGEC", "Admin", "Examination Controller", "Faculty", "Staff", "admin"
    ))

    # 2. Sample Students
    students_data = [
        ("Rishabh Singh", "rishabh@akg.edu", "210027010001", "CSE", "Computer Science", "4th", "A"),
        ("Kartik Agrahari", "kartik@akg.edu", "210027010002", "CSE", "Computer Science", "4th", "A"),
        ("Vansh Kumar", "vansh@akg.edu", "210027010003", "IT", "Information Technology", "4th", "B"),
        ("Vineet Raj", "vineet@akg.edu", "210027010004", "CSE", "Computer Science", "4th", "C")
    ]
    for name, email, roll, branch, dept, yr, sec in students_data:
        stu_id = "stu_" + uuid.uuid4().hex[:8]
        cur.execute("""
        INSERT INTO students (id, name, email, password_hash, register_number, college, branch, department, year, section, face_descriptor, role)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            stu_id, name, email, hash_password("student123"), roll, "AKGEC", branch, dept, yr, sec, None, "student"
        ))

    # 3. Sample Midterm Test
    test_id_1 = "test_dsa_2026"
    cur.execute("""
    INSERT INTO tests (id, title, subject, description, duration_mins, total_marks, marks_per_question, departments, is_active)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        test_id_1,
        "Data Structures & Algorithms Midterm",
        "Computer Science & Engineering",
        "Proctored assessment covering balanced trees, dynamic programming, and graph algorithms. Monitored by ExamPro Active AI.",
        30, 25, 5, '["ALL", "CSE", "IT"]', 1
    ))

    # DSA Questions
    dsa_questions = [
        (
            "What is the worst-case time complexity of searching in a Red-Black Tree with N nodes?",
            None,
            ["O(1)", "O(log N)", "O(N)", "O(N log N)"],
            1 # B
        ),
        (
            "Which algorithm uses a greedy approach to find the Minimum Spanning Tree of a connected graph?",
            None,
            ["Dijkstra's Algorithm", "Kruskal's Algorithm", "Bellman-Ford Algorithm", "Floyd-Warshall Algorithm"],
            1 # B
        ),
        (
            "In dynamic programming, which property ensures that the optimal solution to a problem can be constructed from optimal solutions to its subproblems?",
            None,
            ["Overlapping Subproblems", "Optimal Substructure", "Memoization", "Greedy Choice"],
            1 # B
        ),
        (
            "What is the maximum number of edges in a simple undirected graph with N vertices?",
            None,
            ["N * (N - 1) / 2", "N * (N + 1) / 2", "2^N", "N^2"],
            0 # A
        ),
        (
            "Which data structure is fundamentally utilized in Depth-First Search (DFS) graph traversal?",
            None,
            ["Queue", "Stack", "Min-Heap", "Circular Buffer"],
            1 # B
        )
    ]
    for q_text, img, opts, correct_idx in dsa_questions:
        cur.execute("""
        INSERT INTO questions (test_id, question_text, image_url, options, correct_index)
        VALUES (?, ?, ?, ?, ?)
        """, (test_id_1, q_text, img, json.dumps(opts), correct_idx))

    # 4. Sample AI & Vision Test
    test_id_2 = "test_ai_vision_2026"
    cur.execute("""
    INSERT INTO tests (id, title, subject, description, duration_mins, total_marks, marks_per_question, departments, is_active)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        test_id_2,
        "AI, Computer Vision & Security Assessment",
        "Artificial Intelligence",
        "Covers facial landmark tracking, digital watermarking, and adversarial attacks on machine learning systems.",
        25, 20, 5, '["ALL", "CSE", "ECE"]', 1
    ))

    cv_questions = [
        (
            "In head-pose estimation, solving the Perspective-n-Point (PnP) problem establishes correspondences between 3D points and what?",
            None,
            ["4D Hyperplanes", "2D Image Projections", "Audio Spectrograms", "RGB Color Histograms"],
            1 # B
        ),
        (
            "Why does ExamPro's invisible watermark modulate specifically the green color channel of the screen?",
            None,
            ["Green pixels consume less power", "Human visual system exhibits lower contrast sensitivity to high-frequency green variations", "Camera sensors have only red and blue pixels", "Green channel has the highest bandwidth in HDMI"],
            1 # B
        ),
        (
            "What does an Eye Aspect Ratio (EAR) consistently below 0.18 indicate in proctoring telemetry?",
            None,
            ["Multiple faces detected", "Eyes closed, averted glance, or downcast view", "Audio conversation detected", "Screen brightness is too high"],
            1 # B
        ),
        (
            "What is the primary degradation artifact caused by grid misalignment when a smartphone photographs a digital monitor?",
            None,
            ["Vignetting", "Moiré Patterns", "Barrel Distortion", "Motion Blur"],
            1 # B
        )
    ]
    for q_text, img, opts, correct_idx in cv_questions:
        cur.execute("""
        INSERT INTO questions (test_id, question_text, image_url, options, correct_index)
        VALUES (?, ?, ?, ?, ?)
        """, (test_id_2, q_text, img, json.dumps(opts), correct_idx))

    # 5. Announcements
    cur.execute("""
    INSERT INTO announcements (title, message, author)
    VALUES (?, ?, ?)
    """, (
        "Midterm Examination Protocol 2026",
        "All candidates must ensure active webcam permissions and room lighting before launching assessments. Session watermarks are dynamically enforced.",
        "Examination Controller AKGEC"
    ))

    conn.commit()
    print("[DB] Initial mock database successfully initialized!")

# ─────────────────────────────────────────────────────────────────────────────
# REPOSITORY / API HELPER FUNCTIONS
# ─────────────────────────────────────────────────────────────────────────────

def get_student_by_email(email: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    row = conn.execute("SELECT * FROM students WHERE email = ?", (email,)).fetchone()
    conn.close()
    return dict(row) if row else None

def get_student_by_id(student_id: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    row = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

def create_student(data: Dict[str, Any]) -> str:
    if data.get('role', 'student') != 'student':
        raise AppError('Public registration only creates student accounts', 403)
    name = text_field(data.get('name'), 'name')
    email = text_field(data.get('email'), 'email', 254).lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise AppError('Enter a valid email address')
    validate_password(data.get('password'))
    descriptor = validate_descriptor(data.get('face_descriptor'), data.get('biometric_consent'))
    fields = {k: text_field(data.get(k, default), k, 200) for k, default in {
        'register_number': 'REG_' + uuid.uuid4().hex[:10].upper(), 'college': 'AKGEC',
        'branch': 'CSE', 'department': 'Computer Science', 'year': '4th', 'section': 'A'
    }.items()}
    conn = get_connection()
    student_id = "stu_" + uuid.uuid4().hex[:10]
    try:
        conn.execute("""INSERT INTO students
            (id,name,email,password_hash,register_number,college,branch,department,year,section,
             face_descriptor,role,biometric_consent_at,course) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (student_id, name, email, hash_password(data['password']), *fields.values(),
             json.dumps(descriptor) if descriptor else None, 'student',
             utcnow().isoformat() if descriptor else None, text_field(data.get('course',''),'course',100,False)))
        conn.commit()
    except sqlite3.IntegrityError:
        raise AppError('Email or register number is already registered', 409)
    finally:
        conn.close()
    return student_id


def validate_descriptor(descriptor, consent):
    if descriptor is None or descriptor == []:
        return None
    if consent is not True:
        raise AppError('Explicit biometric consent is required')
    if (not isinstance(descriptor, list) or len(descriptor) != 128 or
            any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 2 for v in descriptor)):
        raise AppError('Face descriptor must contain 128 finite numeric values')
    if sum(v * v for v in descriptor) < 0.01:
        raise AppError('Invalid empty face descriptor')
    return descriptor


def authenticate(email, password):
    email = text_field(email, 'email', 254).lower()
    user = get_student_by_email(email)
    if not user or not verify_password(password, user['password_hash']) or user.get('is_disabled'):
        # Spend the same KDF effort for nonexistent and legacy accounts.
        if not user or not user['password_hash'].startswith('pbkdf2_sha256$'):
            hashlib.pbkdf2_hmac('sha256', b'invalid', b'authentication-timing', PASSWORD_ITERATIONS)
        raise AppError('Invalid email or password', 401)
    token = secrets.token_urlsafe(32)
    expires = utcnow() + timedelta(hours=8)
    conn = get_connection()
    try:
        with conn:
            if not user['password_hash'].startswith('pbkdf2_sha256$'):
                conn.execute('UPDATE students SET password_hash=? WHERE id=?', (hash_password(password), user['id']))
            conn.execute('UPDATE students SET last_login=? WHERE id=?', (utcnow().isoformat(), user['id']))
            conn.execute('DELETE FROM auth_sessions WHERE expires_at <= ?', (utcnow().isoformat(),))
            conn.execute('INSERT INTO auth_sessions VALUES (?,?,?,?)',
                         (hashlib.sha256(token.encode()).hexdigest(), user['id'], expires.isoformat(), utcnow().isoformat()))
    finally:
        conn.close()
    return token, expires.isoformat(), public_user(get_student_by_id(user['id']))


def session_user(token):
    if not token or not isinstance(token, str) or len(token) > 200:
        raise AppError('Login required', 401)
    conn = get_connection()
    try:
        row = conn.execute('''SELECT s.* FROM auth_sessions a JOIN students s ON a.student_id=s.id
            WHERE a.token_hash=? AND a.expires_at>? AND s.is_disabled=0''',
            (hashlib.sha256(token.encode()).hexdigest(), utcnow().isoformat())).fetchone()
    finally:
        conn.close()
    if not row:
        raise AppError('Session expired or invalid; please sign in', 401)
    return public_user(dict(row))


def logout(token):
    conn = get_connection()
    try:
        with conn:
            conn.execute('DELETE FROM auth_sessions WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),))
    finally:
        conn.close()


def change_password(student_id, current, replacement):
    validate_password(replacement)
    user = get_student_by_id(student_id)
    if not verify_password(current, user['password_hash']):
        raise AppError('Current password is incorrect', 401)
    conn = get_connection()
    try:
        with conn:
            conn.execute('UPDATE students SET password_hash=? WHERE id=?', (hash_password(replacement), student_id))
            conn.execute('DELETE FROM auth_sessions WHERE student_id=?', (student_id,))
    finally:
        conn.close()

def get_active_tests() -> List[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    tests = []
    rows = cur.execute("SELECT * FROM tests WHERE is_active = 1 ORDER BY created_at DESC").fetchall()
    for r in rows:
        t = dict(r)
        # Count questions
        q_count = cur.execute("SELECT COUNT(*) as count FROM questions WHERE test_id = ?", (t['id'],)).fetchone()['count']
        t['question_count'] = q_count
        t['departments'] = json.loads(t['departments'])
        t['courses'] = json.loads(t['courses'])
        t['branches'] = json.loads(t['branches'])
        tests.append(t)
    conn.close()
    return tests

def get_test_details(test_id: str, include_correct_answers: bool = False) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    test_row = cur.execute("SELECT * FROM tests WHERE id = ?", (test_id,)).fetchone()
    if not test_row:
        conn.close()
        return None

    test_data = dict(test_row)
    test_data['departments'] = json.loads(test_data['departments'])
    test_data['courses'] = json.loads(test_data['courses'])
    test_data['branches'] = json.loads(test_data['branches'])

    # Fetch questions
    q_rows = cur.execute("SELECT id, question_text, image_url, options, correct_index FROM questions WHERE test_id = ? ORDER BY id", (test_id,)).fetchall()
    questions = []
    for q in q_rows:
        item = {
            "id": q['id'],
            "question": q['question_text'],
            "image": q['image_url'],
            "options": json.loads(q['options'])
        }
        if include_correct_answers:
            item["correctIndex"] = q['correct_index']
        questions.append(item)

    test_data['questions'] = questions
    conn.close()
    return test_data

def check_exam_available(test, student):
    test = dict(test) if test else None
    student = dict(student)
    now = utcnow()
    if not test or not test['is_active']:
        raise AppError('Exam is not available', 404)
    if parse_time(test['start_time']) and now < parse_time(test['start_time']):
        raise AppError('Exam has not opened', 403)
    if parse_time(test['end_time']) and now >= parse_time(test['end_time']):
        raise AppError('Exam has closed', 403)
    departments = json.loads(test['departments']) if isinstance(test['departments'], str) else test['departments']
    if 'ALL' not in departments and student['branch'] not in departments and student['department'] not in departments:
        raise AppError('This exam is not assigned to your department', 403)
    normalize = lambda v: re.sub(r'[^a-z0-9]', '', str(v).lower())
    for field, identity in (('courses','course'), ('branches','branch')):
        audience = test.get(field, ['ALL'])
        audience = json.loads(audience) if isinstance(audience,str) else audience
        if 'ALL' not in audience and normalize(student.get(identity,'')) not in {normalize(v) for v in audience}:
            raise AppError('This exam is not assigned to your ' + identity, 403)



def owned_exam_session(conn, session_id, student_id, test_id, active=True):
    row = conn.execute('SELECT * FROM exam_sessions WHERE id=? AND student_id=? AND test_id=?',
                       (session_id, student_id, test_id)).fetchone()
    if not row:
        raise AppError('Exam session not found', 404)
    if active and row['status'] != 'in_progress':
        raise AppError('Exam session is already submitted', 409)
    if not row['deadline']:
        raise AppError('Legacy session has no deadline; contact the administrator', 409)
    return dict(row)


def start_exam_session(student_id, test_id):
    conn = get_connection()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            test = conn.execute('SELECT * FROM tests WHERE id=?', (test_id,)).fetchone()
            student = conn.execute('SELECT * FROM students WHERE id=?', (student_id,)).fetchone()
            if not student or student['role'] != 'student':
                raise AppError('A student account is required', 403)
            check_exam_available(test, student)
            if conn.execute('SELECT 1 FROM results WHERE student_id=? AND test_id=?', (student_id, test_id)).fetchone():
                raise AppError('You have already submitted this exam', 409)
            existing = conn.execute("SELECT * FROM exam_sessions WHERE student_id=? AND test_id=? AND status='in_progress' ORDER BY start_time DESC LIMIT 1", (student_id, test_id)).fetchone()
            if existing:
                session = owned_exam_session(conn, existing['id'], student_id, test_id)
            else:
                now = utcnow()
                deadline = now + timedelta(minutes=test['duration_mins'])
                if parse_time(test['end_time']):
                    deadline = min(deadline, parse_time(test['end_time']))
                session = dict(id='sess_' + uuid.uuid4().hex, test_id=test_id, student_id=student_id,
                               watermark_token=secrets.token_urlsafe(24), start_time=now.isoformat(),
                               deadline=deadline.isoformat(), watermark_hour=str(int(now.timestamp() // 3600)), status='in_progress')
                conn.execute('INSERT INTO exam_sessions (id,test_id,student_id,watermark_token,start_time,deadline,watermark_hour) VALUES (?,?,?,?,?,?,?)',
                             tuple(session[k] for k in ('id','test_id','student_id','watermark_token','start_time','deadline','watermark_hour')))
            saved = conn.execute('SELECT answers FROM saved_answers WHERE session_id=?', (session['id'],)).fetchone()
            return {**session, 'session_id': session['id'], 'answers': json.loads(saved[0]) if saved else {},
                    'policy': exam_policy.public_policy(), 'violation_count': violation_count(conn,session['id']),
                    'server_time': utcnow().isoformat(), 'expired': utcnow() > parse_time(session['deadline'])}
    finally:
        conn.close()


def validate_answers(conn, test_id, answers):
    if not isinstance(answers, dict):
        raise AppError('Answers must be an object keyed by question position')
    questions = conn.execute('SELECT id,options,correct_index FROM questions WHERE test_id=? ORDER BY id', (test_id,)).fetchall()
    for key, value in answers.items():
        if (not isinstance(key, str) or not re.fullmatch(r'[0-9]{1,6}',key) or str(int(key)) != key or
                int(key) >= len(questions) or type(value) is not int or
                not 0 <= value < len(json.loads(questions[int(key)]['options']))):
            raise AppError('Invalid question position or answer choice')
    return questions


def save_answers(session_id, student_id, test_id, answers):
    conn = get_connection()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            session = owned_exam_session(conn, session_id, student_id, test_id)
            if utcnow() > parse_time(session['deadline']):
                raise AppError('Exam deadline has passed', 409)
            validate_answers(conn, test_id, answers)
            conn.execute('INSERT INTO saved_answers VALUES (?,?,?) ON CONFLICT(session_id) DO UPDATE SET answers=excluded.answers, updated_at=excluded.updated_at',
                         (session_id, json.dumps(answers), utcnow().isoformat()))
            return {'saved_at': utcnow().isoformat(), 'deadline': session['deadline']}
    finally:
        conn.close()


def grade_and_save_result(session_id, student_id, test_id, submitted_answers, auto_submitted=False, malpractice=False):
    conn = get_connection()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            session = owned_exam_session(conn, session_id, student_id, test_id)
            return _finalize_result(conn, session, submitted_answers, auto_submitted)

    finally:
        conn.close()


def _finalize_result(conn, session, submitted_answers, auto_submitted=False, terminated=False):
    session_id, student_id, test_id = session['id'], session['student_id'], session['test_id']
    if conn.execute('SELECT 1 FROM results WHERE session_id=? OR (student_id=? AND test_id=?)',
                    (session_id, student_id, test_id)).fetchone():
        raise AppError('Result already submitted', 409)
    test = conn.execute('SELECT * FROM tests WHERE id=?', (test_id,)).fetchone()
    expired = utcnow() > parse_time(session['deadline'])
    if expired:
        # Late requests cannot introduce new answers. Grade only the last timely autosave.
        saved = conn.execute('SELECT answers FROM saved_answers WHERE session_id=?', (session_id,)).fetchone()
        submitted_answers = json.loads(saved[0]) if saved else {}
    questions = validate_answers(conn, test_id, submitted_answers)
    if not questions:
        raise AppError('Exam contains no questions', 409)
    correct = sum(submitted_answers.get(str(i)) == q['correct_index'] for i, q in enumerate(questions))
    wrong = len(submitted_answers) - correct
    score = correct * test['marks_per_question']
    total = len(questions) * test['marks_per_question']
    result_id = 'res_' + uuid.uuid4().hex
    # Client flags never establish a misconduct finding.
    conn.execute('INSERT INTO results (id,session_id,student_id,test_id,score,total_marks,correct_count,wrong_count,unanswered_count,percentage,answers,auto_submitted,malpractice) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                 (result_id,session_id,student_id,test_id,score,total,correct,wrong,len(questions)-len(submitted_answers),
                  round(100 * score / total, 1),json.dumps(submitted_answers),int(expired or auto_submitted or terminated),0))
    reason = 'Three counted monitoring violations; automatic exam termination. Human review required.' if terminated else None
    conn.execute('UPDATE results SET termination_reason=? WHERE id=?', (reason,result_id))
    conn.execute('UPDATE exam_sessions SET status=?,end_time=? WHERE id=?',
                 ('terminated_policy' if terminated else 'submitted',utcnow().isoformat(),session_id))
    return {'result_id':result_id,'score':score,'total_marks':total,'correct':correct,'wrong':wrong,
            'unanswered':len(questions)-len(submitted_answers),'percentage':round(100 * score / total,1),
            'auto_submitted':bool(expired or auto_submitted or terminated),'malpractice':False,
            'terminated':terminated,'termination_reason':reason}


def finalize_expired_sessions():
    """Finalize elapsed attempts even when their browser has been closed."""
    conn = get_connection()
    finalized = 0
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            rows = conn.execute("SELECT e.* FROM exam_sessions e WHERE e.status='in_progress' AND e.deadline IS NOT NULL AND NOT EXISTS (SELECT 1 FROM results r WHERE r.session_id=e.id OR (r.student_id=e.student_id AND r.test_id=e.test_id))").fetchall()
            for session in rows:
                if parse_time(session['deadline']) < utcnow():
                    _finalize_result(conn,session,{},auto_submitted=True)
                    finalized += 1
            conn.execute('DELETE FROM auth_sessions WHERE expires_at < ?', (utcnow().isoformat(),))
        return finalized
    finally:
        conn.close()


VIOLATION_TYPES = frozenset(exam_policy.EVENT_METADATA)


def violation_count(conn, session_id):
    return conn.execute('SELECT COUNT(*) FROM malpractice_logs WHERE session_id=? AND counted_violation=1',(session_id,)).fetchone()[0]


def monitoring_status(conn, session_id):
    row = conn.execute('SELECT id,termination_reason FROM results WHERE session_id=?',(session_id,)).fetchone()
    return {'violation_count':violation_count(conn,session_id), 'max_violations':exam_policy.MAX_VIOLATIONS,
            'terminated':bool(row and row['termination_reason']), 'result_id':row['id'] if row else None}


def log_malpractice(student_id, test_id, violation_type, severity='warning', details='', session_id='', event_id=None, source=None, metrics=None):
    if not isinstance(violation_type,str) or not isinstance(severity,str) or violation_type not in VIOLATION_TYPES or severity not in {'info','warning','violation','critical'}:
        raise AppError('Invalid monitoring event type or severity')
    details = text_field(details, 'details', 2000, required=False)
    source = source or exam_policy.EVENT_METADATA[violation_type][1]
    allowed_sources = set(exam_policy.SOURCE_LABELS)-{'legacy_unspecified'} if violation_type=='module_unavailable' else {exam_policy.EVENT_METADATA[violation_type][1]}
    if not isinstance(source,str) or source not in allowed_sources:
        raise AppError('Detector source does not match the event type')
    if metrics is None:
        metrics = {}
    allowed_metrics = {'yaw_deg','pitch_deg','face_count','observed_seconds','threshold_seconds','identity_distance','ear_std','bbox_std','detection_score','object_count','inference_ms'}
    if (not isinstance(metrics,dict) or any(k not in allowed_metrics or type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e9 for k,v in metrics.items())):
        raise AppError('Invalid detector measurements')
    if event_id is not None and (not isinstance(event_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}',event_id)):
        raise AppError('Invalid event identifier')
    conn = get_connection()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            # Verify ownership before accepting even an idempotent retry.
            session = owned_exam_session(conn,session_id,student_id,test_id,active=False)
            if event_id and conn.execute('SELECT 1 FROM malpractice_logs WHERE session_id=? AND event_id=?',(session_id,event_id)).fetchone():
                return {**monitoring_status(conn,session_id),'duplicate':True}
            if session['status']!='in_progress':
                raise AppError('Exam session is already finalized',409)
            if utcnow() > parse_time(session['deadline']):
                raise AppError('Exam deadline has passed', 409)
            counted = violation_type in exam_policy.COUNTED_TYPES
            conn.execute('INSERT INTO malpractice_logs (session_id,student_id,test_id,violation_type,severity,details,event_id,counted_violation,source,metrics) VALUES (?,?,?,?,?,?,?,?,?,?)',
                         (session_id,student_id,test_id,violation_type,severity,details,event_id,int(counted),source,json.dumps(metrics)))
            if counted and violation_count(conn,session_id)>=exam_policy.MAX_VIOLATIONS:
                saved = conn.execute('SELECT answers FROM saved_answers WHERE session_id=?',(session_id,)).fetchone()
                _finalize_result(conn,session,json.loads(saved[0]) if saved else {},True,terminated=True)
            return monitoring_status(conn,session_id)
    finally:
        conn.close()


def get_student_results(student_id):
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute('SELECT r.*, t.title AS test_title FROM results r JOIN tests t ON t.id=r.test_id WHERE student_id=? ORDER BY submitted_at DESC,id DESC', (student_id,))]
    finally:
        conn.close()


def get_malpractice_logs() -> List[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    rows = cur.execute("""
    SELECT m.*, s.name as student_name, s.register_number, t.title as test_title
    FROM malpractice_logs m
    LEFT JOIN students s ON m.student_id = s.id
    LEFT JOIN tests t ON m.test_id = t.id
    ORDER BY m.timestamp DESC
    LIMIT 100
    """).fetchall()
    conn.close()
    logs=[]
    for row in rows:
        event=dict(row)
        event['event_label']=exam_policy.EVENT_METADATA.get(event['violation_type'],('Unknown event',None))[0]
        event['source_label']=exam_policy.SOURCE_LABELS.get(event['source'],'Unknown detector')
        event['metrics']=json.loads(event['metrics']) if event['metrics'] else {}
        event['timestamp']=parse_time(event['timestamp']).isoformat()
        logs.append(event)
    return logs

def get_admin_dashboard_stats() -> Dict[str, Any]:
    conn = get_connection()
    cur = conn.cursor()

    total_students = cur.execute("SELECT COUNT(*) as c FROM students WHERE role = 'student'").fetchone()['c']
    active_tests = cur.execute("SELECT COUNT(*) as c FROM tests WHERE is_active = 1").fetchone()['c']
    avg_score = cur.execute("SELECT AVG(percentage) as a FROM results").fetchone()['a'] or 0.0
    total_violations = cur.execute("SELECT COUNT(*) as c FROM malpractice_logs").fetchone()['c']

    # Recent results
    recent_res = cur.execute("""
    SELECT r.*, s.name as student_name, s.register_number, t.title as test_title
    FROM results r
    LEFT JOIN students s ON r.student_id = s.id
    LEFT JOIN tests t ON r.test_id = t.id
    ORDER BY r.submitted_at DESC
    LIMIT 15
    """).fetchall()

    conn.close()
    return {
        "total_students": total_students,
        "active_tests": active_tests,
        "average_score": round(avg_score, 1),
        "total_violations": total_violations,
        "recent_results": [dict(r) for r in recent_res]
    }

if __name__ == "__main__":
    init_db()
    print("Database initial verification passed!")
