#!/usr/bin/env python3
"""Preview retention cleanup. Apply only after the owner chooses retention periods.

Backup cleanup is intentionally separate: old database copies can retain biometrics.
This command only considers the project's .backups directory, never unrelated files.
"""
import argparse
from datetime import timedelta, datetime, timezone
from pathlib import Path
import db


def retention_report(biometric_days, backup_days, apply=False):
    now = db.utcnow()
    cutoff = (now - timedelta(days=biometric_days)).isoformat()
    conn = db.get_connection()
    try:
        rows = conn.execute('''SELECT id FROM students WHERE face_descriptor IS NOT NULL
            AND biometric_consent_at IS NOT NULL AND biometric_consent_at < ?''', (cutoff,)).fetchall()
        if apply:
            with conn:
                conn.execute('''UPDATE students SET face_descriptor=NULL,biometric_consent_at=NULL
                    WHERE face_descriptor IS NOT NULL AND biometric_consent_at IS NOT NULL AND biometric_consent_at < ?''', (cutoff,))
        unconsented = conn.execute('SELECT COUNT(*) FROM students WHERE face_descriptor IS NOT NULL AND biometric_consent_at IS NULL').fetchone()[0]
    finally:
        conn.close()
    backups = []
    root = Path(__file__).resolve().parent / '.backups'
    if root.exists() and not root.is_symlink():
        for path in root.rglob('*.db'):
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                continue
            modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            if modified < now - timedelta(days=backup_days):
                backups.append(str(path.relative_to(root)))
                if apply:
                    path.unlink()
    return {'mode':'applied' if apply else 'preview_only','expired_biometric_templates':len(rows),
            'legacy_templates_without_consent_timestamp':unconsented,
            'expired_database_backups':backups, 'biometric_days':biometric_days,'backup_days':backup_days}


if __name__ == '__main__':
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--biometric-days',type=int,required=True)
    parser.add_argument('--backup-days',type=int,required=True)
    parser.add_argument('--apply',action='store_true',help='Permanently remove the previewed expired records/files')
    args=parser.parse_args()
    if min(args.biometric_days,args.backup_days) < 1:
        parser.error('Retention periods must be positive')
    print(json.dumps(retention_report(args.biometric_days,args.backup_days,args.apply),indent=2))
