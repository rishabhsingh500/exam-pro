/* Local COCO-SSD inference. These are object labels, not proof of cheating.
 * Camera bodies/tablets are not classes in this model and are not claimed supported.
 */
(function (global) {
    'use strict';
    const TYPES = {'cell phone':'phone_detected', laptop:'laptop_detected', tv:'screen_detected', remote:'remote_detected'};
    function createTracker({threshold = .65, graceSeconds = 1.25, repeatSeconds = 5} = {}) {
        let type = null, since = null, lastSeen = null, lastAlert = -Infinity;
        return {
            observe(predictions, now) {
                const candidates = predictions.filter(p => TYPES[p.class] && Number.isFinite(p.score) && p.score >= threshold);
                candidates.sort((a,b) => b.score - a.score);
                const best = candidates[0];
                if (!best) { type = null; since = null; lastSeen = null; return null; }
                if (type !== best.class || lastSeen === null || now - lastSeen > 2000) {
                    type = best.class; since = now;
                }
                lastSeen = now;
                if (now - since < graceSeconds * 1000 || now - lastAlert < repeatSeconds * 1000) return null;
                lastAlert = now;
                return {type:TYPES[best.class], object:best.class, metrics:{
                    detection_score:best.score, object_count:candidates.length,
                    observed_seconds:(now-since)/1000, threshold_seconds:graceSeconds
                }};
            }
        };
    }
    let generation = 0, timer = null, model = null;
    function stop() {
        generation++;
        clearTimeout(timer); timer = null;
        // An in-flight inference owns the model until its finally block runs.
        if (model && !model.busy) { model.detector.dispose(); model = null; }
    }
    async function start(video, options = {}) {
        stop();
        const run = generation;
        const tracker = createTracker(options);
        options.onStatus?.('Loading local phone/device model…');
        if (!global.cocoSsd || !global.tf) throw new Error('Local device model scripts are unavailable.');
        await global.tf.ready();
        const detector = await global.cocoSsd.load({base:'lite_mobilenet_v2', modelUrl:'assets/devices/model.json'});
        if (run !== generation) { detector.dispose(); return; }
        const owner = {detector, busy:false}; model = owner;
        options.onStatus?.('Device monitoring active: phone, laptop, TV/screen, remote. Cameras/tablets unsupported.');
        async function tick() {
            if (run !== generation) return;
            owner.busy = true;
            const started = performance.now();
            try {
                if (!video.srcObject?.active) throw new Error('Camera stream ended.');
                if (video.readyState >= 2 && video.videoWidth) {
                    const predictions = await detector.detect(video, 20, options.threshold || .65);
                    if (run !== generation) return;
                    const event = tracker.observe(predictions, performance.now());
                    if (event) {
                        event.metrics.inference_ms = performance.now() - started;
                        options.onWarning?.(event.type, event.object, event.metrics);
                    }
                }
            } catch (error) {
                if (run === generation) {
                    options.onStatus?.('Device monitoring unavailable: ' + error.message);
                    options.onUnavailable?.(error.message);
                    stop();
                }
            } finally {
                owner.busy = false;
                if (run !== generation) {
                    detector.dispose();
                    if (model === owner) model = null;
                } else timer = setTimeout(tick, 500);
            }
        }
        timer = setTimeout(tick, 0);
    }
    global.DeviceMonitor = {start, stop, createTracker};
})(window);
