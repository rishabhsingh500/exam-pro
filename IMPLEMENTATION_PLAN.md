# ExamPro implementation and research plan

Continue the existing HTML/CSS/JavaScript interface, Python REST service and SQLite database.
The pages now use the same local REST backend through a migration adapter. This remains a local
research prototype; production deployment and participant validation are outstanding.

## Milestones and acceptance checks

1. **Backend security and examination integrity (implemented; regression checks pass)**
   - Back up existing source and database; migrate without deleting records.
   - Random-salt PBKDF2 passwords, upgrade legacy hashes on successful login.
   - Persist hashed authentication tokens; expiry, logout, password change and role checks.
   - Allowlist public assets; protect database, source, backups and HEAD requests.
   - Validate input, ownership, availability, server deadlines and duplicate submissions.
   - Regression tests must reproduce the audit failures and verify their rejection.
2. **Database and application API completion**
   - Student profile, answer autosave/resume, personal results and violation history.
   - Admin student, assessment, question and announcement management; safe archival.
   - Verify that student A cannot access or modify student B's records.
3. **Frontend integration and admin workflow**
   - Connect every existing page to the same Python backend; remove Firebase dependencies.
   - Remove browser-side grading, URL-based result claims, hard-coded admin checks and remote uploads.
   - Verify registration → login → dashboard → start → save → submit → result, and admin CRUD.
   - Verify loading/error states, mobile layouts, expired sessions and failed requests.
4. **Watermark research module**
   - Use one versioned encoder algorithm in browser, decoder and dataset generator.
   - Persist session payload parameters; implement genuine image decoding in admin API.
   - Use rejection thresholds and negative controls; a best match is not proof of attribution.
   - Test screenshots first, then synthetic distortions, then consenting physical screen-camera captures.
   - Measure PSNR, SSIM, BER, recovery and attribution accuracy with recorded seeds/configuration.
   - Decide whether BCH is justified by measured failures; otherwise document deviation from plan.
5. **Gaze and head-pose research module**
   - Validate model loading, permissions, calibrated yaw/pitch, absence and multiple faces.
   - Keep typed events distinct from tab switching; deduplicate and throttle events.
   - Research rules: yaw >25° for 3s, absence >5s; automatic submission disabled until validated.
   - Compare approximate pose against a true pose solver before claiming PnP implementation.
6. **Identity and basic liveness research module**
   - Genuine descriptors only; explicit consent, private retrieval, deletion and retention controls.
   - No random enrollment fallback; show unavailable status when models/camera fail.
   - Test identity and liveness separately. Blink/movement checks do not establish replay resistance.
7. **Integrated testing and experimental evaluation**
   - Browser end-to-end tests and permission-denied/degraded-module cases.
   - Reproducible CSV outputs, ground truth, train/calibration/test separation and uncertainty.
   - Watermark grid target: 50 identities ×18 conditions =900 synthetic samples. Report actual size.
   - Gaze: labelled clips; identity: consented genuine/impostor trials; spoof: photo/replay trials.
   - Record hardware, browser, FPS, latency, false positives and limitations.
   - Synthetic tests cannot substitute for real participant or physical capture studies.
8. **Research paper, project recommendations and demonstration**
   - Verify references and align methodology with actual implementation.
   - Remove unsupported percentages, hardware benchmarks and claims of guaranteed prevention.
   - Fill results only from saved experiment outputs; label unperformed evaluations clearly.
   - Recommend scope/algorithm/threshold changes based on failure analysis and false alerts.
   - Finish setup guide, dependency list, architecture, demo instructions and limitations.

## Evidence rules

- A source file is not evidence that a feature works.
- Report backend tests, browser tests, synthetic experiments and participant studies separately.
- Never invent participant data, biometric vectors, watermark matches, accuracy or citations.
- Webcam recordings and biometric templates must not be uploaded to third-party services.
- Monitoring alerts are signals for human review, not automatic misconduct findings.

## Current baseline

Audit: 12 original tests passed, but additional probes confirmed unauthenticated database downloads,
admin API reads, admin self-registration and unowned/sessionless submission. The forensic API
simulates attribution and crashes. Frontend pages use inconsistent Firebase projects, not api.js.
Original database: 7 accounts, 2 tests, 9 questions, 0 sessions, 3 results, 3 logs, 1 announcement.

