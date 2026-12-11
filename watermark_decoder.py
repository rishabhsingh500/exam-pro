#!/usr/bin/env python3
"""
watermark_decoder.py — Module 1: Forensic Watermark Decoder
ExamPro AKG Research Project
================================================================================

PURPOSE
-------
This forensic tool recovers the invisible watermark embedded by watermark_encoder.js
from a photo of a leaked exam screenshot and identifies the responsible student
by cross-correlating the extracted watermark tile with pre-computed candidate tiles.

ALGORITHM OVERVIEW
------------------
Stage 1 — Screen Region Detection
    Canny edge detection + contour analysis locates the rectangular screen
    boundary in the leaked photo. The largest 4-sided polygon is assumed to be
    the monitor/screen.

Stage 2 — Perspective Correction
    cv2.getPerspectiveTransform + cv2.warpPerspective maps the detected quadrilateral
    to a canonical upright rectangle, correcting the camera angle.

Stage 3 — High-Pass Filtering
    Subtracting a Gaussian-blurred version of the image isolates the high-frequency
    watermark signal from the low-frequency exam content (text, background colours).
    This is equivalent to a Laplacian of Gaussian (LoG) filter in the high-pass limit.

Stage 4 — Tile Extraction
    The 64×64 tile is recovered by cropping the centre of the corrected image and
    averaging N×M non-overlapping 64×64 blocks. Averaging suppresses AWGN noise
    by √(N×M) while preserving the coherent watermark pattern.

Stage 5 — Candidate Generation & Correlation
    For each student record in students.json, the same Python re-implementation of
    the JS hash + LCG generates their expected tile. Normalised cross-correlation
    (NCC) is computed between the extracted tile and each candidate. The student
    with the highest NCC score is identified.

DEPENDENCIES
------------
    pip install opencv-python numpy scipy

USAGE
-----
    python watermark_decoder.py --image leaked_photo.jpg --students students.json
    python watermark_decoder.py --image leaked_photo.jpg --students students.json --verbose

RESEARCH NOTE
-------------
Normalised cross-correlation is preferred over Pearson correlation here because
it is invariant to affine brightness/contrast changes introduced by screen glare
and camera response curves. See Briechle & Hanebeck (2001), "Template matching
using fast normalized cross correlation."

Author : ExamPro AKG Research Team
Version: 1.0.0
License: MIT
"""

from __future__ import annotations
import argparse
import json
import sys
import os
import math
import struct
import numpy as np
import cv2
from scipy.signal import fftconvolve

# =============================================================================
# § 1  Constants — must mirror watermark_encoder.js exactly
# =============================================================================

TILE_SIZE    = 64          # Width and height of the repeating tile (pixels)
PIXEL_DELTA  = 4           # Green-channel perturbation magnitude (±4)
LCG_A        = 1664525     # LCG multiplier (Knuth)
LCG_C        = 1013904223  # LCG increment  (Knuth)
LCG_M        = 0x100000000 # LCG modulus = 2^32
FNV_PRIME    = 0x01000193  # FNV-1a 32-bit prime
FNV_OFFSET   = 0x811c9dc5  # FNV-1a 32-bit offset basis

# =============================================================================
# § 2  Python Mirror of JS Hash + PRNG Functions
# =============================================================================

def _fnv1a_32(text: str) -> int:
    """
    FNV-1a 32-bit hash — mirrors the low-word computation in computePayload().

    FNV-1a is chosen for its strong avalanche effect on short strings: a 1-bit
    change in the input flips ~16 bits in the output on average.

    Args:
        text: Input string.
    Returns:
        32-bit unsigned integer hash.
    """
    h = FNV_OFFSET
    encoded = text.encode('utf-16-le', errors='surrogatepass')
    for ch in (encoded[i] | (encoded[i+1] << 8) for i in range(0,len(encoded),2)):
        h ^= ch
        h = (h * FNV_PRIME) & 0xFFFFFFFF
    return h


def _djb2_32(text: str) -> int:
    """
    djb2 32-bit hash — mirrors the high-word computation in computePayload().

    djb2 uses a different mixing basis (multiply by 33, XOR char) which
    produces bit patterns independent of FNV-1a, ensuring the high and low
    words of the payload are uncorrelated.

    Args:
        text: Input string.
    Returns:
        32-bit unsigned integer hash.
    """
    h = 5381
    encoded = text.encode('utf-16-le', errors='surrogatepass')
    for ch in (encoded[i] | (encoded[i+1] << 8) for i in range(0,len(encoded),2)):
        # h = h * 33 ^ ch  (equivalent to JS: h = (Math.imul(h, 33) ^ ch) >>> 0)
        h = ((h * 33) ^ ch) & 0xFFFFFFFF
    return h


