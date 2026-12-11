# ExamPro: Local Examination Monitoring and Invisible Watermark Baseline Evaluation

**Working IEEE-style content draft — 22 November 2026.** This is not a completed participant study or a camera-robust watermark claim. Author names, affiliation, supervisor approval and final IEEE typesetting must be confirmed before submission. The original draft is preserved in the pre-implementation backup.

## Abstract

Online examination software can combine assessment delivery with monitoring and post-leak investigation, but software integration alone does not establish detection reliability. This work develops an existing browser interface into a local Python/SQLite prototype with authenticated sessions, role checks, server-side grading, answer autosave and administrator review. The initial three research components are integrated at different validation levels: tiled browser watermarking, MediaPipe-based facial-landmark monitoring and face-api.js identity comparison with basic movement-based liveness screening. A deterministic benchmark evaluates 50 synthetic watermark identities across 900 degraded images, supplemented by 50 clean positive controls and 50 negative controls. The texture baseline correctly attributes all 50 clean samples but rejects all 900 degraded samples. It produces no accepted matches among the 50 negative controls. Average clean-image PSNR is 36.449 dB and average luminance SSIM is 0.917925 under the stated synthetic rendering procedure. These findings demonstrate clean digital-crop recoverability and substantial failure under the implemented degradation grid. Gaze, identity and presentation-attack accuracy remain unmeasured because no consented participant data were available. The study motivates synchronized, lower-frequency or transform-domain watermarking and an independently calibrated evaluation before examination enforcement.

**Keywords—** online examination; watermarking; browser inference; server-side grading; reproducibility; negative controls.

## I. Introduction

An examination platform must distinguish assessment correctness, monitoring signals and misconduct decisions. A working login or webcam script cannot demonstrate reliable detection of unauthorized assistance. A photograph taken by an external device also crosses a different image-formation channel from a direct screenshot. This project therefore treats camera-robust attribution as an experimental question rather than an assumed feature.

The initial implementation combined Firebase-facing browser pages with a separate Python/SQLite service. Its Python tests passed despite unauthenticated administrative access and direct database downloads. The interface also produced random forensic identities, and unsuccessful face enrollment could be replaced by random vectors. Those behaviours prevented meaningful evaluation. The present implementation removes these simulated successes, establishes one application backend and records both successful and failed experiments.

The contributions are an integrated local assessment workflow, a reproducible cross-language watermark baseline, explicit rejection of unreliable forensic matches, and an evaluation protocol that separates software tests from participant-dependent performance measurements. This work does not claim a novel face-recognition network or guaranteed malpractice prevention.

## II. Related Work and Scope

StegaStamp addresses recovery through a learned image embedding and decoding system that models physical distortions [1]. Its approach motivates studying the transmission channel rather than assuming that a clean digital watermark survives photography. ExamPro does not implement StegaStamp, and no numerical comparison with that system has been performed.

MediaPipe describes a framework for perception pipelines [2]. ExamPro uses its browser FaceMesh component for landmarks and face-count signals; the framework paper is background, not evidence of this project's detection accuracy.

Euclidean embeddings are established in face-verification research, including FaceNet [3]. ExamPro uses the pretrained models distributed with face-api.js [4], not a newly trained FaceNet model. Results from either publication or library benchmarks cannot be transferred to this project's population, cameras or lighting.

The literature comparison is methodological. A quantitative state-of-the-art comparison is deferred until compatible datasets, attack definitions and reproducible implementations are available. Public datasets named in the earlier plan have not been downloaded or evaluated in this run.

## III. System Architecture

The browser serves the existing homepage, registration, login, dashboard, examination, result, profile and administrator layouts. The pages call a same-origin REST service through an API client and a migration adapter. The adapter retains existing page-controller conventions while replacing Firebase persistence with local endpoints. It polls resource updates at 15-second intervals; it is not a server-push transport.

The Python service validates request bodies, session tokens, resource permissions and examination ownership. SQLite holds user accounts, tests, questions, exam sessions, results, monitoring logs, announcements, authentication sessions and saved answers. Supplementary records support a staff directory, course information and notifications. Staff directory records do not confer administrator access.

```mermaid
flowchart TD
    B[Student browser] --> A[Same-origin authenticated Python API]
    C[Administrator browser] --> A
    A --> D[(SQLite)]
    B --> W[Session watermark background]
    B --> G[Local landmark and identity inference]
    G --> M[Typed monitoring metadata]
    M --> A
    C --> F[Experimental image investigation]
    F --> A
    A --> R[Candidate match or explicit rejection]
```

