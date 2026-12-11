"""Trial examination policy. Detection thresholds still require real-user calibration."""
MAX_VIOLATIONS = 3
GAZE_GRACE_SECONDS = 1.25
FACE_ABSENCE_SECONDS = 2.0
COUNTED_TYPES = frozenset({'tab_switch', 'gaze_away', 'face_absent',
                           'multiple_persons', 'identity_mismatch', 'spoof_attempt', 'head_turn', 'head_tilt', 'phone_detected', 'laptop_detected', 'screen_detected', 'remote_detected'})
EVENT_METADATA = {
    'phone_detected': ('Phone visible in camera', 'coco_ssd_devices'),
    'laptop_detected': ('Laptop visible in camera', 'coco_ssd_devices'),
    'screen_detected': ('TV / screen visible in camera', 'coco_ssd_devices'),
    'remote_detected': ('Remote control visible in camera', 'coco_ssd_devices'),
    'tab_switch': ('Exam tab hidden', 'browser_visibility'),
    'head_turn': ('Head turned sideways', 'mediapipe_face_mesh'),
    'head_tilt': ('Head tilted vertically', 'mediapipe_face_mesh'),
    'gaze_away': ('Looking away (head-pose alert)', 'mediapipe_face_mesh'),
    'face_absent': ('Face absent', 'mediapipe_face_mesh'),
    'multiple_persons': ('Multiple faces detected', 'mediapipe_face_mesh'),
    'identity_mismatch': ('Face identity mismatch', 'face_api_identity'),
    'spoof_attempt': ('Possible liveness issue', 'face_api_liveness'),
    'identity_unavailable': ('Identity check unavailable', 'face_api_identity'),
    'eyes_closed': ('Eyes closed (not counted)', 'mediapipe_face_mesh'),
    'module_unavailable': ('Monitoring unavailable', 'camera_setup'),
}
SOURCE_LABELS = {'coco_ssd_devices':'Local COCO-SSD device detector', 'browser_visibility':'Browser visibility event',
                 'mediapipe_face_mesh':'MediaPipe facial landmarks',
                 'face_api_identity':'Face-api identity comparison',
                 'face_api_liveness':'Face-api liveness heuristic',
                 'camera_setup':'Camera / monitoring setup',
                 'legacy_unspecified':'Not recorded (older event)'}


def public_policy():
    return {'max_violations': MAX_VIOLATIONS, 'gaze_grace_seconds': GAZE_GRACE_SECONDS,
            'face_absence_seconds': FACE_ABSENCE_SECONDS, 'counted_types': sorted(COUNTED_TYPES),
            'device_score_threshold': .65, 'device_grace_seconds': 1.25, 'device_repeat_seconds': 5,
            'event_labels': {key:value[0] for key,value in EVENT_METADATA.items()}}
