/** Migration adapter for the existing page controllers. All persistence is local REST/SQLite.
 * Names mirror the former page API so layouts and renderers can be retained.
 */
const api = window.ExamAPI;
let currentUser = null;
const listeners = new Set();
const decode = value => {
    if (typeof value !== 'string') return value;
    const el = document.createElement('textarea'); el.innerHTML = value; return el.value;
};
// Legacy templates use innerHTML. Encode text at this boundary; writes decode once.
const escapeText = value => value.replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const timestamps = new Set(['createdAt','updatedAt','lastLogin','submittedAt','timestamp','startTime','endTime','biometricConsentAt']);
function view(value, key = '') {
    if (timestamps.has(key) && value) {
        const dt = new Date(value);
        if (!Number.isNaN(dt.getTime())) return {seconds: dt.getTime()/1000, toDate: () => dt};
    }
    if (typeof value === 'string') return escapeText(value);
    if (Array.isArray(value)) return value.map(v => view(v));
    if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k,v]) => [k,view(v,k)]));
    return value;
}
function raw(value) {
    if (typeof value === 'string') return decode(value);
    if (Array.isArray(value)) return value.map(raw);
    if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k,v]) => [k,raw(v)]));
    return value;
}
async function call(path, body) {
    const result = await api.request(path, body);
    if (!result.success) {
        const error = new Error(result.error || 'Request failed'); error.status=result.status; throw error;
    }
    return result;
}
function userModel(user) { return user ? {...user, uid:user.id, displayName:user.name} : null; }
export const initializeApp = () => ({});
export const getFirestore = () => ({});
export const getAuth = () => ({get currentUser() { return currentUser; }});
export const getStorage = () => ({});
export const collection = (database, kind) => ({kind});
export const doc = (database, kind, id) => ({kind,id:String(id)});
export const where = (field,operator,value) => ({type:'where',field,operator,value});
export const orderBy = (field,direction='asc') => ({type:'order',field,direction});
export const limit = count => ({type:'limit',count});
export const query = (reference,...constraints) => ({...reference,constraints});
export const serverTimestamp = () => new Date().toISOString();
export const Timestamp = {fromDate:date => date.toISOString()};
export function onAuthStateChanged(auth, callback) {
    let active=true;
    api.me().then(result => {
        currentUser=userModel(result.success ? result.user : null);
        if (active) return callback(currentUser);
    }).catch(error => window.showToast?.(error.message,'error'));
    return () => { active=false; };
}
export async function signInWithEmailAndPassword(auth,email,password) {
    const result=await api.login(email,password);
    if (!result.success) throw new Error(result.error);
    currentUser=userModel(result.user); return {user:currentUser};
}
export async function signOut() {
    const result=await api.request('/api/auth/logout',{});
    if (!result.success && result.status!==401) throw new Error(result.error);
    currentUser=null; sessionStorage.removeItem('exampro_user');
}
export async function sendPasswordResetEmail() {
    throw new Error('Email reset is not configured. Contact your administrator.');
}
export async function createUserWithEmailAndPassword() {
    throw new Error('Use the registration form to create a complete student account.');
}
export async function updateProfile() { throw new Error('Use the profile form.'); }
function endpoint(ref) { return `/api/data/${encodeURIComponent(ref.kind)}${ref.id ? '/'+encodeURIComponent(ref.id) : ''}`; }
export async function getDocs(ref) {
    const result=await call(endpoint(ref));
    let records=result.records;
    for (const rule of ref.constraints || []) {
        if (rule.type==='where') records=records.filter(r => rule.operator==='==' && r[rule.field]===rule.value);
        if (rule.type==='order') records.sort((a,b) => String(a[rule.field] ?? '').localeCompare(String(b[rule.field] ?? ''))*(rule.direction==='desc' ? -1 : 1));
        if (rule.type==='limit') records=records.slice(0,rule.count);
    }
    const docs=records.map(record => ({id:String(record.id),data:() => view(record),exists:() => true}));
    return {docs,size:docs.length,empty:!docs.length,forEach:fn=>docs.forEach(fn)};
}
export async function getDoc(ref) {
    const snap=await getDocs(ref);
    return snap.docs[0] || {id:ref.id,exists:()=>false,data:()=>undefined};
}
export function onSnapshot(ref,callback,onError) {
    let active=true, busy=false, previous='';
    async function refresh() {
        if (!active || busy) return;
        busy=true;
        try {
            const snap=await getDocs(ref);
            const signature=JSON.stringify(snap.docs.map(d => d.data()));
            if (active && signature!==previous) { previous=signature; callback(snap); }
        } catch (error) {
            if (active) (onError || (e => window.showToast?.(e.message,'error')))(error);
        } finally { busy=false; }
    }
    const stop=() => { active=false; clearInterval(timer); listeners.delete(refresh); };
    const timer=setInterval(refresh,15000);
    listeners.add(refresh); refresh();
    window.addEventListener('pagehide',stop,{once:true}); return stop;
}
async function save(ref,data,merge=false) {
    const result=await call(endpoint(ref),{data:raw(data),merge});
    for (const refresh of listeners) refresh();
    return {id:result.id};
}
export const addDoc = (ref,data) => save(ref,data);
export const setDoc = (ref,data,options={}) => save(ref,data,!!options.merge);
export const updateDoc = (ref,data) => save(ref,data,true);
export async function deleteDoc(ref) {
    await call(endpoint(ref),{operation:'delete'});
    for (const refresh of listeners) refresh();
}
// Remote uploads are intentionally not part of the local migration.
export const ref = () => { throw new Error('Remote uploads are disabled.'); };
export const uploadBytes = async () => { throw new Error('Remote uploads are disabled.'); };
export const getDownloadURL = async () => { throw new Error('Remote uploads are disabled.'); };