Password storage uses PBKDF2-HMAC-SHA256 with random salts and 600,000 iterations. Successful legacy logins upgrade the old hash without deleting accounts. Authentication tokens are random; their hashes and expiration times are stored in SQLite. Browser sessions use an HttpOnly, SameSite cookie, and logout/password change revoke server records. The local service allowlists web assets and blocks database, source, backup and research-data downloads through GET and HEAD.

These controls address the audited failures. They are not a complete production security certification. Internet deployment, HTTPS, credential rotation, operational monitoring and a broader security review remain required.

## IV. Assessment and Monitoring Workflow

An administrator creates an active assessment. Question choices and answer keys are stored separately from student-facing responses. The backend computes total marks from question count and per-question marks. Once an attempt exists, questions and marking cannot be changed; a new version must be created instead.

A student can register without biometrics. Optional enrollment requires a separate consent control and a genuinely extracted descriptor. A failed model load or face detection does not synthesize a descriptor. The browser obtains a server-issued examination session and deadline, resumes saved answers when appropriate, and autosaves selected answers.

Submission is evaluated on the server. An unowned or nonexistent session is rejected, and repeated or concurrent submissions cannot create a second result. After the deadline, only answers saved before expiry are considered. The result page retrieves the authenticated stored result and does not accept marks from URL parameters. If a browser disappears, a later request is still needed to finalize the saved result; no background finalization worker is implemented.

Tab changes, face absence, multiple faces and identity/liveness alerts are typed metadata for review. The initial evaluation disabled warning-based submission. A later user-requested trial policy now ends an attempt on its third counted violation; its faster thresholds have not been validated on participants. This policy outcome requires human review and is not a misconduct verdict. Timer-based submission remains active. Camera denial leaves assessment functionality available with a visible unavailable-module message.

## V. Research Modules

### A. Tiled watermark baseline

The baseline creates a 64-bit deterministic identity from student ID, exam ID and a server-recorded hour. JavaScript uses FNV-1a and djb2-style 32-bit mixing, with matching UTF-16 code-unit semantics in Python. The two words seed a linear congruential generator that produces a 64×64 texture. Payload bits select a small green-channel offset. The browser applies the tile as a repeating background at approximately 3% opacity.

The implementation is best described as session-recorded texture matching. Its identity tuple is not a cryptographically signed payload, and attempts by the same student on the same exam within an hour can share the pattern. The platform currently prevents a second submitted attempt for the same student and exam. Multi-attempt support would require adding a unique, authenticated session payload.

A rendering error in the initial code compressed a full-size background into a 64-pixel tile. The corrected path renders a true 64×64 tile without that rescaling. JavaScript/Python tests compare the entire RGBA tile, including a non-ASCII identifier.

The decoder high-pass filters an original-scale image, averages its 64-pixel blocks and compares candidate textures using circular normalized cross-correlation. A peak threshold of 0.30 and runner-up margin of 0.05 are experimental settings. They are not independently calibrated probabilities. A candidate is returned only when both pass. The administrator API searches at most the latest 200 recorded sessions.

No BCH code, recovered payload-bit decoder or validated arbitrary-scale geometric synchronization is implemented. Bit error rate is therefore not reported. Correlation is not converted into a confidence percentage or a misconduct verdict.

### B. Landmark-based attention signals

MediaPipe FaceMesh supplies face landmarks and up to two detected faces. The module uses geometric approximations for yaw and pitch and computes eye-aspect-ratio signals. The current implementation is not a full Perspective-n-Point solver. No physical-angle accuracy has been established.

The research rules include a nominal yaw threshold of 25 degrees; the original evaluation used a three-second grace and five-second absence rule, while the later trial configuration uses a 1.25-second grace and two-second absence rule, and a multiple-face signal. Approximate angles require per-user calibration and comparison against reference pose measurements. Normal reading, camera placement, glasses and posture may produce alerts. The rule-engine tests verify configured absence/gaze timing under synthetic inputs; it does not measure model precision or recall.

### C. Identity and basic liveness

The face-api.js pipeline loads face detection, landmark and recognition weights, extracts a 128-dimensional descriptor and compares it with the current user's consented reference. Raw descriptors are excluded from general profile/admin responses and are retrieved only through the authenticated self endpoint. Live-template deletion is available from the profile.

