# ExamPro

Existing HTML/CSS/JavaScript pages now communicate with a local Python REST API and SQLite.
The visual layouts are retained. `local-data.js` adapts the former page data calls to authenticated
REST requests; Firebase is no longer the application's database or authentication service.

## Start on your Mac

From this project folder:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server.py
```

Open **http://127.0.0.1:8000**. Keep the server terminal open. Ctrl+C stops it.
Create a fresh environment after extracting this archive. Subsequent starts need only the last command.
The core backend can also run with `python3 server.py`; image investigation requires the image dependencies.
Use Python 3.9 or newer. `requirements-lock.txt` records the environment used for the synthetic experiments.

The original database is retained. Startup adds schema fields and tables without deleting existing records.
Legacy passwords upgrade to random-salt PBKDF2 after successful login. Historical backup folders are omitted from this distribution. Do not overwrite the working database while
the server is running. SQLite backup files need not be byte-identical to represent identical rows.

## Accounts

Use your existing local account credentials. New public registrations always create students.
Create a new administrator with an interactive local command:

```bash
.venv/bin/python create_admin.py
```

Select **Role Staff** on the login page for an administrator. Permission comes from the database role,
not a hard-coded email list or shared security code. Change the original demo passwords before real use.
The API password-change route revokes all sessions. Email password reset is not configured.

For a separate demonstration database with sample accounts:

```bash
EXAMPRO_DB=/tmp/exampro-demo.db .venv/bin/python server.py --demo
```

The explicitly seeded demo administrator is `admin@akg.edu` / `admin123`; the sample student account
`rishabh@akg.edu` uses `student123`. These are development fixtures, not secure production credentials.
No accounts are automatically seeded on a fresh database without `--demo`.

## Demonstration

1. Sign in as an administrator and create an active test with questions and correct choices.
   Total marks are calculated from question count × marks per question on the server.
2. Create a student account, accepting the terms. Face enrollment is optional; the separate checkbox
   permits face-template storage. Camera/model failure must not create a fake descriptor.
3. Start the test. The server creates/resumes the attempt and supplies its deadline.
4. Select answers; the page saves them to the server. Reload/resume preserves saved answers.
5. Submit. The server grades the answers and the result page fetches the stored result.
6. Review monitoring metadata as an administrator. On the third counted violation, the trial policy ends the attempt and grades saved answers. This policy outcome is subject to administrator review.
7. Start an exam to see the visible ExamPro watermark on the question card. The admin forensic panel
   has been removed. Historical invisible-watermark research tools are retained separately;
   a mobile camera-blocking application is a proposed extension, not an implemented component.

The backend enforces one submitted result per student and test. Late requests cannot introduce answers:
only the last timely autosave is graded. The running server checks every 30 seconds and finalizes expired attempts from timely autosaved answers even if the browser is closed.

## Verify

```bash
python3 test_suite.py
.venv/bin/python research_tests.py
.venv/bin/python generate_test_dataset.py --save-images
.venv/bin/python plot_research.py experiment_results/watermark-v1
```

Backend tests create a temporary database and their own local port; they never use the project's database.
Research tests validate JavaScript/Python pixel parity, synthetic timing rules and metric arithmetic.
They do not establish face/gaze model accuracy.

The optional `browser_smoke.cjs` uses Playwright and a separate temporary database. Install Playwright
in a test environment, then run `node browser_smoke.cjs`. Set `CHROME_BIN` for a nondefault browser,
`PYTHON=.venv/bin/python` for image analysis and `CHECK_WATERMARK=1` to assert genuine screenshot recovery.

## Measured research status

Saved observations: `experiment_results/watermark-v1/observations.csv`, `visual_quality.csv`, `summary.json`.
Seed 42; 50 synthetic identities; 900 degraded samples plus 50 clean samples and 50 negative controls.
The baseline recovered 50/50 clean images, recovered 0/900 degraded images, and rejected 50/50 negatives.
Mean clean-image PSNR: 36.449 dB; mean luminance SSIM: 0.917925. These are synthetic observations,
not evidence of imperceptibility, real-camera robustness or a population-level false-match rate.

See `RESEARCH_COLLECTION_GUIDE.md` for the participant/physical-capture protocol and empty templates.
No real gaze precision, face-verification accuracy, spoof resistance or browser FPS has been measured.
The original unsupported paper claims have been replaced with an evidence-based working draft.

## API overview

All routes below except registration, login and health require a validated bearer token or session cookie.
The browser uses an HttpOnly, SameSite cookie and keeps no bearer token in local storage.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | Backend status |
| POST | `/api/auth/register`, `/api/auth/login` | Student registration and login |
| GET | `/api/auth/me` | Current safe profile |
| POST | `/api/auth/logout`, `/api/auth/password` | Revoke session / change password |
| GET | `/api/tests`, `/api/tests/{id}` | Available tests; no answer key for students |
| POST | `/api/tests/{id}/start` | Create or resume owned attempt |
| POST | `/api/tests/{id}/answers` | Save answers before deadline |
| POST | `/api/tests/{id}/submit` | Grade and finalize once |
| GET | `/api/results` | Own results |
| POST | `/api/proctor/violation` | Typed metadata for an owned active session |
| GET | `/api/admin/stats`, `/api/admin/malpractice` | Administrator reports |
| GET/POST | `/api/data/{kind}[/{id}]` | Page resources with per-resource role/ownership rules |
| GET | `/api/biometrics` | Own consented template only |
| POST | `/api/biometrics/enroll`, `/api/biometrics/delete` | Enroll/delete own template |
| POST | `/api/forensic/investigate` | Admin-only experimental image matching |

Resource kinds: students, tests, results, malpracticeLogs, announcements, staff, courses, notifications.
Students cannot write scores or answer keys. Test questions and marking lock after the first attempt.
Deleting a test archives it; deleting a student archives login access and retains results/evidence.
Staff directory entries do not create login accounts. Bulk student-account import is not implemented.

## Remaining limitations

- Watermark v1 is a fragile texture baseline. Camera-robust synchronization and BCH/payload decoding
  remain research work. Do not lower the threshold using the final test set to conceal failure.
- Gaze angles are approximate geometric estimates, not a true PnP solver or direct eye-gaze measurement.
  Blink/bounding-box variation is basic liveness screening, not reliable replay detection.
- Monitoring scripts, model weights, charts and icons are bundled locally under assets/ and allowlisted by assets/manifest.json. Browser checks verified local phone inference, face model loading and FaceMesh WASM processing on blank frames. Real-device accuracy is unmeasured. The UI uses system fallback fonts offline.
- Photo/announcement attachments, external chatbot, email reset and bulk account import are unavailable;
  the UI reports unavailable status. Text announcements and staff directory entries are supported.
- Biometrics are not encrypted at application level; deletion affects the live record, not old backups.
  Define retention and backup deletion before collecting participant data.
- The server defaults to loopback. Internet deployment needs HTTPS, appropriate cookie settings,
  deployment configuration and a broader security review. This is a local research prototype.
- An old third-party upload secret was removed from the frontend. Rotate it in the provider account if
  it is still active; editing a source file does not revoke a previously exposed credential.

## Trial examination policy (updated)

The server ends an attempt on the third counted violation. The first two show warnings; the third
atomically grades the latest saved answers and closes the session. Reloading does not reset the count.
Repeated delivery of the same event ID is idempotent. Module-unavailable messages and ordinary eye
closure do not count as violations. Counted events are tab changes, sustained look-away, sustained
face absence, multiple people, identity mismatch and the basic liveness alert.

`exam_policy.py` holds the trial settings: 1.25 seconds for look-away and 2 seconds for face absence.
These faster settings are uncalibrated and can increase false alerts; an administrator should review
termination records before making a misconduct decision. Monitoring remains browser-based and can
be tampered with; the server enforces the limit on the events it actually receives.

Question cards now use invisible-texture watermarking only, following the request to remove all visible markings. Camera-photo robustness remains unresolved.

The prioritized implementation checklist and outstanding acceptance checks are in `IMPLEMENTATION_PLAN.md`.

## Monitoring event classification

The admin log displays the actual event type, reported detector, measurements, session, UTC-derived
local timestamp and whether the event counted toward termination. It no longer labels every event
as a tab switch. Head yaw and pitch triggers have separate `head_turn` and `head_tilt` types;
these are head-pose signals, not calibrated eye-gaze measurements. Face absence, multiple faces,
identity mismatch and basic liveness warnings retain their own types. Identity mismatch takes
precedence over a liveness warning when both arise in the same face comparison, so a static impostor
is not mislabeled solely as a spoof attempt. Missing data during identity checking is informational;
continuous face-absence detection handles absence strikes separately.

New events store a validated detector source and limited numeric measurements. This is provenance
reported by the browser, not tamper-proof proof of misconduct. Old events without stored provenance
show “Not recorded (older event)”; their historical source/type is not invented or rewritten.

### Course and branch assignments

Students have separate course (for example BTech) and branch (for example CSE) fields. Registration collects both. Administrators can update them in Students → student details → Save Course and Branch. Academic identity cannot be changed by students.

The test editor has separate Target Courses and Target Branches groups. A student must match both groups; multiple values within a group are alternatives. Leaving a group empty, or selecting All, allows everyone in that group. Legacy department restrictions remain enforced until edited. Existing students with no recorded course need an administrator to fill it before accessing a course-restricted exam. Existing results and questions are preserved.

### Automatic watermark and monitoring

The exam automatically applies its invisible background texture and starts webcam/device/head monitoring when Start Test is pressed. There is no app-level watermark checkbox, screenshot download control or monitoring diagnostics page in the student flow. Browsers still require camera access permission on first use; the website cannot bypass it. Previously granted camera access is reused according to browser settings.

The admin panel shows monitoring violations only; its forensic image-upload panel has been removed. The experimental admin-only matching API remains available for research scripts, separately from the normal user interface. Old diagnostics URLs redirect to login. Historical screenshot-demo instructions and screenshots describe earlier versions.

### Visible device policy and local models

The exam shares one webcam stream between local facial-landmark, identity and COCO-SSD object inference. Supported device classes are cell phone, laptop, TV/screen and remote. A score of at least 0.65 sustained for 1.25 seconds produces a typed counted event; persistent detections can repeat every 5 seconds. One inference frame can add at most one device strike. Low scores, transient frames and unsupported labels are not counted. Device alerts share the global three-strike termination policy with head/presence/tab alerts. A failure to load a model is informational and does not add a strike. Frames are neither uploaded nor saved by the device detector. Standalone cameras, tablets and devices outside the view are unsupported. Existing computer equipment visible in the webcam can generate alerts; review the setup and false positives before real exams.

Local asset versions and SHA-256 hashes are recorded in assets/manifest.json. To rebuild the bundle once with an internet connection, run .venv/bin/python prepare_assets.py. The server serves only listed assets. The former diagnostics page has been removed from the user flow; old links redirect to login.

### Invisible-only watermarking

The exam contains no QR marker, student/session label, repeated text watermark or active-exam assistance banner. The low-opacity session-linked texture remains in the question-card background in the question card. No claim of perceptual invisibility across all displays has been validated. Matching supports original-scale screenshots; resized/compressed images and physical camera photos remain unreliable. The investigator runs only the texture matcher. Earlier signed-QR experiments are historical and are not part of the active exam workflow.

### Startup and maintenance

On macOS double-click **Start ExamPro.command** and keep its Terminal window open. The login address is http://127.0.0.1:8000/login.html. This starts the app independently of the chat session.

To preview retention without deleting anything, run .venv/bin/python maintenance.py --biometric-days 90 --backup-days 30. These example periods must be agreed with the owner/supervisor. Only --apply removes the reported expired data; this has not been run on the main database. Old templates with no consent timestamp are reported separately. Keep a record of the agreed retention and backup policy before collecting participant data.

## Current watermark: visible ExamPro branding

The question card now repeats a visible diagonal **ExamPro** watermark over its text, options and images. It is automatic, ignores pointer events and adds no opt-in controls. The invisible texture encoder is no longer loaded or applied by the exam page. There are no QR codes or student/session identity overlays. Earlier invisible-watermark and matching experiments describe historical versions; this brand-only overlay cannot identify a leaked image's source session.
