# ExamPro research collection guide

No participant or physical capture data was supplied. The current results are synthetic only.
The templates in `research/` intentionally contain headers and no invented observations.

## Consent and storage

Explain the study, the signals collected, the right to stop and the deletion procedure before recording.
Use anonymous participant IDs. Keep consent forms separately from recordings. Store recordings in a
private local folder outside publicly served assets; do not put recordings in Git or cloud uploads.
Agree a deletion date with your supervisor and participants before collecting. A suggested project
workflow is deletion after assessment and review; this is a proposal, not an enforced system policy.
Only enroll face templates with explicit consent. The profile page can delete the active template.
Local SQLite stores templates without application-level encryption: use a protected device and restrict
database access. Backups may still contain old templates and need a documented retention/deletion policy.

## Watermark: next physical study

1. Start a new test attempt and record its session ID, browser zoom, screen size and device pixel ratio.
2. Capture a clean original-scale crop of the question card as the positive control.
3. Capture the same content without a watermark and from a different session as negative controls.
4. With consent, photograph the display at planned distances (30/60/100 cm), angles (0/15/30 degrees)
   and two measured lighting conditions. Record actual conditions; do not treat simulated blur as a
   physical distance measurement. Keep a fixed calibration subset separate from final evaluation.
5. Record the accepted/rejected outcome and recovered session, including failures, in
   `research/physical_capture_template.csv`.
6. Do not submit the current pixel-texture baseline as camera-robust: it failed all 900 degraded
   synthetic trials. Improve synchronization, spatial frequency and error correction first.

## Gaze and presence: proposed 60-clip pilot

Recruit approximately 10 consenting volunteers if your supervisor approves; six clips per volunteer
would produce 60 clips. This is a proposed study size, not collected data or a statistically justified
sample size. Include normal reading, deliberate left/right head turns, looking down, leaving the frame,
and two consenting people in frame. Include ordinary blinks, glasses and posture changes.

Two annotators should label time intervals independently using `clip_annotations_template.csv` and
resolve disagreements without viewing model predictions. Separate participants used for threshold
calibration from those used for final evaluation. Define an event-level matching tolerance before testing.

For `trials_template.csv`, gaze positive (`y_true=1`) means an annotated violation; `y_pred=1` means a
detected violation. Measure precision, recall, F1, false-positive rate and event latency. Specify whether
the metric unit is frame, clip or event. Do not count thousands of correlated frames as independent people.
The current angles are geometric estimates, not calibrated PnP results. Do not claim physical-angle accuracy.

## Identity and liveness

Collect genuine and impostor comparisons without publishing identities. Identity positive means the
same person and prediction positive means accepted. Report FAR (impostors accepted / impostor trials)
and FRR (genuine users rejected / genuine trials). Never evaluate the same capture as enrollment and test.

Evaluate liveness separately on consenting live users, printed photos and screen replays. For spoof trials,
positive means an attack. Report attack detection and false alarms on genuine users. Stillness is not proof
of spoofing; motion in replay video can defeat a blink/movement heuristic. Avoid automatic sanctions.

## Performance and reproducibility

Record CPU, RAM, operating system, browser version, video resolution, model version, browser zoom,
warm-up interval and observation duration. Measure FPS and latency while all modules run together.
Distinguish decoder milliseconds from browser FPS and from whole-workflow latency.

Run metrics only after filling a measured-trial CSV:

```bash
python3 evaluate_research.py research/my_gaze_trials.csv --task gaze --output experiment_results/gaze.json
python3 evaluate_research.py research/my_identity_trials.csv --task identity --output experiment_results/identity.json
python3 evaluate_research.py research/my_spoof_trials.csv --task spoof --output experiment_results/spoof.json
```

Empty input is rejected. Do not copy synthetic rule-test outcomes into an accuracy table. Discuss
sampling bias, confidence intervals and population limits with the supervisor before final submission.

## Visible-device detection study

The installed COCO-SSD model supports cell phone, laptop, TV and remote classes. It has no standalone camera or tablet class. Do not label a passed synthetic policy check as detector accuracy. Cameras/tablets require a separately trained and held-out validated model before they may be counted automatically.

Use diagnostics.html to check local inference and try the camera without creating exam violations. Record only with consent. Compare phone front/back/edge views, different distances and lighting, partial occlusion, ordinary hands, books, calculators and no-device controls. Keep participants and device instances separate between calibration and evaluation. Annotate supported-device presence using research/device_trials_template.csv. Run evaluate_research.py with --task device only on filled observations. Report false positives during normal reading, missed devices, inference latency and the number of wrongful third-warning terminations.

## Current invisible-only watermark study

The visible QR alternative has been removed. Existing QR datasets are historical and must not be reported as performance of the current invisible-only system. Use the original-scale screenshot controls and physical-capture protocol above for the texture baseline, recording failures. Evaluate perceptual visibility with consent before making a naked-eye imperceptibility claim.

## Retention tooling

maintenance.py previews expired consented face templates and database backups using owner-supplied retention periods. Preview makes no changes; --apply permanently deletes the listed expired material. Templates missing a consent timestamp are reported separately for explicit review. Do not activate deletion until the owner/supervisor agrees the periods and confirms the preview. Live deletion alone does not remove biometric data from remaining historical backups.