def compute_payload(student_uid: str, exam_id: str, hour_token: int) -> tuple[int, int]:
    """
    Replicates computePayload() from watermark_encoder.js.

    The identity string format MUST match the JS implementation:
        "{studentUID}|{examID}|{hourToken}"

    Args:
        student_uid: Student identifier string.
        exam_id    : Exam identifier string.
        hour_token : floor(Unix_ms / 3600000) at the time of the exam session.
    Returns:
        Tuple (lo, hi) — two 32-bit unsigned integers forming the 64-bit payload.
    """
    identity_str = f"{student_uid}|{exam_id}|{hour_token}"
    lo = _fnv1a_32(identity_str)
    hi = _djb2_32(identity_str)
    return lo, hi


def payload_bit(lo: int, hi: int, k: int) -> int:
    """
    Extracts the k-th bit (0-indexed) of the 64-bit payload (lo, hi).

    Args:
        lo: Low 32-bit word (bits 0–31).
        hi: High 32-bit word (bits 32–63).
        k : Bit index in [0, 63].
    Returns:
        0 or 1.
    """
    if k < 32:
        return (lo >> k) & 1
    else:
        return (hi >> (k - 32)) & 1


def generate_tile(lo: int, hi: int) -> np.ndarray:
    """
    Generates the 64×64 watermark tile as a NumPy array — Python mirror of
    generateTile() in watermark_encoder.js.

    The tile has shape (64, 64, 4) with dtype uint8. Only the green channel (index 1)
    carries the watermark signal; R and B equal the base grey level.

    The LCG seed is (lo XOR hi) — matching the JS implementation.

    Args:
        lo: Low 32-bit payload word.
        hi: High 32-bit payload word.
    Returns:
        RGBA tile as np.ndarray of shape (TILE_SIZE, TILE_SIZE, 4).
    """
    seed = (lo ^ hi) & 0xFFFFFFFF  # LCG initial seed
    tile = np.zeros((TILE_SIZE, TILE_SIZE, 4), dtype=np.uint8)

    for i in range(TILE_SIZE * TILE_SIZE):
        # LCG step — mirrors: s = ((Math.imul(1664525, s) + 1013904223) | 0) >>> 0
        seed = (LCG_A * seed + LCG_C) & 0xFFFFFFFF
        base_grey = int((seed / LCG_M) * 256) & 0xFF

        bit = payload_bit(lo, hi, i % 64)
        green_offset = PIXEL_DELTA if bit else -PIXEL_DELTA

        row, col = divmod(i, TILE_SIZE)
        tile[row, col, 0] = base_grey                                 # R
        tile[row, col, 1] = max(0, min(255, base_grey + green_offset))# G
        tile[row, col, 2] = base_grey                                 # B
        tile[row, col, 3] = 255                                       # A

    return tile


def tile_green_channel(lo: int, hi: int) -> np.ndarray:
    """
    Returns just the green channel of the generated tile as a float64 array
    normalised to [-1, 1]. Used for cross-correlation.

    Args:
        lo, hi: 32-bit payload words.
    Returns:
        np.ndarray of shape (TILE_SIZE, TILE_SIZE) with values in [-1, 1].
    """
    rgba = generate_tile(lo, hi)
    green = rgba[:, :, 1].astype(np.float64)
    # Normalise: map [0, 255] → [-1, 1]
    green = (green - 127.5) / 127.5
    return green

# =============================================================================
# § 3  Screen Detection & Perspective Correction
# =============================================================================

def detect_screen_region(image: np.ndarray, verbose: bool = False) -> np.ndarray | None:
    """
    Detects the rectangular screen region in a photo using Canny edge detection
    and contour analysis.

    Algorithm:
        1. Convert to greyscale and apply Gaussian blur to reduce sensor noise.
        2. Canny edge detection with auto-thresholds (Otsu-derived).
        3. Morphological closing to connect broken screen-border edges.
        4. Find external contours and approximate each to a polygon.
        5. Keep the largest 4-vertex polygon (assumed to be the screen bezel).

    This approach is robust to typical office lighting conditions but may fail
    if the screen occupies < 20% of the frame or the background has strong edges.

    Args:
        image  : BGR image as np.ndarray.
        verbose: If True, displays intermediate edge-detection result.
    Returns:
        4×2 array of corner coordinates (float32) in pixel space, or None.
    """
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(grey, (5, 5), 0)

    # Otsu-derived Canny thresholds (works well for screen-capture scenarios)
    otsu_thresh, _ = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    canny = cv2.Canny(blurred, otsu_thresh * 0.5, otsu_thresh)

    # Morphological closing to bridge gaps in screen border
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closed = cv2.morphologyEx(canny, cv2.MORPH_CLOSE, kernel)

    if verbose:
        cv2.imshow("Canny Edges", closed)
        cv2.waitKey(500)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)

    for contour in contours[:10]:  # check only the 10 largest contours
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        if len(approx) == 4 and cv2.contourArea(approx) > 10000:
            # Order corners: top-left, top-right, bottom-right, bottom-left
            corners = approx.reshape(4, 2).astype(np.float32)
            return _order_corners(corners)

    return None


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """
    Orders 4 corner points as [top-left, top-right, bottom-right, bottom-left].
    Required by cv2.getPerspectiveTransform.

    Args:
        pts: Array of shape (4, 2).
    Returns:
        Ordered array of shape (4, 2).
    """
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]  # top-left: smallest sum
    rect[2] = pts[np.argmax(s)]  # bottom-right: largest sum
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]  # top-right: smallest diff
    rect[3] = pts[np.argmax(diff)]  # bottom-left: largest diff
    return rect