The liveness heuristic examines eye-aspect-ratio and bounding-box variation. It cannot establish reliable replay resistance: a genuine still user can trigger a warning and a moving replay may pass. The synthetic test checks insufficient-data behaviour and a static signal, not human spoof-detection accuracy. Templates are stored without application-level encryption; device protection, retention and backup deletion must be addressed before a participant study.

## VI. Experimental Setup

The synthetic study uses seed 42, Python 3.9.6, NumPy 2.0.2 and OpenCV 4.14.0. The generator creates 640×384 examination-card images with fixed content and 50 synthetic identities. The same versioned tile algorithm supplies the encoder, candidate references and dataset. A browser workflow separately verifies recovery from a crop rendered by the actual page.

The degraded grid is 50 identities × three perspective settings (0, 15 and 30 degrees) × three blur-distance labels (30, 60 and 100 cm) × two lighting proxies, yielding 900 samples. All degraded images also include Gaussian noise and a JPEG-quality-75 encode/decode step. Distance labels choose blur kernels rather than a physical camera model. Lighting labels choose intensity/glare transformations rather than measured lux.

Additional controls comprise 50 clean encoded images and 50 degraded unwatermarked images. Thus the total evaluated image count is 1,000, while the planned degradation grid contains 900. Identity records are synthetic and contain no participant biometrics. All observations, candidate definitions, quality measurements and summary settings are saved locally.

The fixed content, image dimensions and threshold selection limit generalization. There is no independent participant test set, threshold calibration set or physical camera experiment in the present results.

## VII. Evaluation Metrics and Results

Attribution is correct when an accepted candidate equals the known synthetic source. Rejections and incorrect accepted identities are reported separately. Negative-control acceptance is reported by count; it is not a population-level false-match probability.

**Table I. Measured synthetic watermark outcomes**

| Condition | Images | Correct attributions | Incorrect attributions | Rejected |
|---|---:|---:|---:|---:|
| Clean encoded controls | 50 | 50 | 0 | 0 |
| Degraded encoded grid | 900 | 0 | 0 | 900 |
| Unwatermarked negative controls | 50 | 0 | 0 | 50 |

Clean-image distortion is measured before degradation. PSNR uses mean squared RGB-channel error; SSIM is calculated on grayscale luminance with an 11×11 Gaussian window and conventional constants. Mean PSNR is 36.449 dB and mean SSIM is 0.917925. These image-quality metrics do not establish perceptual invisibility in a human study.

The mean measured decoder duration across these 1,000 synthetic observations was approximately 11.93 ms on the execution host. It excludes browser inference, user interaction and network delivery. It must not be reported as browser FPS. Hardware and cross-device profiling remain incomplete.

![Measured synthetic watermark outcomes](experiment_results/watermark-v1/watermark_outcomes.png)

Thirty-one backend regression tests passed, including authentication, role checks, account/resource isolation, ownership, autosave/deadline enforcement and concurrent submission. Six research tests passed for cross-language parity, clean/negative matching, translation/ambiguity handling, synthetic rule timing, liveness logic and metric arithmetic. An automated browser scenario passed administrator test creation, camera-free registration, assessment with camera denied, server grading, result/profile loading and genuine original-scale crop matching. These are verification results, not biometric accuracy measurements.

**Table II. Participant-dependent evaluation status**

| Measure | Status |
|---|---|
| Gaze precision, recall and F1 | Not measured |
| Face verification accuracy, FAR and FRR | Not measured |
| Photo/replay attack detection | Not measured |
| Browser inference FPS and CPU | Not measured |
| Physical screen-camera attribution | Not measured |
| Payload BER / BCH recovery | Not implemented |

## VIII. Discussion and Required Project Changes

The principal empirical finding is the difference between clean and degraded recovery. The high-frequency texture survives the clean digital channel but fails every evaluated distorted sample at the fixed acceptance settings. It is unsuitable as the current project's camera-leak attribution solution.

The next watermark version should investigate a spatially synchronized lower-frequency or transform-domain signal, explicit calibration patterns and an authenticated session payload with error correction. The components should be tested incrementally: resizing alone, compression alone, blur alone, perspective alone and their combinations. Thresholds must be selected on a separate calibration set and assessed against larger and more varied negative controls. Lowering thresholds on the existing final grid would not demonstrate robustness.

Gaze should remain advisory while pose calibration and reading-related false alerts are measured. Liveness should be described as basic screening unless print/replay studies support stronger claims. The system should retain human review rather than converting alerts into automatic accusations. The extension now supplies offline model packaging and explicit retention-preview tooling. Actual retention periods, at-rest protection and deployment hardening still require owner decisions before real examinations.

