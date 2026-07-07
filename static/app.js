/* JanMat citizen portal */

/* ---- auth guard: citizens (and MPs previewing) must be logged in ---- */
let currentUser = null;
requireRole(null).then(async (u) => {
  if (!u) return;
  currentUser = u;
  renderUserChip(document.querySelector("header.site nav"), u);
  // populate village selector; preselect the citizen's registered village
  try {
    const vs = await (await fetch("/api/villages")).json();
    const sel = document.getElementById("villageSel");
    sel.innerHTML += vs.map(v => `<option value="${v.id}">${v.name} (${v.mandal})</option>`).join("");
    if (u.village_id) sel.value = u.village_id;
  } catch { /* selector stays AI-detect only */ }
  loadMySubmissions();
});

/* ---- track your requests (problem lifecycle) ---- */
const STATUS_LABEL = {
  received: "Received", in_progress: "In progress",
  resolved: "Solved — verify", confirmed: "Confirmed ✓", reopened: "Reopened",
};

async function loadMySubmissions() {
  const el = document.getElementById("myList");
  try {
    const res = await fetch("/api/my-submissions", { headers: authHeaders() });
    if (!res.ok) throw new Error();
    const subs = await res.json();
    if (!subs.length) { el.innerHTML = `<p class="muted">${I18N[lang].none_yet}</p>`; return; }
    el.innerHTML = subs.map(renderMyItem).join("");
    el.querySelectorAll("[data-confirm]").forEach(b =>
      b.addEventListener("click", () => confirmSolved(b.dataset.sid, b.dataset.confirm === "yes", b)));
  } catch {
    el.innerHTML = `<p class="muted">Could not load your requests.</p>`;
  }
}

function stepper(status) {
  const steps = ["received", "in_progress", "resolved", "confirmed"];
  const idx = status === "reopened" ? 1 : steps.indexOf(status);
  return `<div class="stepper">` + steps.map((s, i) => {
    const cls = i < idx ? "done" : (i === idx ? "now" : "");
    const lbl = { received: "Received", in_progress: "In progress", resolved: "Solved", confirmed: "Confirmed" }[s];
    return `<span class="st ${cls}">${lbl}</span>` + (i < steps.length - 1 ? `<span class="ln"></span>` : "");
  }).join("") + `</div>`;
}

function renderMyItem(s) {
  const t = I18N[lang];
  return `<div class="feed-item">
    <div style="display:flex; justify-content:space-between; gap:10px; align-items:center; flex-wrap:wrap">
      <div style="font-weight:700; font-size:.92rem">${esc(s.summary)}</div>
      <span class="status-pill ${esc(s.status)}">${STATUS_LABEL[s.status] || s.status}</span>
    </div>
    ${stepper(s.status)}
    <div class="row">
      <span class="pill ${esc(s.category)}">${esc(s.category)}</span>
      ${s.village ? `<span>📍 ${esc(s.village)}</span>` : ""}
      <span>${esc((s.timestamp || "").slice(0, 10))}</span>
    </div>
    ${s.status === "resolved" ? `
      <div style="margin-top:8px">
        <div class="muted" style="margin-bottom:6px">${t.verify_q}</div>
        <button class="act-btn solid" data-confirm="yes" data-sid="${esc(s.id)}">${t.yes_solved}</button>
        <button class="act-btn danger" data-confirm="no" data-sid="${esc(s.id)}" style="margin-left:6px">${t.not_solved}</button>
      </div>` : ""}
  </div>`;
}

