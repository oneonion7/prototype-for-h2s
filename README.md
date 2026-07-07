# JanVoice AI — जनवॉइस · జనవాయిస్

AI-powered MP constituency development platform: citizens submit needs by voice, text,
photo or WhatsApp in any language; AI consolidates them into demand hotspots and
evidence-ranked priority works; projects are tracked in the open; and a problem only
closes when the citizen who raised it confirms it is solved.

See `ARCHITECTURE.md` for the full design, AI pipeline, and production scaling map.

## Deploy to Vercel (1 minute)

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Foneonion7%2Fprototype-for-h2s&env=GEMINI_API_KEY&envDescription=Free%20Gemini%20API%20key%20for%20the%20AI%20pipeline&envLink=https%3A%2F%2Faistudio.google.com%2Fapikey&project-name=janvoice-ai&repository-name=janvoice-ai)

Or import manually:

1. Open [vercel.com/new](https://vercel.com/new) and import **`oneonion7/prototype-for-h2s`**.
2. Keep all build settings at their defaults (`vercel.json` configures everything).
3. Add one environment variable: `GEMINI_API_KEY` — free key from
   [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
4. Click **Deploy**. The app serves at `https://<project>.vercel.app`.

Already wired for serverless: `api/index.py` ASGI entrypoint, rewrites + 60 s function
timeout in `vercel.json`, stateless HMAC login tokens (work across instances), and all
runtime writes redirected to `/tmp`.

**Hosted-demo behaviour (by design):** new submissions and status changes are ephemeral —
they live in the function's `/tmp` and reset on cold starts, while the 35 seeded voices
and demo accounts are always present (real persistence = the PostgreSQL upgrade in
`ARCHITECTURE.md` §8). The first **Generate ranking** click takes 30–60 s on the free
Gemini tier; if it times out once, click again.

## Quick start (local)

```powershell
cd janmat
pip install -r requirements.txt

# add your API key (either provider works)
copy .env.example .env      # then edit .env:
#   ANTHROPIC_API_KEY=...   (Claude, paid — platform.claude.com)  OR
#   GEMINI_API_KEY=...      (Gemini, FREE — aistudio.google.com/apikey)
# Claude is preferred if both are set. Gemini calls auto-retry and fall back
# across gemini-2.5-flash → 2.0-flash → 2.5-flash-lite when the free tier is busy.

uvicorn server:app --port 8000
```

## Pages

| Route | Page | Access |
|---|---|---|
| `/` | Landing — gradient hero, live animated stats | public |
| `/login` | Login / signup (role-based) | public |
| `/portal` | Citizen portal — voice/text/photo in EN/HI/TE, village+category, request tracker | logged in |
| `/dashboard` | GIS dashboard — hotspot map, global search, citizen voices, AI priority ranking | MP / officer / admin |
| `/projects` | Development projects — lifecycle, budgets, progress, staff transitions | logged in (staff edit) |
| `/analytics` | Charts — trends, sentiment, urgency, funnel, budget utilisation, satisfaction | staff |
| `/assistant` | RAG knowledge assistant — schemes/MPLADS/tenders with citations | logged in |
| `/admin` | Users, audit trail, data export, demo reset | admin |

**Demo accounts** — citizen: `citizen/demo123` · MP: `mp/mp123` ·
district officer: `officer/officer123` · admin: `admin/admin123`

## Feature map (spec → implementation)

- **Multilingual intake**: browser speech-to-text (te-IN/hi-IN/en-IN), text, photo (vision),
  Twilio-compatible WhatsApp webhook, optional GPS field
- **AI pipeline**: language detection → translation → categorisation → urgency (1–5) →
  sentiment → village geo-matching → photo observations → one-line summary
  (single structured-output call per submission; Pydantic-validated)
- **Recommendation engine**: demand (30) + objective need (30) + equity (20) + feasibility (20)
  → ranked works with cited evidence, funding-source suggestions, deprioritised list, key insight
- **Problem lifecycle**: received → in progress → resolved → **citizen-confirmed** (or reopened),
  full audit history, notifications on every transition
- **Projects module**: proposed/approved/in_progress/completed/cancelled, budget vs utilised,
  contractor, funding source, progress %
- **Notifications**: in-app bell for citizens and staff (submission received, accepted, solved,
  confirmed/reopened, project transitions); email/SMS/WhatsApp are integration points
- **Global search**: token-overlap ranking across complaints, projects, villages, knowledge docs
- **RAG assistant**: retrieval over 10 seeded policy docs (MPLADS, JJM, Samagra Shiksha, PMGSY,
  MGNREGA, IPHS, GFR tender rules, textile clusters, XV-FC, district plan) with citations
- **Security**: salted password hashes, bearer tokens, role-based access control on every
  endpoint, per-user rate limiting on AI endpoints, HTML-escaped rendering, audit log
- **Accessibility**: dark/light mode, responsive layout, semantic labels

## Demo script (4 minutes)

1. Landing page — the story in one screen; counters are live data.
2. Citizen portal (`citizen/demo123`): switch to తెలుగు, tap 🎤, speak a request
   (or paste `మా ఊరిలో రోడ్డు బాగోలేదు, వర్షం వస్తే బడికి వెళ్ళలేము — కొండపల్లి`).
   Show the instant AI receipt: translation, category, village, urgency.
3. Dashboard (`mp/mp123`): hotspot map → click Yellandu (red) → infrastructure profile
   vs citizen voices. Global search "water". Priority Works → **Generate ranking** —
   read the #1 rationale and the deprioritised vocational centre.
4. Close the loop: Accept → Mark solved on a voice; log in as citizen — bell shows the
   notification, tracker says "Solved — verify" → **✓ Yes, it is solved**.
5. Projects: move Yellandu high school to Approved; Analytics: budget + satisfaction;
   Assistant: "Which scheme should fund the Yellandu water problem?" — cited answer.

## WhatsApp intake (optional)

Point a Twilio WhatsApp sandbox at `POST /api/webhook/whatsapp` (form fields `Body`, `From`).
Simulate locally:

```powershell
curl -X POST http://localhost:8000/api/webhook/whatsapp -d "Body=hamare gaon me pani ki dikkat hai, Mylavaram" -d "From=+919999999999"
```
