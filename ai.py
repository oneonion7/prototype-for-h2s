"""JanMat AI — analysis pipeline with pluggable model providers.

Providers (auto-detected from environment):
  - ANTHROPIC_API_KEY  -> Claude Opus 4.8 (structured outputs, adaptive thinking)
  - GEMINI_API_KEY     -> Gemini 2.5 Flash (free tier via aistudio.google.com/apikey)

Two live AI stages:
  1. analyze_submission(): language detection, translation, categorisation,
     urgency scoring, location matching, photo understanding.
  2. rank_projects(): synthesises citizen demand + demographic/infrastructure
     data + the draft development plan into a ranked, evidence-cited
     recommendation list for the MP.
"""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Type, TypeVar

from pydantic import BaseModel

CLAUDE_MODEL = "claude-opus-4-8"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
DATA_DIR = Path(__file__).parent / "data"

T = TypeVar("T", bound=BaseModel)


def provider() -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    raise RuntimeError(
        "No AI API key found. Add ANTHROPIC_API_KEY (platform.claude.com) or "
        "GEMINI_API_KEY (free at aistudio.google.com/apikey) to janmat/.env"
    )


def _load(name: str):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- schemas

class SubmissionAnalysis(BaseModel):
    language: str                      # e.g. "Telugu", "Hindi", "English"
    translated_text: str               # faithful English translation
    category: str                      # education | health | water | roads | electricity | sanitation | irrigation | skills | livelihood | flood_protection | community | other
    summary: str                       # one-line English summary
    urgency: int                       # 1 (low) .. 5 (critical)
    urgency_reason: str
    village_id: Optional[str] = None   # matched village id (V01..V12) or null
    village_name: Optional[str] = None
    sentiment: str = "neutral"         # distressed | frustrated | concerned | neutral | hopeful
    photo_observations: Optional[str] = None


class ScoreBreakdown(BaseModel):
    citizen_demand: int      # 0-30: volume + urgency of matching submissions
    objective_need: int      # 0-30: severity of the underlying infrastructure/demographic gap
    equity: int              # 0-20: benefit to under-served / SC-ST / low-literacy populations
    feasibility: int         # 0-20: cost-effectiveness, MPLADS eligibility, implementability


class Recommendation(BaseModel):
    rank: int
    title: str
    sector: str
    location: str
    source: str              # "development_plan" | "citizen_demand" | "plan_modified"
    plan_project_id: Optional[str] = None
    est_cost_lakh: int
    total_score: int         # 0-100, must equal sum of breakdown
    score_breakdown: ScoreBreakdown
    rationale: str           # 2-4 sentences citing specific evidence
    supporting_evidence: List[str]
    beneficiaries_estimate: str


class RankingResult(BaseModel):
    recommendations: List[Recommendation]
    key_insight: str
    deprioritized: List[str]


class AssistantAnswer(BaseModel):
    answer: str                    # grounded answer, plain prose
    cited_doc_ids: List[str]       # ids of knowledge docs actually used


# ---------------------------------------------------------------- providers

def _call_claude(system: str, text: str, image_b64: Optional[str],
                 image_media_type: str, schema: Type[T], max_tokens: int) -> T:
    import anthropic
    client = anthropic.Anthropic()
    content: list = []
    if image_b64:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": image_media_type, "data": image_b64},
        })
    content.append({"type": "text", "text": text})
    response = client.messages.parse(
        model=CLAUDE_MODEL,
        max_tokens=max_tokens,
        thinking={"type": "adaptive"},
        system=system,
        messages=[{"role": "user", "content": content}],
        output_format=schema,
    )
    return response.parsed_output


GEMINI_FALLBACKS = [GEMINI_MODEL, "gemini-2.0-flash", "gemini-2.5-flash-lite"]


