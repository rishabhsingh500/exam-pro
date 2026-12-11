/**
 * face_verify.js — Module 3: Face Liveness & Identity Verification
 * ExamPro AKG | AI-Driven Online Exam Integrity System
 *
 * Depends on: face-api.js (loaded from CDN before this script)
 * Usage: include face-api.js CDN first, then this script.
 *
 * Exposes a global `FaceVerify` object with methods for:
 *   - Model loading
 *   - Face enrollment (descriptor extraction)
 *   - Firestore persistence of descriptors
 *   - Live face verification with anti-spoofing (EAR + BBox liveness)
 *   - Periodic in-exam verification with event callbacks
 *   - Verification log retrieval
 */

(function (global) {
    'use strict';

    // ─────────────────────────────────────────────────────────────────────────
    //  CONSTANTS & THRESHOLDS
    // ─────────────────────────────────────────────────────────────────────────

    /**
     * Base URL for face-api.js model weights.
     * SSD MobileNet v1  → face detection
     * Face Landmark 68  → 68-point facial landmark detection (needed for EAR)
     * Face Recognition  → 128-D descriptor for identity matching
     */
    const MODEL_URL = 'assets/face_weights/';

    /**
     * Euclidean distance thresholds for identity matching.
     *   < 0.50  → Strong match (high confidence same person)
     *   0.50–0.60 → Likely match (acceptable, flag for review)
     *   > 0.60  → Mismatch (different person / impersonation)
     */
    const DISTANCE_STRONG_MATCH = 0.50;
    const DISTANCE_LIKELY_MATCH = 0.60;

    /**
     * Anti-spoofing liveness thresholds.
     *
     * EAR (Eye Aspect Ratio) is computed per frame as:
     *   EAR = (||p2-p6|| + ||p3-p5||) / (2 * ||p1-p4||)
     * where p1–p6 are the 6 eye landmark points (see computeEAR()).
     * A real person blinks ~15 times/min, causing EAR to dip below ~0.20.
     * A printed photo or screen replay has perfectly static EAR → std dev ≈ 0.
     *
     * BBox area is the face bounding box width × height in pixels.
     * A real person has micro-movements from breathing/posture → slight variation.
     * A still image may show little area variation; this does not establish replay resistance.
     */
    const EAR_BLINK_THRESHOLD   = 0.20;   // EAR below this counts as a blink
    const EAR_SPOOF_STD_DEV     = 0.001;  // EAR std dev < this over 3 s → spoof
    const BBOX_SPOOF_STD_DEV    = 0.50;   // BBox area std dev < this over 3 s → spoof (px²)
    const LIVENESS_WINDOW_MS    = 3000;   // 3-second rolling window for liveness analysis
    const LIVENESS_SAMPLE_MS    = 100;    // sample interval (ms) for EAR / BBox tracking

    // ─────────────────────────────────────────────────────────────────────────
    //  INTERNAL STATE
    // ─────────────────────────────────────────────────────────────────────────

    let _modelsLoaded        = false;
    let _periodicTimer       = null;   // setInterval handle for periodic verification
    let _livenessTimer       = null;   // setInterval handle for liveness sampling
    let _verificationLog     = [];     // { timestamp, match, distance, event }

    // Rolling buffers for liveness analysis (populated by _startLivenessSampling)
    let _earSamples          = [];    // { t: DOMHighResTimeStamp, ear: number }
    let _bboxSamples         = [];    // { t: DOMHighResTimeStamp, area: number }

    // ─────────────────────────────────────────────────────────────────────────
    //  UTILITY: STATISTICS
    // ─────────────────────────────────────────────────────────────────────────

    /**
     * Computes the standard deviation of a numeric array.
     * @param {number[]} arr
     * @returns {number}
     */
    function _stdDev(arr) {
        if (arr.length < 2) return 0;
        const mean = arr.reduce((s, v) => s + v, 0) / arr.length;
        const variance = arr.reduce((s, v) => s + (v - mean) ** 2, 0) / arr.length;
        return Math.sqrt(variance);
    }

    // ─────────────────────────────────────────────────────────────────────────
    //  UTILITY: EYE ASPECT RATIO (EAR)
    // ─────────────────────────────────────────────────────────────────────────

    /**
     * Computes the Euclidean distance between two landmark points.
     * @param {{x:number,y:number}} a
     * @param {{x:number,y:number}} b
     * @returns {number}
     */
    function _dist(a, b) {
        return Math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2);
    }

    /**
     * Computes the Eye Aspect Ratio (EAR) for one eye.
     *
     * Given the 6 eye landmark points (p0–p5):
     *   p0 = left corner, p1 = upper-left, p2 = upper-right,
     *   p3 = right corner, p4 = lower-right, p5 = lower-left
     *
     *   EAR = (||p1-p5|| + ||p2-p4||) / (2 * ||p0-p3||)
     *
     * EAR ≈ 0.3 for open eye, dips to ~0.0 during a blink.
     *
     * @param {Array<{x:number,y:number}>} pts  6-element array of eye landmarks
     * @returns {number}
     */
    function _computeEAR(pts) {
        const A = _dist(pts[1], pts[5]);
        const B = _dist(pts[2], pts[4]);
        const C = _dist(pts[0], pts[3]);
        return (A + B) / (2.0 * C);
    }

    /**
     * Extracts left and right EAR values from face-api.js FaceLandmarks68.
     * face-api.js landmark indices for a 68-point model:
     *   Left eye:  36–41
     *   Right eye: 42–47
     *
     * @param {faceapi.FaceLandmarks68} landmarks
     * @returns {{ leftEAR: number, rightEAR: number, avgEAR: number }}
     */
    function _extractEAR(landmarks) {
        const pts = landmarks.positions;
        const leftEye  = pts.slice(36, 42);  // indices 36-41
        const rightEye = pts.slice(42, 48);  // indices 42-47
        const leftEAR  = _computeEAR(leftEye);
        const rightEAR = _computeEAR(rightEye);
        return { leftEAR, rightEAR, avgEAR: (leftEAR + rightEAR) / 2 };
    }

    // ─────────────────────────────────────────────────────────────────────────
    //  LIVENESS SAMPLING (background poller)
    // ─────────────────────────────────────────────────────────────────────────

    /**
     * Starts a background interval that samples EAR and BBox area from the
     * live video feed. Samples older than LIVENESS_WINDOW_MS are discarded to
     * maintain a rolling window.
     *
     * Called internally by verifyFace() and startPeriodicVerification().
     * @param {HTMLVideoElement} videoEl
     */
    function _startLivenessSampling(videoEl) {
        _stopLivenessSampling();  // ensure no duplicate interval
        _earSamples  = [];
        _bboxSamples = [];

        _livenessTimer = setInterval(async () => {
            try {
                const detection = await faceapi
                    .detectSingleFace(videoEl, new faceapi.SsdMobilenetv1Options({ minConfidenceScore: 0.5 }))
                    .withFaceLandmarks();

                if (!detection) return;

                const now  = performance.now();
                const ear  = _extractEAR(detection.landmarks).avgEAR;
                const box  = detection.detection.box;
                const area = box.width * box.height;

                _earSamples.push({ t: now, ear });
                _bboxSamples.push({ t: now, area });

                // Prune samples older than the rolling window
                const cutoff = now - LIVENESS_WINDOW_MS;
                _earSamples  = _earSamples.filter(s => s.t >= cutoff);
                _bboxSamples = _bboxSamples.filter(s => s.t >= cutoff);
            } catch (_) { /* ignore transient errors */ }
        }, LIVENESS_SAMPLE_MS);
    }

    /**
     * Stops the liveness sampling interval.
     */
    function _stopLivenessSampling() {
        if (_livenessTimer !== null) {
            clearInterval(_livenessTimer);
            _livenessTimer = null;
        }
    }

    // ─────────────────────────────────────────────────────────────────────────
    //  ANTI-SPOOFING ANALYSIS
    // ─────────────────────────────────────────────────────────────────────────

    /**
     * Analyses the rolling EAR and BBox samples to determine if a spoof is
     * likely. Called after LIVENESS_WINDOW_MS of sampling.
     *
     * Spoof detection logic:
     *
     *  1. EAR Standard Deviation Check
     *     Real human eyes blink ~15 times/minute, causing EAR to oscillate.
     *     A static printed photo can have nearly static eye landmarks; a moving replay can pass
     *     with an EAR std dev near zero.
     *     → If EAR std dev < EAR_SPOOF_STD_DEV (0.001) over 3 s: flag spoof.
     *
     *  2. BBox Area Standard Deviation Check
     *     A real person has micro-movements from breathing, posture shifts,
     *     and head rotation. The face bounding box area fluctuates slightly.
     *     A static photo has zero area variation.
     *     → If BBox area std dev < BBOX_SPOOF_STD_DEV (0.5 px²) over 3 s: flag spoof.
     *
     *  Both checks must trigger simultaneously for a spoof flag (AND logic),
     *  reducing false positives from very still but genuine users.
     *
     * @returns {{ spoofDetected: boolean, earStd: number, bboxStd: number }}
     */
    function _analyseLiveness() {
        if (_earSamples.length < 5 || _bboxSamples.length < 5) {
            // Not enough data yet — cannot determine, default to not spoof
            return { spoofDetected: false, earStd: null, bboxStd: null };
        }

        const earValues  = _earSamples.map(s => s.ear);
        const bboxValues = _bboxSamples.map(s => s.area);

        const earStd  = _stdDev(earValues);
        const bboxStd = _stdDev(bboxValues);

        /**
         * Both conditions must be true simultaneously:
         *   - No EAR oscillation (no blinks) → earStd nearly zero
         *   - No BBox movement (no micro-movements) → bboxStd nearly zero
         * A very still real user would usually fail at least one check
         * (breathing alone causes small BBox changes).
         */
        const spoofDetected = (earStd < EAR_SPOOF_STD_DEV) && (bboxStd < BBOX_SPOOF_STD_DEV);

        return { spoofDetected, earStd, bboxStd };
    }

    // ─────────────────────────────────────────────────────────────────────────
    //  PUBLIC API
    // ─────────────────────────────────────────────────────────────────────────

    const FaceVerify = {

        // ── 1. MODEL LOADING ─────────────────────────────────────────────────

        /**
         * Loads the three required face-api.js models from CDN:
         *   - SSD MobileNet v1  (face detection)
         *   - Face Landmark 68  (68-point landmarks, needed for EAR)
         *   - Face Recognition  (128-D descriptor for identity)
         *
         * Must be called (and awaited) before any other FaceVerify method.
         *
         * @returns {Promise<void>}
         * @example
         *   await FaceVerify.loadModels();
         */
        loadModels: async function () {
            if (_modelsLoaded) return;
            await Promise.all([
                faceapi.nets.ssdMobilenetv1.loadFromUri(MODEL_URL),
                faceapi.nets.faceLandmark68Net.loadFromUri(MODEL_URL),
                faceapi.nets.faceRecognitionNet.loadFromUri(MODEL_URL),
            ]);
            _modelsLoaded = true;
            console.log('[FaceVerify] Models loaded from', MODEL_URL);
        },

        // ── 2. FACE ENROLLMENT ───────────────────────────────────────────────

        /**
         * Captures a 128-float face descriptor from a video or image element.
         *
         * The descriptor is a normalised 128-dimensional embedding produced by
         * the FaceRecognitionNet. Two descriptors from the same person should
         * have an Euclidean distance < 0.6.
         *
         * @param {HTMLVideoElement|HTMLImageElement} videoOrImageEl
         * @returns {Promise<{success: boolean, descriptor: Float32Array|null, message: string}>}
         */
        enrollFace: async function (videoOrImageEl) {
            if (!_modelsLoaded) {
                return { success: false, descriptor: null, message: 'Models not loaded. Call loadModels() first.' };
            }

            const result = await faceapi
                .detectSingleFace(videoOrImageEl, new faceapi.SsdMobilenetv1Options({ minConfidenceScore: 0.6 }))
                .withFaceLandmarks()
                .withFaceDescriptor();

            if (!result) {
                return { success: false, descriptor: null, message: 'No face detected. Ensure good lighting and face is clearly visible.' };
            }

            return {
                success: true,
                descriptor: result.descriptor,  // Float32Array of length 128
                message: 'Face enrolled successfully.',
            };
        },

        // ── 3. FIRESTORE PERSISTENCE ─────────────────────────────────────────

        /**
         * Saves a face descriptor to Firestore under doc('students', uid).
         * The Float32Array is converted to a plain JS Array for JSON
         * serialisation (Firestore arrays must be plain values).
         *
         * @param {string}       uid         Firebase Auth UID
         * @param {Float32Array} descriptor  128-float descriptor from enrollFace()
         * @param {Firestore}    db          Firestore instance
         * @returns {Promise<void>}
         */
        saveFaceDescriptor: async function (uid, descriptor, db) {
            const result = await window.ExamAPI.request('/api/biometrics/enroll', {descriptor: Array.from(descriptor), consent: true});
            if (!result.success) throw new Error(result.error);

        },

        /**
         * Loads the stored face descriptor from Firestore for a given student.
         *
         * @param {string}    uid  Firebase Auth UID
         * @param {Firestore} db   Firestore instance
         * @returns {Promise<Float32Array|null>}  null if not found
         */
        loadStoredDescriptor: async function (uid, db) {
            const result = await window.ExamAPI.request('/api/biometrics');
            if (!result.success) throw new Error(result.error);
            return result.descriptor ? new Float32Array(result.descriptor) : null;

        },

        // ── 4. FACE VERIFICATION WITH LIVENESS ───────────────────────────────

        /**
         * Detects and verifies the face visible in a live video element against
         * a stored descriptor. Also performs anti-spoofing analysis using
         * accumulated EAR and BBox samples.
         *
         * Confidence mapping:
         *   distance < 0.50  → 'strong'  (>80% confidence estimate)
         *   distance 0.50–0.60 → 'likely' (~60-80%)
         *   distance > 0.60  → 'mismatch' (<60%)
         *
         * @param {HTMLVideoElement} videoEl         Live camera feed
         * @param {Float32Array}     storedDescriptor Pre-enrolled descriptor
         * @returns {Promise<{
         *   match: boolean,
         *   distance: number,
         *   confidence: 'strong'|'likely'|'mismatch',
         *   spoofDetected: boolean,
         *   earStd: number|null,
         *   bboxStd: number|null
         * }>}
         */
        verifyFace: async function (videoEl, storedDescriptor) {
            if (!_modelsLoaded) throw new Error('[FaceVerify] Models not loaded.');

            // ── Detect face and extract descriptor ──
            const result = await faceapi
                .detectSingleFace(videoEl, new faceapi.SsdMobilenetv1Options({ minConfidenceScore: 0.5 }))
                .withFaceLandmarks()
                .withFaceDescriptor();

            if (!result) {
                return { match: false, distance: Infinity, confidence: 'mismatch', spoofDetected: false, earStd: null, bboxStd: null, noFace: true };
            }

            // ── Identity distance ──
            const distance = faceapi.euclideanDistance(result.descriptor, storedDescriptor);

            let confidence;
            if (distance < DISTANCE_STRONG_MATCH)       confidence = 'strong';
            else if (distance < DISTANCE_LIKELY_MATCH)  confidence = 'likely';
            else                                         confidence = 'mismatch';

            const match = distance < DISTANCE_LIKELY_MATCH;

            // ── Anti-spoofing: analyse accumulated liveness samples ──
            const { spoofDetected, earStd, bboxStd } = _analyseLiveness();

            return { match, distance, confidence, spoofDetected, earStd, bboxStd, noFace: false };
        },

        // ── 5. PERIODIC VERIFICATION ─────────────────────────────────────────

        /**
         * Starts periodic in-exam identity verification. Every `intervalSeconds`
         * seconds, verifyFace() is called against the student's stored descriptor.
         * The liveness sampling also runs continuously between checks.
         *
         * Event callbacks:
         *   onMismatch(distance)  — called when face doesn't match (impersonation alert)
         *   onNoFace()            — called when no face is detected (student left camera)
         *   onSpoof()             — called when liveness analysis flags a spoof attack
         *
         * @param {HTMLVideoElement} videoEl
         * @param {string}           uid       Firebase Auth UID
         * @param {Firestore}        db        Firestore instance
         * @param {{
         *   intervalSeconds?: number,
         *   onMismatch?: (distance: number) => void,
         *   onNoFace?: () => void,
         *   onSpoof?: () => void
         * }} options
         */
        startPeriodicVerification: async function (videoEl, uid, db, options = {}) {
            const {
                intervalSeconds = 60,
                onMismatch = () => {},
                onNoFace   = () => {},
                onSpoof    = () => {},
            } = options;

            // Load stored descriptor once
            const storedDescriptor = await FaceVerify.loadStoredDescriptor(uid, db);
            if (!storedDescriptor) {
                console.error('[FaceVerify] No stored descriptor found for UID:', uid);
                return;
            }

            // Start continuous liveness sampling (runs between verification calls too)
            _startLivenessSampling(videoEl);

            // Run one verification immediately, then repeat on interval
            async function runVerification() {
                const result = await FaceVerify.verifyFace(videoEl, storedDescriptor);
                const entry = {
                    timestamp : new Date().toISOString(),
                    match     : result.match,
                    distance  : result.distance,
                    event     : 'periodic',
                };

                if (result.noFace) {
                    entry.event = 'no_face';
                    onNoFace(result);
                } else if (!result.match) {
                    entry.event = 'mismatch';
                    onMismatch(result.distance, result);
                } else if (result.spoofDetected) {
                    entry.event = 'spoof';
                    onSpoof(result);
                }

                _verificationLog.push(entry);
                console.log('[FaceVerify] Verification:', entry);
            }

            await runVerification();
            _periodicTimer = setInterval(runVerification, intervalSeconds * 1000);
        },

        /**
         * Stops the periodic verification interval and liveness sampling.
         */
        stopPeriodicVerification: function () {
            if (_periodicTimer !== null) {
                clearInterval(_periodicTimer);
                _periodicTimer = null;
            }
            _stopLivenessSampling();
            console.log('[FaceVerify] Periodic verification stopped.');
        },

        // ── 6. VERIFICATION LOG ───────────────────────────────────────────────

        /**
         * Returns the full verification log as an array of event records.
         * Each record: { timestamp: string (ISO), match: boolean, distance: number, event: string }
         *
         * Event types: 'periodic', 'no_face', 'mismatch', 'spoof'
         *
         * @returns {Array<{timestamp: string, match: boolean, distance: number, event: string}>}
         */
        getVerificationLog: function () {
            return [..._verificationLog];
        },
    };

    // Expose globally
    global.FaceVerify = FaceVerify;

})(window);
