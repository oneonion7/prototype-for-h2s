# JanVoice AI — Architecture & Pitch

**One line:** A multilingual AI platform that turns thousands of scattered citizen voices —
voice notes, WhatsApp messages, letters, photos — into a ranked, evidence-backed list of
development works an MP can fund tomorrow — and closes the loop only when citizens
confirm the work is actually done.

**Modules:** landing · citizen portal (voice/text/photo, EN/HI/TE) · GIS hotspot dashboard ·
AI priority ranking · development-project tracker · analytics · RAG knowledge assistant with
citations · notifications · global search · admin panel · 4 roles (citizen, MP, district
officer, admin) · dark mode.

---

## 1. The problem

An MP for a constituency of ~2 million people receives development requests through public
meetings, letters, social media, grievance portals and direct representations. Meanwhile the
local development plan contains dozens of competing proposed projects. Today there is **no
objective way** to:

- consolidate feedback arriving in 3+ languages across 5+ channels,
- spot that "no high school" was said 6 different ways in 4 different villages,
- weigh a plan proposal (a ₹180-lakh vocational centre in town) against what the demand and
  enrollment data actually say (school capacity gaps in villages 7–12 km from the nearest
  high school).

Decisions default to whoever shouted loudest, most recently, closest to the MP's office.

## 2. The solution

JanMat is a two-sided platform:

**Citizen side** — submit in Telugu, Hindi, English or a mix; by typing, speaking
(browser speech-to-text in the chosen language), attaching a photo, or messaging a WhatsApp
number. The citizen instantly gets back what the system understood, in a receipt card —
building trust that their voice was actually captured.

**MP side** — a live dashboard showing recurring themes, a demand-hotspot map, every raw
voice with its translation, and a one-click **AI priority ranking** that fuses four signals:

| Signal | Weight | Source |
|---|---|---|
| Citizen demand | 30 | Volume × urgency of matching submissions, across villages & channels |
| Objective need | 30 | Enrollment, travel distances, water coverage, outage hours, PHC access |
| Equity | 20 | SC/ST share, literacy, composite under-service of the benefiting villages |
| Feasibility | 20 | Cost per beneficiary, MPLADS eligibility, implementability |

