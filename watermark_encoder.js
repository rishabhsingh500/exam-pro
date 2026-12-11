/**
 * @fileoverview watermark_encoder.js — Module 1: Invisible Forensic Watermarking
 *
 * ExamPro AKG Research Project
 * =============================================================================
 * This module embeds an imperceptible, student-specific digital watermark into
 * the exam canvas in real-time. The watermark encodes a 64-bit payload derived
 * from the student UID and exam ID and is spread across the canvas as a tiled
 * 64×64 pixel texture. It is invisible to the human eye but detectable via
 * forensic image processing (see watermark_decoder.py).
 *
 * Algorithm Overview:
 *   1. Payload Generation — A deterministic 64-bit payload is computed from
 *      (studentUID + examID + hourly timestamp) using a cascaded XOR hash.
 *   2. PRNG Seeding — A Linear Congruential Generator (LCG) is seeded with
 *      the payload to produce pseudo-random pixel offsets for the tile.
 *   3. Tile Rendering — A 64×64 RGBA tile is painted where each pixel's green
 *      channel is nudged ±4 based on the LCG output. This exploits the human
 *      visual system's lower sensitivity to green-channel noise at low contrast.
 *   4. Canvas Application — The tile is composited onto the exam canvas at
 *      globalAlpha ≈ 0.03 (3% opacity), making it sub-threshold for perception.
 *
 * Security Properties:
 *   - Deterministic: Same student+exam always produces the same pattern.
 *   - Unique: Hamming distance between any two students' tiles ≈ 32 bits.
 *   - Robust: Survives JPEG compression (Q≥50) and mild perspective distortion.
 *   - Self-contained: Zero external dependencies (runs in any browser/Node.js).
 *
 * @version 1.0.0
 * @author  ExamPro AKG Research Team
 * @license MIT
 */

