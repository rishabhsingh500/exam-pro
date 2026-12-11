/**
 * @fileoverview GazeMonitor — Real-Time Gaze & Head Pose Monitoring Module
 * @module GazeMonitor
 *
 * ExamPro AKG — Module 2: Real-Time Attention Integrity
 *
 * Uses MediaPipe FaceMesh (loaded from CDN) to continuously track student
 * gaze direction and head pose during an online examination session. Fires
 * warning and violation callbacks that the host application uses to flag
 * academic-integrity events.
 *
 * Required CDN scripts (add before this file):
 *   <script src="https://cdn.jsdelivr.net/npm/@mediapipe/camera_utils/camera_utils.js"></script>
 *   <script src="https://cdn.jsdelivr.net/npm/@mediapipe/face_mesh/face_mesh.js"></script>
 *
 * @author ExamPro AKG Research Team
 * @version 1.0.0
 * @license MIT
 *
 * @citation
 *   Lugaresi, C. et al. (2019). MediaPipe: A Framework for Building Perception Pipelines.
 *   arXiv:1906.08172. https://arxiv.org/abs/1906.08172
 *
 *   Kartynnik, Y. et al. (2019). Real-time Facial Surface Geometry from Monocular
 *   Video on Mobile GPUs. arXiv:1907.06724.
 *
 *   Soukupová, T. & Čech, J. (2016). Real-Time Eye Blink Detection using Facial
 *   Landmarks. CVWW 2016.
 */

