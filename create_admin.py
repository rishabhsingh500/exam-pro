#!/usr/bin/env python3
"""Create a local administrator interactively; never expose admin registration publicly."""
import getpass
import sqlite3
import db


def main():
    db.init_db()
    name = input('Administrator name: ').strip()
    email = input('Administrator email: ').strip().lower()
    password = getpass.getpass('Password (8–128 characters): ')
    if password != getpass.getpass('Confirm password: '):
        raise SystemExit('Passwords do not match')
    try:
        student_id = db.create_student({'name': name, 'email': email, 'password': password,
                                        'register_number': 'ADMIN_' + db.uuid.uuid4().hex[:12]})
        conn = db.get_connection()
        try:
            with conn:
                conn.execute("UPDATE students SET role='admin' WHERE id=?", (student_id,))
        finally:
            conn.close()
    except (db.AppError, sqlite3.Error) as error:
        raise SystemExit(str(error))
    print('Administrator created. Sign in through the backend API.')


if __name__ == '__main__':
    main()
