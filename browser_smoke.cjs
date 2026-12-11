/** Optional end-to-end check: NODE_PATH=<playwright install> node browser_smoke.cjs.
 * Creates its own temporary database and stops its own server when finished.
 */
const {chromium} = require('playwright');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const assert = require('node:assert/strict');
const delay = ms => new Promise(resolve => setTimeout(resolve,ms));
(async () => {
    const temporary = fs.mkdtempSync(path.join(os.tmpdir(),'exampro-browser-'));
    const port = await new Promise(resolve => {const s=net.createServer();s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p));});});
    const base=`http://127.0.0.1:${port}`;
    const child=spawn(process.env.PYTHON || 'python3',['-u','server.py','--demo'],{cwd:__dirname,
        env:{...process.env,EXAMPRO_DB:path.join(temporary,'browser.db'),EXAMPRO_PORT:String(port)}});
    let logs='';child.stdout.on('data',x=>logs+=x);child.stderr.on('data',x=>logs+=x);
    let browser;
    try {
        for (let i=0;i<100;i++) {try {if ((await fetch(base+'/api/health')).ok) break;}catch {} await delay(100);}
        const executablePath=process.env.CHROME_BIN || (process.platform==='darwin' ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' : undefined);
        browser=await chromium.launch({headless:true,executablePath});
        const errors=[];
        const context=await browser.newContext({viewport:{width:1440,height:1000}});
        const page=await context.newPage();
        page.on('pageerror',error=>errors.push(error.message));
        await page.goto(base+'/login.html');
        await page.locator('input[value="staff"]').check();
        await page.locator('#email').fill('admin@akg.edu');
        await page.locator('#password').fill('admin123');
        await page.locator('#loginBtn').click();
        await page.waitForURL('**/admin.html');
        await page.waitForFunction(()=>document.body.classList.contains('admin-verified'));
        await page.locator('#loader').waitFor({state:'hidden'});
        await page.evaluate(()=>window.openTestModal());
        await page.locator('#t_title').fill('Browser workflow exam');
        await page.locator('#t_subject').fill('Integration');
        await page.locator('#t_isActive').check();
        for (const n of [1,2]) {
            await page.locator(`#q${n}_text`).fill(`Question ${n}: choose B`);
            for (const [i,label] of ['A','B','C','D'].entries()) await page.locator(`#q${n}_opt${i}`).fill(label);
            await page.locator(`#r${n}_1`).check();
        }
        await page.locator('#saveTestBtn').click();
        await page.locator('#testModal').waitFor({state:'hidden'});
        const exam=await page.evaluate(async()=> (await ExamAPI.request('/api/data/tests')).records.find(t=>t.title==='Browser workflow exam'));
        assert.ok(exam,'Admin UI saved an exam');
        await page.evaluate(()=>window.handleLogout());
        await page.waitForURL('**/login.html');
        await page.goto(base+'/register.html');
        if (process.env.CHECK_MODELS==='1') { await page.evaluate(()=>FaceVerify.loadModels()); console.log('PASS: actual face model weights loaded.'); }
        await page.locator('#name').fill('Browser Student');
        await page.locator('#registerNumber').fill('BROWSER001');
        await page.locator('#email').fill('browser@example.com');
        await page.locator('#step1 button.btn-next').click();
        await page.locator('#college').fill('AKGEC');
        await page.locator('#course').selectOption('BTech');
        await page.locator('#branch').selectOption('CSE');
        await page.locator('#department').fill('Computer Science');
        await page.locator('#section').selectOption('1');
        await page.locator('#year').selectOption('4th Year');
        await page.locator('#step2 button.btn-next').click();
        await page.locator('#password').fill('browser-pass-123');
        await page.locator('#confirmPassword').fill('browser-pass-123');
        await page.locator('#termsCheck').check();
        await page.getByRole('button',{name:'Create account without a face template'}).click();
        await page.waitForURL('**/dashboard.html');
        await page.locator('#loader').waitFor({state:'hidden'});
        assert.match(await page.locator('#sidebarName').innerText(),/Browser Student/);
        await page.goto(base+'/test.html');
        await page.locator('.test-card-full').filter({hasText:'Browser workflow exam'}).click();
        await page.locator('.btn-start').click();
        await page.locator('#testTakingView.active').waitFor();
        fs.mkdirSync(path.join(__dirname,'test-artifacts'),{recursive:true});
        const watermarkImage=await page.locator('.question-card').screenshot({path:path.join(__dirname,'test-artifacts','exam-policy-preview.png')});
        const adminContext=await browser.newContext();
        const adminPage=await adminContext.newPage(); await adminPage.goto(base+'/login.html');
        const forensic=await adminPage.evaluate(async image => {
            await ExamAPI.login('admin@akg.edu','admin123');
            return await ExamAPI.analyzeLeakedPhoto(image);
        },watermarkImage.toString('base64'));
        if (process.env.CHECK_WATERMARK==='1') assert.equal(forensic.analysis?.matched,false,'A brand-only ExamPro watermark must not fabricate session attribution.');
        await adminContext.close();

        await page.locator('.option').nth(1).click();
        await page.locator('#nextBtn').click();
        await page.locator('.option').nth(1).click();
        await page.locator('#submitFinalBtn').click();
        await page.locator('#submitConfirm button').filter({hasText:'Submit Now'}).click();
        await page.waitForURL('**/result.html?resultId=*');
        await page.locator('#loader').waitFor({state:'hidden'});
        assert.match(await page.locator('#latestResultSection').innerText(),/100%/);
        await page.goto(base+'/profile.html');
        await page.locator('#loader').waitFor({state:'hidden'});
        assert.equal(await page.locator('#profileName').innerText(),'Browser Student');
        await page.setViewportSize({width:390,height:844});
        const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);
        if (overflow) console.error(await page.evaluate(()=>[...document.querySelectorAll('body *')].filter(el=>el.getBoundingClientRect().right>innerWidth+1).slice(0,8).map(el=>({tag:el.tagName,id:el.id,class:el.className,width:el.getBoundingClientRect().width,right:el.getBoundingClientRect().right}))));
        assert.equal(overflow,false,'Profile should fit a mobile viewport');
        if (process.env.CHECK_POLICY==='1') {
            const policyContext=await browser.newContext();
            const policyPage=await policyContext.newPage();
            policyPage.on('pageerror',error=>errors.push(error.message));
            await policyPage.goto(base+'/login.html');
            await policyPage.evaluate(async()=>{
                const email='policy@example.com',password='policy-pass-123';
                await ExamAPI.register({name:'Policy Trial',email,password});
                await ExamAPI.login(email,password);
            });
            await policyPage.goto(base+'/test.html');
            await policyPage.locator('.test-card-full').filter({hasText:'Browser workflow exam'}).click();
            await policyPage.locator('.btn-start').click();
            await policyPage.locator('#testTakingView.active').waitFor();
            assert.equal(await policyPage.locator('.exam-assistance-notice, #visibleExamWatermark, #sessionMarker').count(),0);
            assert.equal(await policyPage.locator('#examproWatermark').count(),1);
            await policyPage.locator('.option').nth(1).click();
            for (let strike=1;strike<=3;strike++) {
                const saved=policyPage.waitForResponse(r=>r.url().endsWith('/api/proctor/violation') && r.request().postDataJSON()?.type==='tab_switch');
                await policyPage.evaluate(()=>{
                    Object.defineProperty(document,'hidden',{configurable:true,value:false});
                    document.dispatchEvent(new Event('visibilitychange'));
                    Object.defineProperty(document,'hidden',{configurable:true,value:true});
                    document.dispatchEvent(new Event('visibilitychange'));
                });
                const data=await (await saved).json();
                assert.equal(data.violation_count,strike);
                assert.equal(data.terminated,strike===3);
                if (strike<3) {
                    await policyPage.locator('#cheatWarning.show').waitFor();
                    await policyPage.locator('#cheatWarning .btn-continue').click();
                }
            }
            await policyPage.waitForURL('**/result.html?resultId=*');
            await policyPage.locator('#loader').waitFor({state:'hidden'});
            assert.match(await policyPage.locator('#latestResultSection').innerText(),/violation limit reached/);
            const result=await policyPage.evaluate(async()=> (await ExamAPI.getResults()).results[0]);
            assert.equal(result.score,5);assert.ok(result.termination_reason);
            await policyContext.close();
            console.log('PASS: visible ExamPro watermark, no identity markers, two warnings and automatic third-strike termination with saved-answer grading.');
        }
        assert.deepEqual(errors,[],`Browser errors: ${errors.join('; ')}`);
        if (process.env.CHECK_EVENT_LABELS==='1') {
            const reportContext=await browser.newContext();
            const reportPage=await reportContext.newPage();
            await reportPage.goto(base+'/login.html');
            await reportPage.evaluate(async testId=>{
                await ExamAPI.register({name:'Mixed Event Fixture',email:'mixed-events@example.com',password:'mixed-pass-123'});
                await ExamAPI.login('mixed-events@example.com','mixed-pass-123');
                const started=await ExamAPI.startSession(testId);
                const session=started.session.session_id;
                await ExamAPI.logViolation(null,testId,'head_turn','warning','Sideways head movement',session,'mixed_fixture_1','mediapipe_face_mesh',{yaw_deg:35});
                await ExamAPI.logViolation(null,testId,'face_absent','warning','No face in frame',session,'mixed_fixture_2','mediapipe_face_mesh',{face_count:0});
                await ExamAPI.logViolation(null,testId,'tab_switch','warning','Exam tab hidden',session,'mixed_fixture_3','browser_visibility',{});
                await ExamAPI.login('admin@akg.edu','admin123');
            },exam.id);
            await reportPage.goto(base+'/admin.html');
            await reportPage.locator('.nav-item').filter({hasText:'Malpractice'}).click();
            await reportPage.waitForSelector('#malBody tr[data-event-type="head_turn"]');
            for (const [type,label,source] of [['head_turn','Head turned sideways','mediapipe_face_mesh'],
                     ['face_absent','Face absent','mediapipe_face_mesh'],['tab_switch','Exam tab hidden','browser_visibility']]) {
                const row=reportPage.locator(`#malBody tr[data-event-type="${type}"][data-event-source="${source}"]`).first();
                assert.match(await row.innerText(),new RegExp(label));
            }
            assert.equal(await reportPage.locator('#malBody').innerText().then(text=>text.includes('undefined switches')),false);
            await reportPage.locator('#section-malpractice .table-wrap').screenshot({path:path.join(__dirname,'test-artifacts','monitoring-report-preview.png')});
            await reportContext.close();
            console.log('PASS: distinct event labels, detector sources and measurements survive into the admin table.');
        }
        console.log('PASS: admin login/create exam, registration without camera, dashboard, denied-camera exam, server grading, result and profile.');
        await context.close();
    } catch (error) {console.error(logs.slice(-5000));throw error;}
    finally {if(browser) await browser.close();child.kill('SIGTERM');await new Promise(resolve=>child.once('exit',resolve));fs.rmSync(temporary,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exitCode=1;});