def correct_perspective(image: np.ndarray, corners: np.ndarray,
                         target_w: int = 1920, target_h: int = 1080) -> np.ndarray:
    """
    Applies a projective (perspective) transform to warp the detected screen
    region to a canonical upright rectangle.

    Uses cv2.getPerspectiveTransform which computes the exact 3×3 homography
    matrix from 4 point correspondences, then cv2.warpPerspective applies it.

    Args:
        image   : Source BGR image.
        corners : Ordered 4×2 corner array from detect_screen_region().
        target_w: Output width  (default 1920 — full HD).
        target_h: Output height (default 1080 — full HD).
    Returns:
        Perspective-corrected BGR image of size (target_h, target_w).
    """
    dst_corners = np.array([
        [0,          0         ],
        [target_w-1, 0         ],
        [target_w-1, target_h-1],
        [0,          target_h-1],
    ], dtype=np.float32)

    M = cv2.getPerspectiveTransform(corners, dst_corners)
    warped = cv2.warpPerspective(image, M, (target_w, target_h),
                                  flags=cv2.INTER_LANCZOS4)
    return warped

# =============================================================================
# § 4  High-Pass Filtering & Tile Extraction
# =============================================================================

def high_pass_filter(image: np.ndarray, blur_kernel: int = 65) -> np.ndarray:
    """
    Isolates the high-frequency watermark signal using a Difference-of-Gaussians
    (DoG) approximation: subtract Gaussian-blurred image from original.

    Theory:
        f_hp(x,y) = f(x,y) − f(x,y) * G_σ(x,y)
    where G_σ is a Gaussian kernel with σ ≈ blur_kernel/6.

    This removes low-frequency exam content (text blocks, solid background panels)
    while preserving the ±4 pixel-level green-channel modulation of the watermark.

    Args:
        image      : Perspective-corrected BGR image.
        blur_kernel: Gaussian kernel size (must be odd). Larger values remove
                     lower frequencies; 65 covers text at typical exam font sizes.
    Returns:
        High-pass filtered image (float32, values centred near 0).
    """
    if blur_kernel % 2 == 0:
        blur_kernel += 1  # ensure odd
    img_f = image.astype(np.float32)
    blurred = cv2.GaussianBlur(img_f, (blur_kernel, blur_kernel), 0)
    high_pass = img_f - blurred
    return high_pass


def extract_watermark_tile(hp_image: np.ndarray) -> np.ndarray:
    """
    Extracts and averages tiled copies of the 64×64 watermark from the
    high-pass filtered image to improve SNR.

    The JS encoder tiles the watermark starting from (0,0). We average all
    non-overlapping TILE_SIZE × TILE_SIZE blocks across the image centre, which:
        - Suppresses AWGN camera noise by factor √(N_blocks)
        - Coherently adds the watermark signal (constructive averaging)
        - Avoids screen edges where the tile is clipped or compressed

    For a 1920×1080 image, we have floor(1920/64)=30 × floor(1080/64)=16 = 480
    blocks, giving an effective SNR improvement of ~√480 ≈ 22× over a single tile.

    Args:
        hp_image: High-pass filtered float32 image of shape (H, W, 3).
    Returns:
        Averaged green-channel tile as float32 array of shape (TILE_SIZE, TILE_SIZE).
    """
    H, W = hp_image.shape[:2]
    green = hp_image[:, :, 1]  # green channel carries the signal

    # Collect all full 64×64 blocks
    blocks = []
    for row in range(0, H - TILE_SIZE + 1, TILE_SIZE):
        for col in range(0, W - TILE_SIZE + 1, TILE_SIZE):
            block = green[row:row+TILE_SIZE, col:col+TILE_SIZE]
            blocks.append(block)

    if not blocks:
        raise ValueError("Image too small to extract any 64×64 tiles.")

    # Average across all blocks (SNR ∝ √N per central limit theorem)
    avg_tile = np.mean(blocks, axis=0).astype(np.float32)
    return avg_tile