(function (global) {
  "use strict";

  // ─────────────────────────────────────────────────────────────────────────────
  // CONSTANTS & CONFIGURATION
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * MediaPipe FaceMesh landmark indices used for head-pose estimation.
   * These six points form the classic "6-point PnP" head-pose subset.
   * @see https://github.com/google/mediapipe/blob/master/mediapipe/modules/face_geometry/data/canonical_face_model.obj
   */
  const POSE_LANDMARK_INDICES = {
    NOSE_TIP:    1,
    CHIN:        199,
    LEFT_EYE:    33,   // outer corner
    RIGHT_EYE:   263,  // outer corner
    LEFT_MOUTH:  61,
    RIGHT_MOUTH: 291,
  };

  /**
   * Approximate 3-D face model coordinates (in millimetres) for the six
   * canonical landmarks above, relative to the nose tip at the origin.
   * Derived from the standard anthropometric face model used in head-pose
   * estimation literature (Mahendran & Vidal, 2018).
   *
   * Layout: [X, Y, Z]  (X = right, Y = up, Z = out of screen)
   * @type {number[][]}
   */
  const MODEL_3D_POINTS = [
    [   0,     0,    0],   // Nose tip      (origin)
    [   0,  -330,  -65],   // Chin
    [-225,  -170, -135],   // Left eye outer
    [ 225,  -170, -135],   // Right eye outer
    [-150,  -150, -125],   // Left mouth corner
    [ 150,  -150, -125],   // Right mouth corner
  ];

  /**
   * Eye landmark indices for Eye Aspect Ratio (EAR) computation.
   * Following Soukupová & Čech (2016):
   *   EAR = (‖P2−P6‖ + ‖P3−P5‖) / (2·‖P1−P4‖)
   * where P1..P6 are ordered clockwise starting from the outer corner.
   */
  const EAR_LEFT_INDICES  = [33, 160, 158, 133, 153, 144];
  const EAR_RIGHT_INDICES = [362, 385, 387, 263, 373, 380];

  /** EAR below this value indicates eyes closed / heavily averted. */
  const EAR_CLOSED_THRESHOLD = 0.20;

  /** Sustained EAR closure trigger (seconds). */
  const EAR_CLOSED_DURATION_S = 3.0;

  /** No-face timeout before warning is raised (seconds). */
  const NO_FACE_TIMEOUT_S = 5.0;

  /** Maximum warnings before an automatic violation is raised. */
  const MAX_WARNINGS_BEFORE_VIOLATION = 3;

  // ─────────────────────────────────────────────────────────────────────────────
  // INTERNAL STATE
  // ─────────────────────────────────────────────────────────────────────────────

  /** @type {HTMLVideoElement|null} Student's webcam video element. */
  let _video = null;

  /** @type {object} Merged options object (user + defaults). */
  let _opts = {};

  /** @type {any} MediaPipe FaceMesh instance. */
  let _faceMesh = null;

  /** @type {any} MediaPipe Camera utility instance. */
  let _camera = null;

  /** @type {boolean} Whether monitoring is currently active. */
  let _running = false;

  /** @type {number|null} requestAnimationFrame handle when not using Camera util. */
  let _rafHandle = null;

  // --- Session statistics ---
  /** @type {number} Total warnings issued this session. */
  let _warningCount = 0;

  /** @type {number} Total violations issued this session. */
  let _violationCount = 0;

  /** @type {number[]} Running list of gaze deviation angles (degrees) per frame. */
  let _gazeDeviations = [];

  /** @type {number} Unix ms timestamp when monitoring started. */
  let _sessionStart = 0;

  /** @type {Array<{type:string, ts:number, detail:any}>} Full event log. */
  let _eventLog = [];

  // --- Alert state machine ---
  /** @type {number|null} Timestamp (ms) when the current gaze-away episode began. */
  let _gazeAwayStart = null;
  let _gazeAwayType = null;

  /** @type {number|null} Timestamp (ms) when the face first disappeared. */
  let _noFaceStart = null;

  /** @type {number|null} Timestamp (ms) when eyes first closed/averted. */
  let _earClosedStart = null;

  /** @type {boolean} Whether the last frame had an active gaze violation period. */
  let _inGazeEpisode = false;

  /** @type {Set<string>} Tracks which violation types have been reported (to avoid spam). */
  let _reportedViolations = new Set();

  // --- Overlay DOM refs ---
  /** @type {HTMLElement|null} Floating overlay container. */
  let _overlay = null;

  /** @type {HTMLCanvasElement|null} Thumbnail canvas inside overlay. */
  let _thumbCanvas = null;

  /** @type {CanvasRenderingContext2D|null} 2-D context for thumbnail. */
  let _thumbCtx = null;

  /** @type {HTMLElement|null} Status dot inside overlay. */
  let _statusDot = null;

  /** @type {HTMLElement|null} Warning badge inside overlay. */
  let _warnBadge = null;

  /** @type {string} Current status: 'ok' | 'warning' | 'violation'. */
  let _currentStatus = "ok";

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 1 — MediaPipe FaceMesh Setup
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Initialises the MediaPipe FaceMesh pipeline.
   *
   * FaceMesh runs a two-stage ML pipeline:
   *   (a) A lightweight face-detector that returns bounding boxes.
   *   (b) A regression network that returns 468 3-D landmark coordinates
   *       normalised to [0,1] in image space. When `refineLandmarks` is true,
   *       an additional iris-landmark model runs to refine eye-region points.
   *
   * We set maxNumFaces = 2 so the pipeline can signal "multiple persons" if
   * it detects more than one face set.
   *
   * @returns {Promise<void>}
   * @private
   */
  async function _initFaceMesh() {
    // ── STEP 1a: Instantiate FaceMesh, pointing its WASM/model files to the CDN.
    _faceMesh = new FaceMesh({
      locateFile: (f) =>
        `assets/face_mesh/${f}`,
    });

    // ── STEP 1b: Configure the FaceMesh pipeline options.
    _faceMesh.setOptions({
      maxNumFaces: 2,              // detect up to 2 faces → multi-person check
      refineLandmarks: true,       // enable iris-landmark refinement
      minDetectionConfidence: 0.5, // face detector confidence gate
      minTrackingConfidence: 0.5,  // tracker confidence gate (inter-frame)
    });

    // ── STEP 1c: Register our per-frame results callback.
    _faceMesh.onResults(_onFaceMeshResults);

    _log("FaceMesh pipeline initialised.");
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 2 — Head Pose Estimation (Simplified Browser PnP)
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Estimates head yaw and pitch from MediaPipe landmarks using a simplified
   * browser-compatible substitute for OpenCV's `solvePnP`.
   *
   * ### Why not OpenCV?
   * Full PnP (Perspective-n-Point) requires a linear algebra solver (SVD or
   * Levenberg–Marquardt) that is only readily available in native OpenCV.  In
   * the browser we approximate the rotation angles geometrically:
   *
   * **Yaw (left/right rotation):**
   * Under a frontal-camera projection, the nose tip always lies approximately
   * at the horizontal midpoint of the left-eye–right-eye segment when the
   * student faces straight ahead.  Any horizontal displacement from that
   * midpoint encodes the yaw angle.  We normalise the displacement by the
   * inter-ocular distance (IOD) and scale to degrees.
   *
   *   yaw ≈ atan2(noseX − midEyeX, IOD / 2) × (180/π)
   *
   * **Pitch (up/down rotation):**
   * The nose tip lies above the mouth-centre segment when the student faces
   * forward.  Vertical displacement from the expected relative position
   * (derived from the 3-D model ratio) encodes pitch.
   *
   *   pitch ≈ atan2(mouthMidY − noseY − expectedRatio·faceH, faceH) × (180/π)
   *
   * These geometric estimates are uncalibrated; angular accuracy must be measured
   * before interpreting degree thresholds as physical head angles.
   *
   * @param {Array<{x:number, y:number, z:number}>} landmarks  - Normalised MediaPipe landmarks.
   * @param {number} imgW  - Image width in pixels (for de-normalisation).
   * @param {number} imgH  - Image height in pixels (for de-normalisation).
   * @returns {{ yawDeg: number, pitchDeg: number }}
   */
  function _estimateHeadPose(landmarks, imgW, imgH) {
    // ── STEP 2a: Extract the six canonical image-space (2-D) point coordinates.
    const lm = landmarks;

    // De-normalise: MediaPipe returns [0,1] floats; multiply by image dimensions.
    const pt = (idx) => ({
      x: lm[idx].x * imgW,
      y: lm[idx].y * imgH,
    });

    const noseTip   = pt(POSE_LANDMARK_INDICES.NOSE_TIP);
    const chin      = pt(POSE_LANDMARK_INDICES.CHIN);
    const leftEye   = pt(POSE_LANDMARK_INDICES.LEFT_EYE);
    const rightEye  = pt(POSE_LANDMARK_INDICES.RIGHT_EYE);
    const leftMouth = pt(POSE_LANDMARK_INDICES.LEFT_MOUTH);
    const rightMouth= pt(POSE_LANDMARK_INDICES.RIGHT_MOUTH);

    // ── STEP 2b: Compute inter-ocular distance (IOD) as scale reference.
    const iod = Math.hypot(rightEye.x - leftEye.x, rightEye.y - leftEye.y);
    if (iod < 1e-6) return { yawDeg: 0, pitchDeg: 0 }; // degenerate frame

    // ── STEP 2c: Estimate YAW.
    // Midpoint between eyes (should coincide with nose tip X when yaw=0°).
    const midEyeX = (leftEye.x + rightEye.x) / 2;
    const midEyeY = (leftEye.y + rightEye.y) / 2;
    const dxNose  = noseTip.x - midEyeX; // positive → nose right of midline → yaw left
    // Normalise by half-IOD, then convert to degrees via arctan.
    const yawRad  = Math.atan2(dxNose, iod / 2);
    const yawDeg  = yawRad * (180 / Math.PI);

    // ── STEP 2d: Estimate PITCH.
    // Vertical extent of the face (eye midpoint to chin) used as scale reference.
    const faceH = Math.abs(chin.y - midEyeY);
    if (faceH < 1e-6) return { yawDeg, pitchDeg: 0 };

    // Mouth centre Y.
    const mouthMidY = (leftMouth.y + rightMouth.y) / 2;

    // Expected ratio of nose-below-eyes to total face height from the 3-D model:
    //   noseTip is at Y=0, eyes at Y=-170, chin at Y=-330 (model coords).
    //   nose-to-eyes / eyes-to-chin ≈ 170 / (330-170) = ~0.52 of lower face.
    // In image space (Y grows downward) nose should be ~0.52 of eye-to-mouth.
    const eyeToMouth = Math.abs(mouthMidY - midEyeY);
    const expectedNoseY = midEyeY + 0.52 * eyeToMouth;
    const dyNose = noseTip.y - expectedNoseY; // positive = nose lower than expected → pitched down
    const pitchRad = Math.atan2(dyNose, faceH);
    const pitchDeg = pitchRad * (180 / Math.PI);

    return { yawDeg, pitchDeg };
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 3 — Eye Aspect Ratio (EAR) Computation
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Computes the Eye Aspect Ratio (EAR) for one eye.
   *
   * ### Formula (Soukupová & Čech, 2016):
   *   EAR = (‖P2−P6‖ + ‖P3−P5‖) / (2·‖P1−P4‖)
   *
   * where P1..P6 are six eyelid landmarks ordered clockwise from the outer
   * corner:
   *   P1 = outer corner, P2 = upper-outer, P3 = upper-inner,
   *   P4 = inner corner, P5 = lower-inner, P6 = lower-outer.
   *
   * EAR ≈ 0.3 for open eyes, drops sharply below 0.2 on blink/closure.
   *
   * @param {Array<{x:number, y:number}>} landmarks  - Flat landmark array.
   * @param {number[]} indices  - Six landmark indices [P1..P6].
   * @param {number} imgW  - Image width for de-normalisation.
   * @param {number} imgH  - Image height for de-normalisation.
   * @returns {number} EAR value (dimensionless).
   */
  function _computeEAR(landmarks, indices, imgW, imgH) {
    // De-normalise and extract the six eyelid points.
    const pts = indices.map((i) => ({
      x: landmarks[i].x * imgW,
      y: landmarks[i].y * imgH,
    }));

    const p1 = pts[0]; // outer corner
    const p2 = pts[1]; // upper-outer
    const p3 = pts[2]; // upper-inner
    const p4 = pts[3]; // inner corner
    const p5 = pts[4]; // lower-inner
    const p6 = pts[5]; // lower-outer

    const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

    const vertical1 = dist(p2, p6); // ‖P2−P6‖
    const vertical2 = dist(p3, p5); // ‖P3−P5‖
    const horizontal = dist(p1, p4); // ‖P1−P4‖

    if (horizontal < 1e-6) return 0;
    return (vertical1 + vertical2) / (2 * horizontal);
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 4 — Multiple-Face Detection (handled inside _onFaceMeshResults)
  // ─────────────────────────────────────────────────────────────────────────────

  // Handled inline when FaceMesh returns more than one `multiFaceLandmarks` entry.

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 5 — Alert Logic with Grace Period
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Core per-frame alert logic.
   *
   * Decision pipeline (evaluated every processed frame):
   *
   * 1. **Multiple persons** — if FaceMesh returns ≥2 landmark sets,
   *    immediately fire `onViolation('multiple_persons')`.
   *
   * 2. **Face absent** — if FaceMesh returns 0 landmark sets, start (or
   *    continue) a no-face timer.  After `NO_FACE_TIMEOUT_S` seconds,
   *    fire `onWarning('face_absent', count++)`.
   *
   * 3. **Gaze/pose deviation** — for the primary detected face:
   *    a. Compute yaw & pitch from head-pose estimation.
   *    b. Compute EAR for both eyes.
   *    c. If |yaw| > gazeThresholdDeg OR |pitch| > pitchThresholdDeg
   *       OR avgEAR < EAR_CLOSED_THRESHOLD:
   *         → start (or continue) gaze-away timer.
   *         → after `graceSeconds` → fire `onWarning('gaze_away', count++)`.
   *       Else: reset gaze-away timer.
   *
   * 4. **Too many warnings** — if warningCount ≥ MAX_WARNINGS_BEFORE_VIOLATION,
   *    fire `onViolation('too_many_warnings')` once per session.
   *
   * @param {object} results  - MediaPipe FaceMesh results object.
   * @private
   */
  function _processAlerts(results) {
    const now = Date.now();
    const faceCount = results.multiFaceLandmarks
      ? results.multiFaceLandmarks.length
      : 0;

    const imgW = results.image ? results.image.width  : (_video ? _video.videoWidth  : 640);
    const imgH = results.image ? results.image.height : (_video ? _video.videoHeight : 480);

    // ── STEP 4: Multiple-person detection.
    if (faceCount > 1) {
      _fireViolation("multiple_persons", {face_count:faceCount});
      // One scene must not create a simultaneous multiple-face and gaze strike.
      _gazeAwayStart = null;
      _noFaceStart = null;
      return;
    }

    // ── STEP 5a: No-face detection.
    if (faceCount === 0) {
      if (_noFaceStart === null) _noFaceStart = now;
      const absentS = (now - _noFaceStart) / 1000;
      if (absentS >= (_opts.faceAbsenceSeconds ?? 2)) {
        _fireWarning("face_absent", {face_count:0,observed_seconds:absentS,threshold_seconds:_opts.faceAbsenceSeconds ?? 2});
        _noFaceStart = now; // reset timer so warning re-fires after each timeout
      }
      // Reset gaze timer (can't track gaze without a face).
      _gazeAwayStart  = null;
      _earClosedStart = null;
      _inGazeEpisode  = false;
      _setStatus("warning");
      return;
    }

    // Face found — reset absent timer.
    _noFaceStart = null;

    // ── STEP 5b: Extract primary face landmarks.
    const landmarks = results.multiFaceLandmarks[0];

    // ── STEP 2 (applied): Estimate head pose.
    const { yawDeg, pitchDeg } = _estimateHeadPose(landmarks, imgW, imgH);

    // ── STEP 3 (applied): Compute EAR for both eyes.
    const earLeft  = _computeEAR(landmarks, EAR_LEFT_INDICES,  imgW, imgH);
    const earRight = _computeEAR(landmarks, EAR_RIGHT_INDICES, imgW, imgH);
    const avgEAR   = (earLeft + earRight) / 2;

    // ── STEP 6a: Track running gaze deviation for statistics.
    const gazeDeviationDeg = Math.sqrt(yawDeg * yawDeg + pitchDeg * pitchDeg);
    _gazeDeviations.push(gazeDeviationDeg);
    if (_gazeDeviations.length > 1800) _gazeDeviations.shift(); // cap at ~1 min of frames

    // ── STEP 5c: Determine if gaze is currently deviated.
    const gazeDeviated =
      Math.abs(yawDeg)   > (_opts.gazeThresholdDeg  || 25) ||
      Math.abs(pitchDeg) > (_opts.pitchThresholdDeg || 20);

    if (gazeDeviated) {
      const eventType = Math.abs(yawDeg)/(_opts.gazeThresholdDeg || 25) >= Math.abs(pitchDeg)/(_opts.pitchThresholdDeg || 20) ? 'head_turn' : 'head_tilt';
      if (_gazeAwayStart === null || _gazeAwayType !== eventType) _gazeAwayStart = now;
      _gazeAwayType = eventType;
      const awayS = (now - _gazeAwayStart) / 1000;
      if (awayS >= (_opts.graceSeconds ?? 1.25)) {
        _fireWarning(eventType, {yaw_deg:yawDeg,pitch_deg:pitchDeg,face_count:faceCount,observed_seconds:awayS,threshold_seconds:_opts.graceSeconds ?? 1.25});
        _gazeAwayStart = now; // reset so repeated warnings fire if student stays away
        _inGazeEpisode = true;
      }
      _setStatus("warning");
    } else {
      // Student returned to normal gaze — reset deviation timer.
      _gazeAwayStart = null;
      _inGazeEpisode = false;
      _setStatus("ok");
    }
    if (faceCount === 1) _reportedViolations.delete('multiple_persons');

    // ── STEP 5d: Too-many-warnings escalation.
    if (
      _warningCount >= MAX_WARNINGS_BEFORE_VIOLATION &&
      !_reportedViolations.has("too_many_warnings")
    ) {
      _fireViolation("too_many_warnings");
    }

    // Update overlay thumbnail.
    _drawThumbnail();
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // EVENT HELPERS
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Fires a warning callback and increments the warning counter.
   *
   * Warnings represent transient policy breaches (gaze away, face absent)
   * that may resolve without further action.  Three consecutive warnings
   * auto-escalate to a violation.
   *
   * @param {string} type  - Warning type key (e.g. 'gaze_away', 'face_absent').
   * @private
   */
  function _fireWarning(type, metrics = {}) {
    _warningCount++;
    const entry = { type, ts: Date.now(), kind: "warning", count: _warningCount, source:'mediapipe_face_mesh', metrics };
    _eventLog.push(entry);
    _setStatus("warning");
    _updateWarnBadge();
    _log(`⚠ WARNING [${type}] #${_warningCount}`);
    if (typeof _opts.onWarning === "function") {
      try { _opts.onWarning(type, _warningCount, metrics); } catch (e) { /* caller error */ }
    }
  }

  /**
   * Fires a violation callback (once per violation type).
   *
   * Violations are severe events (multiple persons detected, too many warnings)
   * that the exam platform should log immediately and may use to pause the exam.
   *
   * @param {string} type  - Violation type key.
   * @private
   */
  function _fireViolation(type, metrics = {}) {
    if (_reportedViolations.has(type)) return; // de-duplicate
    _reportedViolations.add(type);
    _violationCount++;
    const entry = { type, ts: Date.now(), kind: "violation", source:'mediapipe_face_mesh', metrics };
    _eventLog.push(entry);
    _setStatus("violation");
    _log(`🚨 VIOLATION [${type}]`);
    if (typeof _opts.onViolation === "function") {
      try { _opts.onViolation(type, metrics); } catch (e) { /* caller error */ }
    }
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 1 — FaceMesh Results Callback
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Invoked by MediaPipe FaceMesh for every processed video frame.
   *
   * @param {object} results  - FaceMesh results containing `multiFaceLandmarks`
   *   and `image` (the input ImageBitmap/HTMLVideoElement frame).
   * @private
   */
  function _onFaceMeshResults(results) {
    if (!_running) return;
    _processAlerts(results);
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // STEP 6 — Statistics Tracking
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Returns a snapshot of session statistics.
   *
   * @returns {{
   *   warnings: number,
   *   violations: number,
   *   avgGazeDeviation: number,
   *   sessionDuration: number,
   *   eventLog: Array
   * }}
   */
  function _getStats() {
    const duration = _sessionStart ? (Date.now() - _sessionStart) / 1000 : 0;
    const avgDev   = _gazeDeviations.length
      ? _gazeDeviations.reduce((a, b) => a + b, 0) / _gazeDeviations.length
      : 0;
    return {
      warnings:          _warningCount,
      violations:        _violationCount,
      avgGazeDeviation:  parseFloat(avgDev.toFixed(2)),   // degrees
      sessionDuration:   parseFloat(duration.toFixed(1)), // seconds
      eventLog:          _eventLog.slice(),
    };
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // VISUAL OVERLAY — Floating Status Widget
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Creates and injects the floating overlay widget into the document body.
   *
   * The overlay is a 160×120 px panel fixed to the top-right corner of the
   * viewport.  It contains:
   *   • A live thumbnail canvas mirror of the webcam feed.
   *   • A coloured status dot (green / yellow / red).
   *   • A warning-count badge.
   *   • A collapse toggle button (reduces to 24×24 dot-only mode).
   *
   * @private
   */
  function _createOverlay() {
    if (_overlay) return; // already created

    _overlay = document.createElement("div");
    _overlay.id = "gaze-monitor-overlay";
    Object.assign(_overlay.style, {
      position:     "fixed",
      top:          "12px",
      right:        "12px",
      width:        "160px",
      height:       "auto",
      background:   "rgba(10,10,10,0.82)",
      border:       "2px solid rgba(255,255,255,0.15)",
      borderRadius: "10px",
      boxShadow:    "0 4px 16px rgba(0,0,0,0.5)",
      zIndex:       "2147483647",
      overflow:     "hidden",
      fontFamily:   "system-ui, sans-serif",
      transition:   "all 0.25s ease",
      userSelect:   "none",
    });

    // ── Thumbnail canvas.
    _thumbCanvas = document.createElement("canvas");
    _thumbCanvas.width  = 156;
    _thumbCanvas.height = 117; // 4:3
    Object.assign(_thumbCanvas.style, {
      display:     "block",
      width:       "156px",
      height:      "auto",
      borderRadius:"8px 8px 0 0",
    });
    _thumbCtx = _thumbCanvas.getContext("2d");
    _overlay.appendChild(_thumbCanvas);

    // ── Status bar (bottom strip).
    const bar = document.createElement("div");
    Object.assign(bar.style, {
      display:        "flex",
      alignItems:     "center",
      justifyContent: "space-between",
      padding:        "4px 8px",
      background:     "rgba(0,0,0,0.6)",
    });

    // Status dot.
    _statusDot = document.createElement("span");
    Object.assign(_statusDot.style, {
      display:      "inline-block",
      width:        "12px",
      height:       "12px",
      borderRadius: "50%",
      background:   "#22c55e",
      boxShadow:    "0 0 6px #22c55e",
      transition:   "background 0.3s, box-shadow 0.3s",
      flexShrink:   "0",
    });
    bar.appendChild(_statusDot);

    // Label.
    const label = document.createElement("span");
    label.textContent = "Gaze Monitor";
    Object.assign(label.style, {
      color:     "rgba(255,255,255,0.7)",
      fontSize:  "9px",
      flexGrow:  "1",
      textAlign: "center",
    });
    bar.appendChild(label);

    // Warning badge.
    _warnBadge = document.createElement("span");
    _warnBadge.textContent = "0";
    Object.assign(_warnBadge.style, {
      background:   "#eab308",
      color:        "#000",
      fontSize:     "9px",
      fontWeight:   "700",
      borderRadius: "8px",
      padding:      "1px 5px",
      minWidth:     "16px",
      textAlign:    "center",
    });
    bar.appendChild(_warnBadge);

    // Collapse toggle button.
    const toggle = document.createElement("button");
    toggle.textContent = "−";
    Object.assign(toggle.style, {
      background:   "transparent",
      border:       "none",
      color:        "rgba(255,255,255,0.6)",
      fontSize:     "14px",
      cursor:       "pointer",
      padding:      "0 0 0 6px",
      lineHeight:   "1",
    });
    let collapsed = false;
    toggle.addEventListener("click", () => {
      collapsed = !collapsed;
      _thumbCanvas.style.display  = collapsed ? "none" : "block";
      label.style.display         = collapsed ? "none" : "inline";
      _warnBadge.style.display    = collapsed ? "none" : "inline";
      toggle.textContent          = collapsed ? "+" : "−";
      _overlay.style.width        = collapsed ? "28px" : "160px";
      bar.style.padding           = collapsed ? "4px" : "4px 8px";
    });
    bar.appendChild(toggle);

    _overlay.appendChild(bar);
    document.body.appendChild(_overlay);
    _log("Overlay widget injected.");
  }

  /**
   * Removes the overlay widget from the DOM.
   * @private
   */
  function _removeOverlay() {
    if (_overlay && _overlay.parentNode) {
      _overlay.parentNode.removeChild(_overlay);
    }
    _overlay = _thumbCanvas = _thumbCtx = _statusDot = _warnBadge = null;
  }

  /**
   * Draws the current video frame into the thumbnail canvas.
   * Called once per FaceMesh results callback.
   * @private
   */
  function _drawThumbnail() {
    if (!_thumbCtx || !_video || !_video.readyState) return;
    try {
      _thumbCtx.drawImage(_video, 0, 0, _thumbCanvas.width, _thumbCanvas.height);
    } catch (_) { /* video not ready */ }
  }

  /**
   * Updates the status dot colour based on the current alert state.
   *
   * @param {'ok'|'warning'|'violation'} status
   * @private
   */
  function _setStatus(status) {
    if (!_statusDot) return;
    if (status === _currentStatus) return;
    _currentStatus = status;
    const colours = {
      ok:        { bg: "#22c55e", glow: "#22c55e" },
      warning:   { bg: "#eab308", glow: "#eab308" },
      violation: { bg: "#ef4444", glow: "#ef4444" },
    };
    const c = colours[status] || colours.ok;
    _statusDot.style.background = c.bg;
    _statusDot.style.boxShadow  = `0 0 8px ${c.glow}`;
  }

  /**
   * Updates the warning count badge text.
   * @private
   */
  function _updateWarnBadge() {
    if (_warnBadge) _warnBadge.textContent = String(_warningCount);
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // UTILITY
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Internal logger — prefixed console output for debugging.
   * @param {...any} args
   * @private
   */
  function _log(...args) {
    console.log("[GazeMonitor]", ...args);
  }

  /**
   * Resets all mutable session state to defaults.
   * @private
   */
  function _resetState() {
    _warningCount      = 0;
    _violationCount    = 0;
    _gazeDeviations    = [];
    _sessionStart      = Date.now();
    _eventLog          = [];
    _gazeAwayStart     = null;
    _gazeAwayType      = null;
    _noFaceStart       = null;
    _earClosedStart    = null;
    _inGazeEpisode     = false;
    _currentStatus     = "ok";
    _reportedViolations= new Set();
  }

  // ─────────────────────────────────────────────────────────────────────────────
  // PUBLIC API — GazeMonitor
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * @namespace GazeMonitor
   * @description Public API for the Real-Time Gaze & Head Pose Monitoring module.
   *
   * ### Typical integration
   * ```html
   * <!-- 1. Add CDN deps in <head> -->
   * <script src="https://cdn.jsdelivr.net/npm/@mediapipe/camera_utils/camera_utils.js"></script>
   * <script src="https://cdn.jsdelivr.net/npm/@mediapipe/face_mesh/face_mesh.js"></script>
   * <script src="gaze_monitor.js"></script>
   *
   * <!-- 2. Use in exam page script -->
   * <script>
   *   const video = document.getElementById('examWebcam');
   *   GazeMonitor.init(video, {
   *     onWarning:  (type, count) => console.warn('Warning:', type, count),
   *     onViolation:(type)        => alert('Violation detected: ' + type),
   *     gazeThresholdDeg: 25,
   *     pitchThresholdDeg: 20,
   *     graceSeconds: 3,
   *   });
   *   GazeMonitor.start();
   * </script>
   * ```
   */
  const GazeMonitor = {

    /**
     * Initialises the gaze monitor.
     *
     * Sets up the MediaPipe FaceMesh pipeline and prepares the visual overlay
     * widget.  Does NOT start processing until `start()` is called.
     *
     * @async
     * @memberof GazeMonitor
     * @param {HTMLVideoElement} videoElement  - Live webcam video element.
     * @param {object}           [options={}]  - Configuration options.
     * @param {function}         [options.onWarning]          - `(type: string, count: number) => void`
     * @param {function}         [options.onViolation]        - `(type: string) => void`
     * @param {number}           [options.gazeThresholdDeg=25]  - Max allowed yaw deviation (degrees).
     * @param {number}           [options.pitchThresholdDeg=20] - Max allowed pitch deviation (degrees).
     * @param {number}           [options.graceSeconds=3]       - Seconds before warning fires.
     * @returns {Promise<void>}
     *
     * @example
     * await GazeMonitor.init(document.getElementById('webcam'), {
     *   onWarning:  (t, n) => logEvent('warn', t, n),
     *   onViolation:(t)    => escalate(t),
     * });
     */
    async init(videoElement, options = {}) {
      if (!videoElement || videoElement.nodeName !== "VIDEO") {
        throw new TypeError("GazeMonitor.init: first argument must be an HTMLVideoElement.");
      }
      _video = videoElement;
      _opts  = {
        onWarning:         options.onWarning         || null,
        onViolation:       options.onViolation        || null,
        gazeThresholdDeg:  options.gazeThresholdDeg  ?? 25,
        pitchThresholdDeg: options.pitchThresholdDeg ?? 20,
        graceSeconds:      options.graceSeconds       ?? 1.25,
        faceAbsenceSeconds: options.faceAbsenceSeconds ?? 2,
      };

      _resetState();
      await _initFaceMesh();
      _createOverlay();
      _log("GazeMonitor initialised. Call start() to begin monitoring.");
    },

    /**
     * Starts real-time gaze monitoring.
     *
     * Attaches a MediaPipe `Camera` utility to the video element so that every
     * decoded frame is forwarded to the FaceMesh pipeline.  If the
     * `camera_utils` script is not loaded, falls back to `requestAnimationFrame`
     * polling.
     *
     * @memberof GazeMonitor
     * @returns {void}
     *
     * @example
     * GazeMonitor.start();
     */
    start() {
      if (!_faceMesh) {
        _log("ERROR: Call init() before start().");
        return;
      }
      if (_running) {
        _log("Already running.");
        return;
      }
      _running = true;
      _sessionStart = Date.now();

      // Reuse the already granted camera stream; never open a second webcam.
      const loop = async () => {
        if (!_running) return;
        try {
          if (_video.readyState >= 2) await _faceMesh.send({image: _video});
        } catch (error) {
          _running = false;
          _opts.onUnavailable?.(error.message || 'Facial landmarks unavailable');
          return;
        }
        if (_running) _rafHandle = requestAnimationFrame(loop);
      };
      _rafHandle = requestAnimationFrame(loop);
      _log('Monitoring started on shared camera stream.');
    },

    /**
     * Stops monitoring and releases all resources.
     *
     * Stops the MediaPipe Camera utility (or RAF loop), closes the FaceMesh
     * pipeline, and removes the overlay widget from the DOM.
     *
     * @memberof GazeMonitor
     * @returns {void}
     *
     * @example
     * // On exam submission:
     * GazeMonitor.stop();
     */
    stop() {
      _running = false;

      if (_camera) {
        _camera.stop();
        _camera = null;
      }

      if (_rafHandle !== null) {
        cancelAnimationFrame(_rafHandle);
        _rafHandle = null;
      }

      if (_faceMesh) {
        try { _faceMesh.close(); } catch (_) {}
        _faceMesh = null;
      }

      _removeOverlay();
      _log("Monitoring stopped. Final stats:", this.getStats());
    },

    /**
     * Returns a snapshot of session statistics.
     *
     * @memberof GazeMonitor
     * @returns {{
     *   warnings:          number,
     *   violations:        number,
     *   avgGazeDeviation:  number,
     *   sessionDuration:   number,
     *   eventLog:          Array<{type:string, ts:number, kind:string}>
     * }}
     *
     * @example
     * const stats = GazeMonitor.getStats();
     * console.log(`Session: ${stats.sessionDuration}s, Warnings: ${stats.warnings}`);
     */
    getStats() {
      return _getStats();
    },
  };

  // ─────────────────────────────────────────────────────────────────────────────
  // EXPORT — attach to global scope (plain IIFE / non-module environment)
  // ─────────────────────────────────────────────────────────────────────────────

  /**
   * Expose `GazeMonitor` on the global `window` object so it can be used from
   * any inline `<script>` tag without a bundler.
   *
   * Pattern: (function(global){ ... })(window)
   */
  global.GazeMonitor = GazeMonitor;

  _log("GazeMonitor v1.0.0 loaded. Call GazeMonitor.init(videoEl, opts) to begin.");

})(typeof window !== "undefined" ? window : globalThis);