Every recommendation cites its evidence ("14 education submissions across 6 villages; Yellandu's
nearest high school is 12.5 km; 42% SC/ST") so the ranking is **auditable, not oracular** —
the MP can defend it in a public meeting.

## 3. System architecture

```
 Citizens                       Backend (FastAPI)                    MP's office
┌───────────────┐   POST /api/submissions   ┌──────────────────┐
│ Web portal    │──────────────────────────▶│ Intake pipeline   │   ┌──────────────┐
│  · text       │                           │  Claude Opus 4.8  │   │ Dashboard    │
│  · voice (STT │   POST /api/webhook/      │  structured output│──▶│  · themes    │
│    in browser)│        whatsapp           │  ─ detect language│   │  · hotspot   │
│  · photo      │   (Twilio-compatible)     │  ─ translate      │   │    map       │
│ WhatsApp      │──────────────────────────▶│  ─ categorise     │   │  · live feed │
└───────────────┘                           │  ─ urgency 1–5    │   └──────┬───────┘
                                            │  ─ match village  │          │ GET /api/rankings
                                            │  ─ read photo     │          ▼
        ┌──────────────────┐                └────────┬─────────┘   ┌──────────────────┐
        │ Public datasets  │                         ▼             │ Ranking engine    │
        │ · demographics   │                ┌──────────────────┐   │ Claude Opus 4.8   │
        │ · schools/enroll │───────────────▶│ Submission store │──▶│ demand + need +   │
        │ · water/roads/   │                └──────────────────┘   │ equity + feasib.  │
        │   power/health   │                                       │ → ranked works,   │
        │ · dev plan       │──────────────────────────────────────▶│   evidence cited  │
        └──────────────────┘                                       └──────────────────┘
```

### AI pipeline detail

**Stage 1 — intake analysis** (per submission, ~2–4 s):
one Claude call with **structured outputs** (Pydantic-validated JSON schema) returning
`{language, translated_text, category, summary, urgency, urgency_reason, village_id,
sentiment, photo_observations}`. Photos ride along as vision input in the same call — a
photo of a flooded road informs both category and urgency. Village matching is grounded
against the known village list; the model is instructed to return `null` rather than guess.

**Stage 2 — priority ranking** (on demand, ~30–60 s):
one Claude call receiving (a) demand aggregated as `category × village → count, max-urgency,
sample summaries`, (b) the full constituency dataset, (c) the draft development plan.
Adaptive thinking is enabled so the model reasons through trade-offs before committing to
scores. Output is schema-enforced: 8–10 ranked works with a 4-part score breakdown that must
sum to the total, per-work evidence lists, projects to deprioritise, and a single key insight.
The engine may **modify** plan projects (e.g. "relocate the vocational centre") or **add**
citizen-raised works not in the plan — sources are labelled so provenance is always visible.

### Why this design

- **Structured outputs, not prose parsing** — the dashboard renders machine-checked JSON;
  scores always sum correctly; no regex scraping of model text.
- **Voice = browser STT, not server audio** — multilingual speech works offline-cheap on any
  Chrome/Edge phone; a Whisper/Chirp server path is a drop-in upgrade for IVR/missed-call flows.
- **Aggregation before ranking** — Claude sees demand structure (counts × urgency × geography),
  not 10,000 raw texts, keeping the ranking call fast, cheap and within context comfortably
  even at real constituency scale.
- **WhatsApp-first intake** — the webhook is Twilio-form-compatible; the same pipeline serves
  every channel, so a letter typed in by an office assistant and a voice note carry equal weight.
- **Caching** — rankings are cached and invalidated on new submissions; intake calls are
  independent and horizontally scalable via the Batch API for bulk-digitised letters.

## 4. Data sources (production mapping)

| Demo file | Production source |
|---|---|
| `constituency.json` | Census/LGD village directory, UDISE+ (schools & enrollment), Jal Jeevan Mission IMIS (piped water), PMGSY OMMAS (roads), NHM HMIS (PHCs), DISCOM outage feeds |
| `dev_plan.json` | District planning committee ledger, MPLADS portal proposals |
| `submissions_seed.json` | CPGRAMS export, MP office letter register, social-media ingestion |

## 5. Impact & extension roadmap

1. **Closing the loop** — notify citizens (same channel they used) when a work matching their
   request is sanctioned; democratic feedback becomes visible.
2. **IVR / missed-call intake** — server-side speech-to-text extends reach to non-smartphone
   citizens; the analysis pipeline is unchanged.
3. **Duplicate & campaign detection** — embedding-level similarity to distinguish organic
   recurring need from coordinated copy-paste campaigns.
4. **Budget optimiser** — knapsack over the ranked list against the MPLADS envelope,
   suggesting which state/central schemes could fund what MPLADS cannot.
5. **Multi-constituency SaaS** — the data model is constituency-agnostic; onboarding a new
   MP is a dataset swap.

## 6. Honest limitations

- Demand signals can be gamed; production needs submitter de-duplication (phone-number
  hashing) and campaign detection before scores drive money.
- The demo dataset is fictional; ranking quality is bounded by the freshness of the public
  datasets wired in.
- AI scores are decision *support* — the tool is designed to make the MP's judgement
  auditable, not to replace it.

## 7. Tech stack

FastAPI · pluggable AI providers — Claude Opus 4.8 (`claude-opus-4-8`, structured outputs +
adaptive thinking + vision) or Gemini 2.5 Flash (free tier, retry + model-fallback chain) ·
vanilla JS + Leaflet/CARTO frontend · Chart.js analytics · browser SpeechRecognition for
multilingual voice · Twilio-compatible WhatsApp webhook · JSON file storage (demo).

## 8. Production scaling map (integration points)

The demo keeps every moving part runnable on one laptop; each component has a named
production replacement and the code seams are already in place:

| Demo implementation | Production replacement |
|---|---|
| JSON files (`data/*.json`) | PostgreSQL + PostGIS (villages, submissions, projects as geo tables) |
| In-memory bearer tokens | JWT with refresh tokens; Aadhaar/OTP or Google OAuth for identity |
| In-memory rate limiter + ranking cache | Redis (rate limits, queues, cached rankings) |
| Token-overlap retrieval (`_retrieve`, `/api/search`) | Sentence-Transformers embeddings in FAISS/Milvus/pgvector |
| Browser SpeechRecognition | Whisper / IndicWhisper server-side STT (enables IVR + WhatsApp voice notes) |
| Single-call Claude/Gemini translation | IndicTrans2 for 22 scheduled languages at bulk scale |
| Vision via Claude/Gemini multimodal | + YOLO for structured damage detection, OCR for scanned letters |
| In-app bell notifications | MSG91/Twilio SMS, WhatsApp Business API, email; webhook fan-out |
| `knowledge.json` (10 docs) | Full document store with chunked RAG over circulars, plans, tenders |
| uvicorn on localhost | Docker → Kubernetes; S3 for attachments; CloudFront for static |

Duplicate/campaign detection, PDF report generation, and the budget-optimiser knapsack are
the next three items on the roadmap (§5) and slot into the same FastAPI service layer.