# =============================================================================
# § 5  Cross-Correlation Matching
# =============================================================================

def normalised_cross_correlation(a: np.ndarray, b: np.ndarray) -> float:
    """
    Computes the normalised cross-correlation (NCC) between two 2D arrays.

    NCC(a, b) = Σ[(a−ā)(b−b̄)] / (σ_a × σ_b × N)

    NCC is invariant to affine brightness transformations (a' = αa + β),
    which is important because screen photos suffer from glare, gamma encoding,
    and camera exposure variation.

    NCC ∈ [−1, 1]:
        1.0 = perfect positive correlation (correct student)
        0.0 = no correlation   (noise)
       −1.0 = perfect negative correlation (inverted pattern — should not occur)

    Args:
        a: Extracted tile from leaked photo (float32 or float64).
        b: Expected tile for a candidate student (float64).
    Returns:
        NCC score as a Python float in [−1, 1].
    """
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    a_zero = a - a.mean()
    b_zero = b - b.mean()
    denom = np.linalg.norm(a_zero) * np.linalg.norm(b_zero)
    if denom < 1e-12:
        return 0.0  # degenerate case — blank tile
    return float(np.sum(a_zero * b_zero) / denom)


def identify_student(extracted_tile: np.ndarray,
                     students: list[dict],
                     exam_id: str,
                     hour_token: int,
                     verbose: bool = False) -> dict:
    """
    Identifies the student whose watermark best matches the extracted tile via
    normalised cross-correlation over all candidate students.

    Args:
        extracted_tile: Float32 array of shape (64, 64) from extract_watermark_tile().
        students      : List of student dicts from students.json.
        exam_id       : Exam identifier (must match the original encoding).
        hour_token    : Hour token used during the exam (Unix_ms // 3600000).
        verbose       : Print per-student correlation scores.
    Returns:
        Dict with keys: name, uid, score (NCC in [0,1]), confidence (0–100%).
    """
    best_student = None
    best_score   = -2.0  # below minimum NCC

    for student in students:
        uid  = student["uid"]
        name = student["name"]

        # Generate the expected tile for this student
        lo, hi = compute_payload(uid, exam_id, hour_token)
        candidate_green = tile_green_channel(lo, hi)

        # Normalise extracted tile to same range for fair comparison
        extr_norm = extracted_tile.astype(np.float64)
        extr_norm = (extr_norm - extr_norm.mean()) / (extr_norm.std() + 1e-12)

        score = normalised_cross_correlation(extr_norm, candidate_green)

        if verbose:
            print(f"  [{uid}] {name}: NCC = {score:.4f}")

        if score > best_score:
            best_score   = score
            best_student = student

    accepted = best_student is not None and best_score >= 0.30
    return {'matched': accepted, 'name': best_student['name'] if accepted else None,
            'uid': best_student['uid'] if accepted else None, 'ncc_score': best_score,
            'status': 'candidate_match' if accepted else 'no_reliable_match'}

# =============================================================================
# § 6  Main Decoding Pipeline
# =============================================================================

def decode(image_path: str, students_path: str, exam_id: str,
           hour_token: int | None, verbose: bool = False) -> dict:
    """Original-scale baseline. A recorded session hour is required, not guessed."""
    from watermark_research import decode_array
    if hour_token is None:
        raise ValueError('Provide the recorded session hour token; arbitrary current-hour guessing is disabled')
    image = cv2.imread(image_path)
    if image is None:
        raise FileNotFoundError(f'Cannot load image: {image_path}')
    with open(students_path) as stream:
        students = json.load(stream)
    candidates = [{**student, 'exam_id': exam_id, 'hour_token': hour_token} for student in students]
    return decode_array(image, candidates)

# =============================================================================
# § 7  CLI Entry Point
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="ExamPro AKG — Forensic Watermark Decoder",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument("--image",    required=True,  help="Path to the leaked photo (JPEG/PNG)")
    parser.add_argument("--students", required=True,  help="Path to students.json")
    parser.add_argument("--exam-id",  default="EXAM-CS101-2024",
                        help="Exam ID used during watermark encoding (default: EXAM-CS101-2024)")
    parser.add_argument("--hour-token", type=int, default=None,
                        help="Hour token (Unix_ms//3600000) for the exam session. "
                             "Required: use the recorded session hour.")
    parser.add_argument("--verbose",  action="store_true", help="Show per-student NCC scores")
    args = parser.parse_args()

    try:
        result = decode(
            image_path   = args.image,
            students_path= args.students,
            exam_id      = args.exam_id,
            hour_token   = args.hour_token,
            verbose      = args.verbose,
        )
    except (FileNotFoundError, ValueError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