## IX. Limitations and Future Work

The dataset uses one synthetic scene and simulated transformations. A clean crop is not a camera photograph. The same candidate family supplies all matching references, and negative controls are limited. The watermark is removable and reproducible by a client with access to the page. Browser-side monitoring can be tampered with and does not establish that an external device is absent.

No public benchmark or consented participant data were evaluated. Accuracy values from the old draft—including 96.8% attribution, 88.4% gaze precision, physical pose errors and multi-device FPS tables—are withdrawn because no corresponding observations were available. The present draft must not be presented as a completed biometric-validation study.

Future work should first repair watermark channel robustness, then collect consented physical captures and participant trials under the collection guide. Final paper claims must be regenerated from the saved measurements rather than target values.

## X. Local Visible-Device Monitoring

The revised prototype uses the pretrained TensorFlow.js COCO-SSD lite MobileNet v2 detector [5] on the same browser-local video stream as facial-landmark monitoring. Its supported prohibited-device labels are cell phone, laptop, TV and remote. A score threshold of 0.65 and 1.25-second sustained-observation period precede a counted event. Persistent evidence can repeat no more often than once per five seconds, with at most one device event per inference frame. The score is a model output, not a calibrated probability. Transient/low-score observations and model-load failures do not count. Camera bodies/tablets are not supported classes. Browser checks demonstrate loading and blank-frame execution, not participant detection accuracy.

Device events, head/presence alerts and tab changes share a three-strike trial policy that atomically grades saved answers and ends the attempt. Event-specific source labels and numeric evidence are retained for review. Automatic policy termination is not a misconduct finding. False-positive rates, ordinary-equipment confusion and wrongful terminations remain unmeasured. Assets are locally bundled with pinned versions and hash/source records; webcam frames are not sent to external inference services.

## XI. Current Invisible-Only Interface

The visible QR alternative was withdrawn at the user's request. The current question card has no QR, identity label, repeated text overlay or assistance banner. Its only marking is the low-opacity tiled texture described in Section IV. The image investigator runs the texture matcher only. Earlier QR observations remain historical experiments and cannot support any claim about the current invisible-only workflow. Human perceptual invisibility and physical-camera robustness are not validated.

## XII. Conclusion

The project now supports a tested local assessment workflow and an honest research baseline. Its synthetic experiments show clean watermark recovery and complete failure under the evaluated degraded conditions. The result identifies a concrete technical change required before the intended camera-leak use case is defensible. Face/gaze reliability, presentation-attack resistance and real-camera performance remain open experimental work.

The revised software additionally supplies local device monitoring, invisible-texture screenshot matching, deadline finalization without a browser and retention-preview tools. Their implementation does not close the consented participant, physical-camera, calibration or deployment evaluations. Final supervisor review and authorship/typesetting remain required.

## References

[1] M. Tancik, B. Mildenhall, and R. Ng, “StegaStamp: Invisible Hyperlinks in Physical Photographs,” in *Proc. IEEE/CVF CVPR*, 2020. [Publisher paper page](https://openaccess.thecvf.com/content_CVPR_2020/html/Tancik_StegaStamp_Invisible_Hyperlinks_in_Physical_Photographs_CVPR_2020_paper.html).

[2] C. Lugaresi et al., “MediaPipe: A Framework for Building Perception Pipelines,” *arXiv:1906.08172*, 2019. [Author manuscript](https://arxiv.org/abs/1906.08172).

[3] F. Schroff, D. Kalenichenko, and J. Philbin, “FaceNet: A Unified Embedding for Face Recognition and Clustering,” in *Proc. IEEE CVPR*, 2015, pp. 815–823. [Publisher paper page](https://www.cv-foundation.org/openaccess/content_cvpr_2015/html/Schroff_FaceNet_A_Unified_2015_CVPR_paper.html).

[4] V. Mühler, “face-api.js,” source code and model-loading documentation, version 0.22.2. [Maintainer repository](https://github.com/justadudewhohacks/face-api.js). Accessed 22 November 2026.

## Interface revision

The earlier visible screenshot notice and all visible session markings have been removed. A watermark with no readable instruction cannot communicate an active-exam refusal request to an external assistant, and cannot force refusal.

[5] TensorFlow.js maintainers, “COCO-SSD object detection model,” source and supported-class documentation. [Official repository](https://github.com/tensorflow/tfjs-models/tree/master/coco-ssd). Installed version 2.2.3; accessed 22 November 2026.