async function confirmSolved(sid, solved, btn) {
  btn.disabled = true;
  try {
    const res = await fetch(`/api/submissions/${sid}/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({ solved }),
    });
    if (!res.ok) { const d = await res.json(); throw new Error(d.detail || res.statusText); }
    loadMySubmissions();
  } catch (e) {
    btn.disabled = false;
    alert("Could not save: " + e.message);
  }
}

const I18N = {
  en: {
    nav_submit: "Submit", nav_dash: "MP Dashboard",
    title: "Share a development need",
    hint: "Type, speak, or attach a photo — in any language. Mention your village name so we can map it.",
    placeholder: "Example: Our village Yellandu has no high school. Children travel 12 km every day...",
    speak: "Speak", photo: "Photo", submit: "Submit to MP's office",
    how_title: "How your voice is used",
    how_body: "Every submission is translated, categorised and mapped by AI. The MP's dashboard combines all voices with school, health, water and road data to rank which works matter most. You can also WhatsApp your request — it lands in the same system.",
    listening: "Listening… speak now", analyzing: "AI is reading your submission…",
    thanks: "Thank you! Your request was recorded and analysed:",
    understood: "What we understood", village: "Village", urgency: "Urgency",
    photo_seen: "Photo analysis",
    loc_label: "Location / village", cat_label: "Category of problem",
    track_title: "Track your requests",
    track_hint: "When the MP marks a request solved, please verify it — the problem is only closed after you confirm.",
    yes_solved: "✓ Yes, it is solved", not_solved: "✗ Not solved yet",
    verify_q: "The MP's office marked this solved. Is the problem really solved?",
    none_yet: "No requests yet — submit one above.",
  },
  hi: {
    nav_submit: "भेजें", nav_dash: "सांसद डैशबोर्ड",
    title: "विकास की ज़रूरत बताइए",
    hint: "किसी भी भाषा में लिखें, बोलें या फोटो भेजें। गाँव का नाम ज़रूर बताएं।",
    placeholder: "उदाहरण: हमारे गाँव में हाई स्कूल नहीं है। बच्चे रोज़ 12 किमी जाते हैं...",
    speak: "बोलें", photo: "फोटो", submit: "सांसद कार्यालय को भेजें",
    how_title: "आपकी आवाज़ का उपयोग कैसे होता है",
    how_body: "हर संदेश AI द्वारा अनुवादित, वर्गीकृत और मैप किया जाता है। सांसद का डैशबोर्ड सभी आवाज़ों को स्कूल, स्वास्थ्य, पानी और सड़क के आंकड़ों से जोड़कर प्राथमिकता तय करता है।",
    listening: "सुन रहे हैं… बोलिए", analyzing: "AI आपका संदेश पढ़ रहा है…",
    thanks: "धन्यवाद! आपका अनुरोध दर्ज और विश्लेषित हुआ:",
    understood: "हमने क्या समझा", village: "गाँव", urgency: "गंभीरता",
    photo_seen: "फोटो विश्लेषण",
    loc_label: "स्थान / गाँव", cat_label: "समस्या की श्रेणी",
    track_title: "अपने अनुरोध ट्रैक करें",
    track_hint: "जब सांसद कार्यालय समस्या को हल बताए, तो कृपया जाँच कर पुष्टि करें — आपकी पुष्टि के बाद ही समस्या बंद होती है।",
    yes_solved: "✓ हाँ, हल हो गई", not_solved: "✗ अभी हल नहीं हुई",
    verify_q: "सांसद कार्यालय ने इसे हल बताया है। क्या समस्या सच में हल हुई?",
    none_yet: "अभी कोई अनुरोध नहीं — ऊपर से भेजें।",
  },
  te: {
    nav_submit: "పంపండి", nav_dash: "MP డాష్‌బోర్డ్",
    title: "అభివృద్ధి అవసరాన్ని తెలియజేయండి",
    hint: "ఏ భాషలోనైనా టైప్ చేయండి, మాట్లాడండి లేదా ఫోటో పంపండి. మీ ఊరి పేరు తప్పక చెప్పండి.",
    placeholder: "ఉదాహరణ: మా ఊరిలో హై స్కూల్ లేదు. పిల్లలు రోజూ 12 కి.మీ. వెళ్తున్నారు...",
    speak: "మాట్లాడండి", photo: "ఫోటో", submit: "MP కార్యాలయానికి పంపండి",
    how_title: "మీ మాట ఎలా ఉపయోగపడుతుంది",
    how_body: "ప్రతి సందేశాన్ని AI అనువదించి, వర్గీకరించి, మ్యాప్ చేస్తుంది. MP డాష్‌బోర్డ్ అన్ని గొంతులను స్కూల్, ఆరోగ్యం, నీరు, రోడ్ల డేటాతో కలిపి ప్రాధాన్యతలను నిర్ణయిస్తుంది.",
    listening: "వినుటున్నాం… మాట్లాడండి", analyzing: "AI మీ సందేశాన్ని చదువుతోంది…",
    thanks: "ధన్యవాదాలు! మీ అభ్యర్థన నమోదు చేయబడింది:",
    understood: "మేము అర్థం చేసుకున్నది", village: "గ్రామం", urgency: "తీవ్రత",
    photo_seen: "ఫోటో విశ్లేషణ",
    loc_label: "ప్రాంతం / గ్రామం", cat_label: "సమస్య వర్గం",
    track_title: "మీ అభ్యర్థనలను ట్రాక్ చేయండి",
    track_hint: "MP కార్యాలయం సమస్య పరిష్కారమైందని గుర్తించినప్పుడు, దయచేసి నిర్ధారించండి — మీ నిర్ధారణ తర్వాతే సమస్య మూసివేయబడుతుంది.",
    yes_solved: "✓ అవును, పరిష్కారమైంది", not_solved: "✗ ఇంకా పరిష్కారం కాలేదు",
    verify_q: "MP కార్యాలయం దీన్ని పరిష్కరించినట్లు గుర్తించింది. సమస్య నిజంగా పరిష్కారమైందా?",
    none_yet: "ఇంకా అభ్యర్థనలు లేవు — పైన సమర్పించండి.",
  },
};
const SPEECH_LANG = { en: "en-IN", hi: "hi-IN", te: "te-IN" };
let lang = "en";

function applyLang() {
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const k = el.dataset.i18n;
    if (I18N[lang][k]) el.textContent = I18N[lang][k];
  });
  document.querySelectorAll("[data-i18n-ph]").forEach(el => {
    const k = el.dataset.i18nPh;
    if (I18N[lang][k]) el.placeholder = I18N[lang][k];
  });
  document.querySelectorAll("#langToggle button").forEach(b =>
    b.classList.toggle("on", b.dataset.lang === lang));
}
document.querySelectorAll("#langToggle button").forEach(b =>
  b.addEventListener("click", () => { lang = b.dataset.lang; applyLang(); loadMySubmissions(); }));

/* ---- voice input (browser speech recognition, multilingual) ---- */
const micBtn = document.getElementById("micBtn");
const micStatus = document.getElementById("micStatus");
let recognizing = false, recognition = null;

micBtn.addEventListener("click", () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { micStatus.textContent = "Voice input needs Chrome/Edge. Please type instead."; return; }
  if (recognizing) { recognition.stop(); return; }
  recognition = new SR();
  recognition.lang = SPEECH_LANG[lang];
  recognition.interimResults = true;
  recognition.continuous = true;
  const ta = document.getElementById("text");
  const base = ta.value ? ta.value + " " : "";
  recognition.onresult = (e) => {
    let finalText = "", interim = "";
    for (const r of e.results) (r.isFinal ? finalText += r[0].transcript : interim += r[0].transcript);
    ta.value = base + finalText + interim;
  };
  recognition.onstart = () => { recognizing = true; micBtn.classList.add("recording"); micStatus.textContent = I18N[lang].listening; };
  recognition.onend = () => { recognizing = false; micBtn.classList.remove("recording"); micStatus.textContent = ""; };
  recognition.onerror = (e) => { micStatus.textContent = "Mic error: " + e.error; };
  recognition.start();
});

/* ---- photo ---- */
let photoB64 = null, photoType = "image/jpeg";
document.getElementById("photo").addEventListener("change", (e) => {
  const f = e.target.files[0];
  if (!f) { photoB64 = null; document.getElementById("photoName").textContent = ""; return; }
  photoType = f.type || "image/jpeg";
  const reader = new FileReader();
  reader.onload = () => {
    photoB64 = reader.result.split(",")[1];
    document.getElementById("photoName").textContent = "✓ " + f.name;
  };
  reader.readAsDataURL(f);
});

/* ---- submit ---- */
const submitBtn = document.getElementById("submitBtn");
submitBtn.addEventListener("click", async () => {
  const text = document.getElementById("text").value.trim();
  const result = document.getElementById("result");
  if (!text && !photoB64) return;

  submitBtn.disabled = true;
  result.innerHTML = `<div class="notice"><span class="spinner"></span>${I18N[lang].analyzing}</div>`;
  try {
    const res = await fetch("/api/submissions", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        text, channel: "portal",
        image_b64: photoB64, image_media_type: photoType,
        village_id: document.getElementById("villageSel").value || null,
        category: document.getElementById("categorySel").value || null,
      }),
    });
    if (res.status === 401) { logout(); return; }
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    result.innerHTML = renderReceipt(data);
    document.getElementById("text").value = "";
    photoB64 = null;
    document.getElementById("photoName").textContent = "";
    document.getElementById("photo").value = "";
  } catch (err) {
    result.innerHTML = `<div class="notice err">⚠️ ${err.message}</div>`;
  } finally {
    submitBtn.disabled = false;
  }
});

function esc(s) { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; }

function renderReceipt(d) {
  const t = I18N[lang];
  return `<div class="card" style="border-left:5px solid var(--leaf)">
    <p style="margin-bottom:10px"><strong>✅ ${t.thanks}</strong></p>
    <p style="margin-bottom:6px"><em>"${esc(d.translated_text)}"</em></p>
    <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:10px">
      <span class="pill ${esc(d.category)}">${esc(d.category)}</span>
      ${d.village ? `<span class="pill">${t.village}: ${esc(d.village)}</span>` : ""}
      <span class="urgency u${d.urgency}">${t.urgency}: ${d.urgency}/5</span>
      <span class="muted">(${esc(d.language)} → English)</span>
    </div>
    <p class="muted" style="margin-top:8px">${t.understood}: ${esc(d.summary)}</p>
    ${d.photo_observations ? `<p class="muted" style="margin-top:4px">📷 ${t.photo_seen}: ${esc(d.photo_observations)}</p>` : ""}
  </div>`;
}

applyLang();