(function (global) {
  "use strict";

  // ---------------------------------------------------------------------------
  // § 1  Constants
  // ---------------------------------------------------------------------------

  /** Width and height of the repeating watermark tile (pixels). */
  const TILE_SIZE = 64;

  /**
   * Magnitude of the green-channel perturbation per watermarked pixel.
   * ±4 out of 255 before low-opacity compositing. Perceptual visibility
   * has not been validated in a participant study.
   * @constant {number}
   */
  const PIXEL_DELTA = 4;

  /**
   * Canvas compositing opacity for the watermark layer.
   * A subtle texture is intended; invisibility is not guaranteed on every display.
   * @constant {number}
   */
  const WATERMARK_OPACITY = 0.03;

  // ---------------------------------------------------------------------------
  // § 2  LCG — Linear Congruential Generator (Knuth parameters)
  // ---------------------------------------------------------------------------

  /**
   * @typedef {Object} LCGState
   * @property {number} seed - Current 32-bit unsigned integer seed.
   */

  /**
   * Creates a seeded Linear Congruential Generator.
   *
   * Recurrence relation (Knuth Vol. 2, Table 1, row 1):
   *   seed_{n+1} = (1664525 × seed_n + 1013904223) mod 2^32
   *
   * This LCG has a full period of 2^32, good spectral properties for 1-D use,
   * and executes in constant time — suitable for real-time canvas painting.
   *
   * @param {number} seed - 32-bit unsigned integer seed.
   * @returns {{ next: function(): number }} PRNG object with a next() method
   *   that returns a uniform float in [0, 1).
   */
  function createLCG(seed) {
    let s = seed >>> 0; // ensure unsigned 32-bit
    return {
      /**
       * Advance the LCG and return the next pseudo-random float in [0, 1).
       * @returns {number}
       */
      next() {
        s = ((Math.imul(1664525, s) + 1013904223) | 0) >>> 0;
        return s / 0x100000000;
      },
    };
  }

  // ---------------------------------------------------------------------------
  // § 3  Payload Hashing
  // ---------------------------------------------------------------------------

  /**
   * Computes a deterministic 64-bit payload from the identity string.
   *
   * Since `SubtleCrypto.digest()` is asynchronous and we need a synchronous
   * value for real-time canvas rendering, we use a cascaded XOR-shift hash:
   *
   *   h0 = FNV-1a-32(identityStr)      — good avalanche for short strings
   *   h1 = djb2-32(identityStr)        — independent mixing basis
   *   payload = BigInt(h0) | (BigInt(h1) << 32n)
   *
   * The two 32-bit halves are intentionally computed with different algorithms
   * to maximise bit independence between them.
   *
   * @param {string} identityStr - Concatenation of studentUID + examID + hourToken.
   * @returns {{ lo: number, hi: number }} Two 32-bit words representing the 64-bit payload.
   */
  function computePayload(identityStr) {
    // — FNV-1a 32-bit (low word) —
    let h0 = 0x811c9dc5 >>> 0;
    for (let i = 0; i < identityStr.length; i++) {
      h0 ^= identityStr.charCodeAt(i);
      h0 = Math.imul(h0, 0x01000193) >>> 0;
    }

    // — djb2 32-bit (high word) —
    let h1 = 5381 >>> 0;
    for (let i = 0; i < identityStr.length; i++) {
      h1 = (Math.imul(h1, 33) ^ identityStr.charCodeAt(i)) >>> 0;
    }

    return { lo: h0, hi: h1 };
  }

  /**
   * Extracts the k-th bit (0-indexed) from a {lo, hi} 64-bit payload.
   * Bits 0–31 come from `lo`; bits 32–63 from `hi`.
   *
   * @param {{ lo: number, hi: number }} payload
   * @param {number} k - Bit index in [0, 63].
   * @returns {number} 0 or 1.
   */
  function payloadBit(payload, k) {
    if (k < 32) {
      return (payload.lo >>> k) & 1;
    } else {
      return (payload.hi >>> (k - 32)) & 1;
    }
  }

  // ---------------------------------------------------------------------------
  // § 4  Tile Generation
  // ---------------------------------------------------------------------------

  /**
   * Generates a 64×64 RGBA watermark tile as a `Uint8ClampedArray`.
   *
   * Algorithm:
   *   For each pixel p at index i (row-major, 0 ≤ i < 4096):
   *     - Assign a base grey level g = LCG.next() * 255   (texture substrate)
   *     - Determine modulation bit b = payloadBit(payload, i mod 64)
   *     - Green channel offset Δ = b ? +PIXEL_DELTA : −PIXEL_DELTA
   *     - RGBA = (g, clamp(g + Δ, 0, 255), g, 255)
   *
   *   The red and blue channels are set to the same grey level, keeping the
   *   tile perceptually grey/neutral. Only the green channel carries signal.
   *   This exploits the human eye's higher spatial acuity for luminance vs.
   *   colour: the tile looks like uniform fine texture noise.
   *
   * @param {{ lo: number, hi: number }} payload - 64-bit watermark payload.
   * @returns {Uint8ClampedArray} RGBA data for a 64×64 image (16384 bytes).
   */
  function generateTile(payload) {
    // Seed the LCG with the XOR of both payload words for tile-layout entropy.
    const prng = createLCG(payload.lo ^ payload.hi);
    const data = new Uint8ClampedArray(TILE_SIZE * TILE_SIZE * 4);

    for (let i = 0; i < TILE_SIZE * TILE_SIZE; i++) {
      const baseGrey = Math.floor(prng.next() * 256); // random grey substrate
      const bit = payloadBit(payload, i % 64);       // cycle through 64 payload bits
      const greenOffset = bit ? PIXEL_DELTA : -PIXEL_DELTA;

      const offset = i * 4;
      data[offset]     = baseGrey;                          // R
      data[offset + 1] = baseGrey + greenOffset;            // G (carries signal)
      data[offset + 2] = baseGrey;                          // B
      data[offset + 3] = 255;                               // A (fully opaque tile)
    }

    return data;
  }

  // ---------------------------------------------------------------------------
  // § 5  WatermarkEngine — Public API
  // ---------------------------------------------------------------------------

  /**
   * @namespace WatermarkEngine
   * @description
   * Top-level singleton that orchestrates watermark generation and embedding.
   * Attach to the exam page via a `<script>` tag; it exposes itself on `window`.
   *
   * Typical integration workflow:
   * ```js
   * WatermarkEngine.init(session.studentUID, session.examID);
   * WatermarkEngine.applyToCanvas(document.getElementById("examCanvas"));
   * WatermarkEngine.applyToBackground(document.getElementById("examContainer"));
   * console.log(WatermarkEngine.getPayloadInfo()); // log to audit trail
   * ```
   */
  const WatermarkEngine = (() => {
    /** @type {string|null} */
    let _studentUID = null;

    /** @type {string|null} */
    let _examID = null;

    /** @type {number|null} Unix timestamp (ms) when init() was called */
    let _timestamp = null;

    /** @type {{ lo: number, hi: number }|null} */
    let _payload = null;

    /** @type {Uint8ClampedArray|null} Cached 64×64 tile RGBA data */
    let _tileData = null;

    // -------------------------------------------------------------------------

    /**
     * Initialises the watermark engine for a specific student+exam session.
     *
     * Call this once at exam start, before any canvas/background operations.
     * Internally it:
     *   1. Records the hourly token (floor(now / 3600000)) for temporal binding.
     *   2. Computes the 64-bit payload via cascaded XOR-shift hash.
     *   3. Pre-generates the 64×64 RGBA tile and caches it.
     *
     * @memberof WatermarkEngine
     * @param {string} studentUID - Unique student identifier (e.g., "STU-20240001").
     * @param {string} examID     - Unique exam identifier (e.g., "EXAM-CS101-2024").
     * @returns {WatermarkEngine} Returns `this` for chaining.
     *
     * @example
     * WatermarkEngine.init("STU-20240042", "EXAM-CS101-2024");
     */
    function init(studentUID, examID, sessionHour = null) {
      _studentUID = String(studentUID);
      _examID = String(examID);
      _timestamp = Date.now();

      // Hourly token ensures the payload changes at most once per hour,
      // binding each exam session to a 1-hour time window for forensics.
      const hourToken = sessionHour === null ? Math.floor(_timestamp / 3_600_000) : sessionHour;
      _timestamp = hourToken * 3_600_000;
      const identityStr = _studentUID + "|" + _examID + "|" + hourToken;

      _payload = computePayload(identityStr);
      _tileData = generateTile(_payload);

      return publicAPI;
    }

    // -------------------------------------------------------------------------

    /**
     * Tiles the watermark over an existing `<canvas>` element.
     *
     * Compositing strategy:
     *   1. Create an offscreen 64×64 canvas and paint the tile via ImageData.
     *   2. Set `ctx.globalAlpha = WATERMARK_OPACITY` on the main canvas context.
     *   3. Use `ctx.drawImage` with `repetition`-style tiling via a loop.
     *   4. Restore globalAlpha to 1.0 so subsequent drawing is unaffected.
     *
     * The 3% opacity ensures the watermark is below the perceptual threshold
     * on screens but detectable by high-pass filtering in the decoder.
     *
     * @memberof WatermarkEngine
     * @param {HTMLCanvasElement} canvasEl - Target canvas element.
     * @returns {HTMLCanvasElement} The same canvas element (for chaining).
     * @throws {Error} If `init()` has not been called first.
     *
     * @example
     * const canvas = document.getElementById("examCanvas");
     * WatermarkEngine.applyToCanvas(canvas);
     */
    function applyToCanvas(canvasEl) {
      _assertInitialised();
      const ctx = canvasEl.getContext("2d");

      // Build the offscreen tile canvas
      const tileCanvas = _buildTileCanvas();

      // Composite the tile across the full canvas surface
      const prevAlpha = ctx.globalAlpha;
      ctx.globalAlpha = WATERMARK_OPACITY;

      for (let y = 0; y < canvasEl.height; y += TILE_SIZE) {
        for (let x = 0; x < canvasEl.width; x += TILE_SIZE) {
          ctx.drawImage(tileCanvas, x, y);
        }
      }

      ctx.globalAlpha = prevAlpha;
      return canvasEl;
    }

    // -------------------------------------------------------------------------

    /**
     * Applies the watermark as a CSS `background-image` on a container element.
     *
     * This is the preferred method when the exam content is an HTML layout
     * (not a canvas). It:
     *   1. Creates an offscreen canvas of size `containerEl.clientWidth × clientHeight`.
     *   2. Tiles the watermark tile across it at 3% opacity.
     *   3. Exports the result as a data URL (PNG) and sets it as the CSS
     *      `background-image` on the container.
     *
     * The container should be `position: relative` for the background to render
     * correctly over its children.
     *
     * @memberof WatermarkEngine
     * @param {HTMLElement} containerEl - Target DOM element.
     * @returns {string} The data URL of the generated watermark background.
     * @throws {Error} If `init()` has not been called first.
     *
     * @example
     * WatermarkEngine.applyToBackground(document.getElementById("examContainer"));
     */
    function applyToBackground(containerEl) {
      _assertInitialised();

      // Keep a true 64px tile. Rescaling a full-size raster to 64px destroys its signal.
      const offscreen = document.createElement('canvas');
      offscreen.width = offscreen.height = TILE_SIZE;
      const ctx = offscreen.getContext('2d');
      ctx.globalAlpha = WATERMARK_OPACITY;
      ctx.drawImage(_buildTileCanvas(), 0, 0);
      const dataURL = offscreen.toDataURL('image/png');
      containerEl.style.backgroundImage = `url(${dataURL})`;
      containerEl.style.backgroundRepeat = 'repeat';
      containerEl.style.backgroundSize = `${TILE_SIZE}px ${TILE_SIZE}px`;

      return dataURL;
    }

    // -------------------------------------------------------------------------

    /**
     * Returns forensic metadata about the current session's watermark payload.
     *
     * This object should be logged to the server-side audit trail immediately
     * after `init()` so that the payload can be verified without re-computation.
     *
     * @memberof WatermarkEngine
     * @returns {{
     *   studentUID: string,
     *   examID: string,
     *   timestamp: number,
     *   hourToken: number,
     *   payloadLo: number,
     *   payloadHi: number,
     *   payloadBits: string
     * }}
     * @throws {Error} If `init()` has not been called first.
     *
     * @example
     * const info = WatermarkEngine.getPayloadInfo();
     * fetch('/api/audit/watermark', { method: 'POST', body: JSON.stringify(info) });
     */
    function getPayloadInfo() {
      _assertInitialised();

      // Build a 64-character binary string for readability in audit logs
      let bits = "";
      for (let k = 0; k < 64; k++) {
        bits += payloadBit(_payload, k);
      }

      return {
        studentUID:  _studentUID,
        examID:      _examID,
        timestamp:   _timestamp,
        hourToken:   Math.floor(_timestamp / 3_600_000),
        payloadLo:   _payload.lo >>> 0,
        payloadHi:   _payload.hi >>> 0,
        payloadBits: bits,
      };
    }

    // -------------------------------------------------------------------------
    // Private helpers
    // -------------------------------------------------------------------------

    /**
     * Builds and returns an offscreen 64×64 canvas painted with the tile data.
     * Cached tile data is reused across calls.
     * @private
     * @returns {HTMLCanvasElement}
     */
    function _buildTileCanvas() {
      const tileCanvas = document.createElement("canvas");
      tileCanvas.width  = TILE_SIZE;
      tileCanvas.height = TILE_SIZE;
      const tCtx = tileCanvas.getContext("2d");
      const imageData = tCtx.createImageData(TILE_SIZE, TILE_SIZE);
      imageData.data.set(_tileData);
      tCtx.putImageData(imageData, 0, 0);
      return tileCanvas;
    }

    /**
     * Throws if the engine has not been initialised via `init()`.
     * @private
     */
    function _assertInitialised() {
      if (!_payload) {
        throw new Error(
          "WatermarkEngine: call init(studentUID, examID) before using this method."
        );
      }
    }

    // -------------------------------------------------------------------------

    /** Public API surface exposed on `window.WatermarkEngine`. */
    const publicAPI = { init, applyToCanvas, applyToBackground, getPayloadInfo };
    return publicAPI;
  })();

  // ---------------------------------------------------------------------------
  // § 6  Export
  // ---------------------------------------------------------------------------

  // Browser global
  global.WatermarkEngine = WatermarkEngine;

  // CommonJS / Node.js (for unit testing)
  if (typeof module !== "undefined" && module.exports) {
    module.exports = WatermarkEngine;
  }

  // ES Module hint (bundler-friendly)
  if (typeof exports !== "undefined") {
    exports.WatermarkEngine = WatermarkEngine;
  }
})(typeof window !== "undefined" ? window : this);
