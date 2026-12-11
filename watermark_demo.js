/* Controlled demonstration: render the existing question DOM at one pixel per CSS pixel.
 * html2canvas 1.4.1 is vendored locally under its MIT license. No watermark is
 * generated or added here: the exported card must already carry the exam texture.
 */
(function (global) {
    'use strict';
    async function downloadQuestion({card, button, status, sessionId, questionNumber}) {
        button.disabled = true;
        status.textContent = 'Preparing question PNG…';
        let objectUrl;
        try {
            if (!card || !card.style.backgroundImage.includes('data:image/png')) {
                throw new Error('The question watermark is not ready. Please try again.');
            }
            if (typeof global.html2canvas !== 'function') throw new Error('Screenshot tools could not load. Reload before starting a new demo.');
            if (document.fonts) await document.fonts.ready;
            for (const image of card.querySelectorAll('img')) {
                if (getComputedStyle(image).display === 'none') continue;
                if (!image.complete) await image.decode();
                if (!image.naturalWidth) throw new Error('The question image has not loaded. Please try again.');
                const url = new URL(image.currentSrc || image.src, location.href);
                if (!['data:', 'blob:'].includes(url.protocol) && url.origin !== location.origin) {
                    throw new Error('Use a question with a local image or text for this demo; external images cannot be captured reliably.');
                }
            }
            const bounds = card.getBoundingClientRect();
            if (Math.max(bounds.width, bounds.height) > 4096) throw new Error('This question is too large for the investigator. Use a shorter demo question.');
            const canvas = await global.html2canvas(card, {
                scale: 1, useCORS: false, allowTaint: false, logging: false,
                backgroundColor: getComputedStyle(document.body).backgroundColor
            });
            const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
            if (!blob || blob.size > 700000) throw new Error('This PNG exceeds 700 KB. Use a shorter question for the demo; do not resize the image.');
            // Keep only the latest opt-in demo capture in this tab, for review after admin login.
            let cached = false;
            try {
                sessionStorage.setItem('exampro.watermarkDemoCapture', canvas.toDataURL('image/png'));
                cached = true;
            } catch (_) { /* Download still works when browser storage is unavailable. */ }
            objectUrl = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = objectUrl;
            link.download = `exampro-demo-${String(sessionId).replace(/[^a-z0-9_-]/gi, '').slice(-12)}-q${Number(questionNumber)}.png`;
            document.body.append(link);
            link.click();
            link.remove();
            status.textContent = 'PNG prepared and download requested. Finish the test, then upload it in Admin → Malpractice → Forensic Watermark Investigator. Keep the file at its original size.' + (cached ? ' You can also sign in as admin in this same tab and choose Use last demo screenshot. This tab keeps only the latest demo image until you close it.' : '');
        } catch (error) {
            status.textContent = error.message || 'Could not capture the question. Please try again.';
        } finally {
            button.disabled = false;
            if (objectUrl) setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
        }
    }
    global.WatermarkDemo = {downloadQuestion};
})(window);
