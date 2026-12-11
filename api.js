/** Same-origin Python API client. The browser session lives in an HttpOnly cookie. */
(function (global) {
    'use strict';
    // Opening an HTML file directly cannot load ES modules or authenticate with the API.
    // Keep the browser on the local server instead of leaving an inert login form.
    if (global.location.protocol === 'file:') {
        const filename = global.location.pathname.split('/').pop();
        const pages = new Set(['index.html','login.html','register.html','dashboard.html','profile.html','test.html','result.html','admin.html','about.html']);
        global.location.replace('http://127.0.0.1:8000/' + (pages.has(filename) ? filename : 'login.html'));
        return;
    }
    async function request(path, payload) {
        try {
            const response = await fetch(path, {
                method: payload === undefined ? 'GET' : 'POST',
                credentials: 'same-origin',
                headers: payload === undefined ? {} : {'Content-Type': 'application/json'},
                body: payload === undefined ? undefined : JSON.stringify(payload)
            });
            const data = await response.json();
            if (response.status === 401) {
                sessionStorage.removeItem('exampro_user');
            }
            return {...data, status: response.status};
        } catch (error) {
            return {success: false, status: 0, error: 'Cannot reach the backend. Check that the server is running.'};
        }
    }
    try { sessionStorage.removeItem('exampro.watermarkDemoCapture'); } catch (_) {}
    const testPath = id => `/api/tests/${encodeURIComponent(id)}`;
    const api = {
        request,
        login: async (email, password) => {
            const data = await request('/api/auth/login', {email, password});
            // Remove legacy tokens; cached profile information never authorizes an action.
            localStorage.removeItem('exampro_token');
            localStorage.removeItem('exampro_user');
            if (data.success) sessionStorage.setItem('exampro_user', JSON.stringify(data.user));
            return data;
        },
        register: data => request('/api/auth/register', data),
        me: () => request('/api/auth/me'),
        getCurrentUser: () => {
            try { return JSON.parse(sessionStorage.getItem('exampro_user') || 'null'); }
            catch (_) { return null; }
        },
        logout: async () => {
            const result = await request('/api/auth/logout', {});
            if (result.success || result.status === 401) {
                sessionStorage.removeItem('exampro_user');
                global.location.href = 'login.html';
            }
            return result;
        },
        changePassword: (current, replacement) => request('/api/auth/password', {current_password: current, new_password: replacement}),
        getTests: () => request('/api/tests'),
        getTestQuestions: id => request(testPath(id)),
        startSession: id => request(`${testPath(id)}/start`, {}),
        saveAnswers: (id, sessionId, answers) => request(`${testPath(id)}/answers`, {session_id: sessionId, answers}),
        submitTest: (id, studentId, sessionId, answers, autoSubmitted = false) =>
            request(`${testPath(id)}/submit`, {session_id: sessionId, answers, auto_submitted: autoSubmitted}),
        getResults: () => request('/api/results'),
        getAnnouncements: () => request('/api/announcements'),
        logViolation: (studentId, testId, type, severity = 'warning', details = '', sessionId = '', eventId = null, source = null, metrics = {}) =>
            request('/api/proctor/violation', {test_id: testId, session_id: sessionId, type, severity, details, event_id: eventId, source, metrics}),
        getAdminStats: () => request('/api/admin/stats'),
        getMalpracticeLogs: () => request('/api/admin/malpractice'),
        analyzeLeakedPhoto: imageBase64 => request('/api/forensic/investigate', {image_base64: imageBase64})
    };
    global.ExamAPI = api;
    global.ExamChart = (target, options) => {
        if (!global.Chart) return null;
        global.Chart.getChart?.(target)?.destroy();
        return new global.Chart(target, options);
    };
})(window);