def _call_gemini(system: str, text: str, image_b64: Optional[str],
                 image_media_type: str, schema: Type[T], max_tokens: int) -> T:
    key = os.environ["GEMINI_API_KEY"]

    parts: list = []
    if image_b64:
        parts.append({"inline_data": {"mime_type": image_media_type, "data": image_b64}})
    parts.append({"text": text})

    system += ("\n\nRespond with ONLY a single JSON object (no markdown fences, no prose) "
               "that matches this JSON schema exactly:\n"
               + json.dumps(schema.model_json_schema()))

    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "maxOutputTokens": max_tokens,
            "temperature": 0.3,
        },
    }
    data = json.dumps(body).encode("utf-8")

    # 503 (overloaded) and 429 (rate limit) are transient on the free tier:
    # retry with backoff, then walk down the fallback model chain.
    payload = None
    last_err = ""
    for model in GEMINI_FALLBACKS:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{model}:generateContent?key={key}")
        for attempt in range(3):
            req = urllib.request.Request(
                url, data=data,
                headers={"Content-Type": "application/json"}, method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as res:
                    payload = json.loads(res.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", errors="replace")[:400]
                last_err = f"Gemini API error {e.code} ({model}): {detail}"
                if e.code in (503, 429):
                    time.sleep(2 * (attempt + 1))
                    continue
                raise RuntimeError(last_err)
        if payload is not None:
            break
    if payload is None:
        raise RuntimeError(last_err or "Gemini API unavailable")

    try:
        text_out = "".join(
            p.get("text", "")
            for p in payload["candidates"][0]["content"]["parts"]
            if not p.get("thought")
        )
    except (KeyError, IndexError):
        raise RuntimeError(f"Gemini returned no content: {json.dumps(payload)[:400]}")

    cleaned = text_out.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned[4:] if cleaned.startswith("json") else cleaned
    return schema.model_validate_json(cleaned)


def _generate(system: str, text: str, schema: Type[T], max_tokens: int,
              image_b64: Optional[str] = None,
              image_media_type: str = "image/jpeg") -> T:
    if provider() == "claude":
        return _call_claude(system, text, image_b64, image_media_type, schema, max_tokens)
    return _call_gemini(system, text, image_b64, image_media_type, schema, max_tokens)


# ---------------------------------------------------------------- stage 1

ANALYSIS_SYSTEM = """You are the intake analyst for JanMat, a citizen-feedback platform \
for the (fictional) Rampur Lok Sabha Constituency in India. Citizens submit development \
requests in Telugu, Hindi, English, or a mix. Your job: understand each submission and \
produce a faithful structured analysis.

Known villages (match location mentions against these; use null if no confident match):
{villages}

Rules:
- translated_text must be a faithful, natural English translation (if already English, copy it).
- category must be one of: education, health, water, roads, electricity, sanitation, \
irrigation, skills, livelihood, flood_protection, community, other.
- urgency: 5 = safety/life risk or children losing schooling now; 4 = serious ongoing harm; \
3 = significant hardship; 2 = quality-of-life; 1 = nice-to-have.
- If a photo is attached, describe what it shows in photo_observations and let it inform \
category and urgency.
- Never invent a village match; prefer null over guessing."""


def analyze_submission(
    text: str,
    image_b64: Optional[str] = None,
    image_media_type: str = "image/jpeg",
) -> SubmissionAnalysis:
    villages = _load("constituency.json")["villages"]
    village_list = "\n".join(
        f"- {v['id']}: {v['name']} ({v['mandal']} mandal)" for v in villages
    )
    return _generate(
        ANALYSIS_SYSTEM.format(villages=village_list),
        f"Citizen submission:\n\n{text}",
        SubmissionAnalysis,
        max_tokens=2000,
        image_b64=image_b64,
        image_media_type=image_media_type,
    )


# ---------------------------------------------------------------- stage 2

RANKING_SYSTEM = """You are the priority-analysis engine for JanMat, advising the MP of \
the (fictional) Rampur Lok Sabha Constituency on which development works to fund next.

The MP has roughly Rs 500 lakh/year of MPLADS discretion plus influence over state/district \
allocations. Your job is to rank the top development works by combining four signals:

1. citizen_demand (0-30): how many citizens raised this need and how urgent their reports are.
   Weight recurring themes across multiple villages and channels higher than single requests.
2. objective_need (0-30): what the demographic and infrastructure data says. A demand backed
   by hard gaps (12 km to nearest high school, 29% water coverage, fluoride contamination)
   scores high; a demand contradicted by the data scores low.
3. equity (0-20): does this reach under-served populations (high SC/ST share, low literacy,
   villages with the worst composite indicators)?
4. feasibility (0-20): cost-effectiveness (beneficiaries per lakh), MPLADS eligibility
   (community assets qualify; recurring salaries/private assets do not), implementability.

Rules:
- total_score must equal the sum of the four breakdown components.
- Rank 8-10 works. Draw from the development plan projects AND from citizen demand not in
  the plan (mark source accordingly). If a plan project should be modified (e.g. relocated
  or merged), use source "plan_modified" and explain.
- Every rationale must cite specific numbers from the data (submission counts, distances,
  coverage percentages, enrollment figures). No vague claims.
- Explicitly weigh competing proposals against real demand — e.g. if the plan proposes a
  vocational centre at the town but citizen demand and travel-distance data point at school
  capacity in villages, say so and score accordingly.
- deprioritized: list 2-4 plan projects that should wait, each with a one-line data-backed reason.
- key_insight: the single most decision-relevant pattern across all the data."""


def rank_projects(submissions: List[dict]) -> RankingResult:
    constituency = _load("constituency.json")
    plan = _load("dev_plan.json")

    # Aggregate demand so the model sees structure, not just raw text
    agg: dict = {}
    for s in submissions:
        key = (s.get("category", "other"), s.get("village_id") or "unknown")
        entry = agg.setdefault(key, {"count": 0, "max_urgency": 0, "summaries": []})
        entry["count"] += 1
        entry["max_urgency"] = max(entry["max_urgency"], s.get("urgency", 1))
        if len(entry["summaries"]) < 4:
            entry["summaries"].append(s.get("summary", ""))

    demand_lines = []
    for (category, vid), e in sorted(agg.items(), key=lambda kv: -kv[1]["count"]):
        demand_lines.append(
            f"- {category} @ {vid}: {e['count']} submission(s), max urgency {e['max_urgency']}. "
            + " | ".join(e["summaries"])
        )

    user_prompt = f"""## Citizen demand (aggregated from {len(submissions)} submissions)
{chr(10).join(demand_lines)}

## Constituency data (villages, demographics, infrastructure gaps)
{json.dumps(constituency, ensure_ascii=False, indent=1)}

## Draft development plan (competing proposed projects)
{json.dumps(plan, ensure_ascii=False, indent=1)}

Produce the ranked recommendation list."""

    return _generate(RANKING_SYSTEM, user_prompt, RankingResult, max_tokens=16000)


# ---------------------------------------------------------------- stage 3: knowledge assistant

ASSISTANT_SYSTEM = """You are the JanVoice AI knowledge assistant for the MP's office of the \
(fictional) Rampur Lok Sabha Constituency. You answer questions about government schemes, \
MPLADS rules, tendering and the district development plan.

Ground every answer ONLY in the retrieved documents provided. Quote specific numbers, \
thresholds and rules from them. If the documents do not contain the answer, say so plainly \
and suggest which authority to consult. Keep answers under 180 words, practical and direct. \
List in cited_doc_ids ONLY the document ids you actually drew on."""


def answer_question(question: str, docs: List[dict]) -> AssistantAnswer:
    doc_block = "\n\n".join(
        f"[{d['id']}] {d['title']} ({d['source']})\n{d['text']}" for d in docs
    )
    prompt = f"""## Retrieved documents
{doc_block}

## Question
{question}"""
    return _generate(ASSISTANT_SYSTEM, prompt, AssistantAnswer, max_tokens=1500)