## Progress log

- Initial audit completed; original source and database backed up under `.backups/` before edits.
- Initial audit did not verify computer-vision accuracy or browser workflows; later verification is recorded below.

## Implementation checkpoint — 22 November 2026

- [x] Preserve original source and database under `.backups/`.
- [x] Backend sessions, PBKDF2 upgrade, role authorization, file allowlisting and request validation.
- [x] Server-owned exam attempts, answer autosave/resume, grading, deadlines and duplicate/concurrent submission rejection.
- [x] Profile, personal results, admin test/question management, student archival and text announcements.
- [x] Replace Firebase network calls in all seven application pages with local authenticated REST calls.
- [x] Remove random forensic results, random face enrollment, browser-side grading and URL-provided scores.
- [x] Optional face-template consent, private self retrieval and live-record deletion.
- [x] Real experimental forensic matching with threshold/margin rejection; original-scale crops only.
- [x] Preserve the 64px browser tile and verify exact Python/JavaScript pixels, including Unicode identifiers.
- [x] Persist the watermark hour in the exam session and use it on resume.
- [x] Typed monitoring metadata; warning-based automatic submission disabled while accuracy is unmeasured.
- [x] 31 backend regression tests pass on temporary databases; original-row preservation checked.
- [x] Six algorithm/metric/synthetic-rule tests pass.
- [x] Browser workflow verified: admin login/create assessment → registration without camera → dashboard →
  denied-camera exam → autosave → server grading → stored result → profile.
- [x] Actual face model weights load in the browser; no participant capture used.
- [x] Actual browser-rendered question-card crop recovers through the admin image API.
- [x] Fix profile overflow and verify the profile at a 390px mobile viewport.
- [x] Synthetic watermark experiment: 50 clean +900 degraded +50 negative images, CSV/JSON outputs and chart.
- [x] Collection protocol, empty annotation/trial templates, metric script and reproducible setup instructions.
- [x] Replace unsupported paper results with measured outcomes and explicit evaluation gaps.
- [ ] Redesign camera-robust watermarking: the baseline failed all 900 degraded samples. Do not claim completion of the intended physical-camera module.
- [ ] Implement and validate BCH/authenticated session payloads and geometric synchronization if retained in the methodology.
- [ ] Collect consented physical captures and labelled participant trials; evaluate gaze precision, face FAR/FRR and spoof resistance.
- [ ] Calibrate or replace approximate pose angles before claiming a true PnP implementation.
- [ ] Full responsive/accessibility/cross-browser QA and offline model packaging.
- [ ] Enforced biometric/backup retention, operational security review and production HTTPS deployment.
- [ ] Final IEEE typesetting, author details, supervisor review and participant-supported conclusions.

Measured watermark outcome: 50/50 clean recovered; 0/900 degraded recovered; 50/50 negative controls
rejected. Mean clean PSNR 36.449 dB and luminance SSIM 0.917925. No real-camera, gaze, identity or
anti-spoof accuracy is inferred from these figures. The working paper explains the required algorithm changes.

## User-requested trial policy update

The user requested automatic removal after more than two detected violations and shorter gaze timing.
This supersedes the earlier default that disabled warning-based submission. The server now ends the
attempt on the third counted event, grading only autosaved answers and recording a policy termination
reason for review. The trial settings are 1.25 seconds of sustained head/gaze deviation and 2 seconds
of face absence. Visible session watermarks and an active-examination refusal request are included on
each question card. These are deterrence/context signals, not guaranteed camera or external-AI blocking.
Real-user false-positive evaluation remains pending; research methodology must state this policy version.

Trial policy verification: 35 backend regression tests, 7 research-logic checks and 200 endpoint/page
checks passed. Browser simulation verified two warnings, third-strike termination, saved-answer grading,
visible per-question session watermark, readable active-examination notice, and original-scale texture
recovery with the added visible overlay. No external-AI refusal or physical-camera prevention is claimed.

## Monitoring-label correction

Fixed the admin renderer that previously displayed every log as “switches”. Added explicit
head-turn/head-tilt types, per-event detector and numeric measurements, UTC timestamp normalization,
identity-mismatch precedence, and informational identity-unavailable events. Unknown historical
sources remain marked unrecorded. Backend tests cover mixed event types and source validation;
synthetic tests cover distinct head/presence triggers and overlapping identity/liveness signals.

Monitoring-label verification: 37 backend tests, 9 research-logic checks and 200 endpoint/page checks
passed. The browser admin-table test verifies distinct head-turn, face-absence and tab-hidden rows with
correct detector sources, while retaining the automatic third-strike policy. Report columns have a
scrollable minimum width so source/details are readable. No real-camera classification accuracy is inferred.

## Device detection and remaining-work checkpoint — 22 November 2026

- [x] Add local COCO-SSD phone/laptop/TV/remote detection to the same three-strike server policy, with typed source/metrics, sustained-observation grace and repeat throttling.
- [x] Reuse a single camera stream; separate device/landmark setup failures and stop inference on termination/navigation.
- [x] Bundle monitoring libraries/weights, charts and icons locally, with source URLs, versions, SHA-256 hashes and an exact server allowlist.
- [x] Add non-exam diagnostics; browser-verify local phone blank-frame inference, all identity model loads and FaceMesh WASM blank-frame processing.
- [x] Add signed visible QR session markers and genuine optical decoding/signature validation; keep the failed invisible-texture baseline separate.
- [x] Record development and separate-ID holdout QR experiments, including small-marker failures and no-marker controls.
- [x] Finalize expired attempts on a 30-second server worker even after browsers close.
- [x] Supply a double-click launcher, explicit retention preview/apply tooling, device-data collection template and metric uncertainty output.
- [ ] Train/validate a separate model for standalone cameras/tablets. The installed model has no camera/tablet class; unsupported labels are not invented or counted.
- [ ] Collect consented participant clips/device trials/physical screen photos and measure false alerts, identity FAR/FRR, spoof resistance and wrongful policy terminations. No participant data was supplied.
- [ ] Validate physical head angles or replace the approximate estimator with a calibrated solver before claiming PnP or eye-gaze accuracy.
- [ ] Owner-approved retention periods/application, at-rest key/encryption deployment, a real HTTPS hosting target and operational security review.
- [ ] Complete cross-browser/assistive-technology trials and supervisor-approved paper authorship/typesetting. Browser automation and synthetic data do not complete these studies.

The broad completion request cannot turn unperformed human/physical studies or absent device classes into implemented accuracy. The status above deliberately separates completed software and reproducible synthetic evaluation from work needing real recordings, trained weights or deployment decisions.

Release verification: 42 backend tests, 10 research/logic checks and 288 endpoint/asset checks passed. Local browser diagnostics loaded COCO-SSD and face identity models and executed FaceMesh WASM on blank frames. No physical phone/camera accuracy was measured.

## Latest change: invisible-only exam marking

At the user's request, removed the QR marker, visible student/session label, repeated text overlay and active-exam assistance banner. Session responses no longer generate QR images; the investigator uses only the invisible-texture matcher. QR source scripts were archived in the change backup and removed from the active project. Existing experiment outputs remain historical evidence, not an active feature. The original-scale screenshot demo remains supported; camera-photo robustness and perceptual invisibility across displays remain unvalidated. Earlier visible-marker checkpoints above describe prior versions.

## Latest user-flow simplification

Removed the forensic investigator panel and its handlers from admin, retaining the monitoring-event table. Removed the student watermark opt-in, screenshot download controls and watermark disclaimer. The invisible watermark is embedded automatically and existing webcam setup runs automatically on Start Test. Browser/OS camera permission cannot be bypassed. Removed the login monitoring-check link and replaced the old diagnostics page with a login redirect. Historical demo captures/instructions above refer to previous versions. The research matching endpoint remains admin-only and independent of these screens.

## Current watermark: visible ExamPro branding

The question card now repeats a visible diagonal **ExamPro** watermark over its text, options and images. It is automatic, ignores pointer events and adds no opt-in controls. The invisible texture encoder is no longer loaded or applied by the exam page. There are no QR codes or student/session identity overlays. Earlier invisible-watermark and matching experiments describe historical versions; this brand-only overlay cannot identify a leaked image's source session.
