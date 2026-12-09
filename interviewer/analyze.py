"""Interview analysis with Claude: extracts Q&A pairs, scores each answer /10 and writes
better answers, taking the candidate's profile and legal situation into account."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from . import paths
from .claude_client import structured_call
from .transcribe import transcript_text

TOPICS = [
    "introduction", "motivation", "experience", "technical", "behavioral", "situational",
    "strengths_weaknesses", "salary", "availability", "legal_status", "mobility", "company_knowledge",
    "career_goals", "languages", "other",
]

SCHEMA = {
    "type": "object",
    "properties": {
        "language": {"type": "string", "enum": ["fr", "en"],
                     "description": "Main language of the interview."},
        "company": {"type": "string", "description": "Company name if mentioned, else empty string."},
        "job_title": {"type": "string", "description": "Position discussed if mentioned, else empty string."},
        "interviewer": {"type": "string", "description": "Interviewer's name/role if mentioned, else empty."},
        "transcription_notes": {"type": "string",
                                "description": "Short note on transcription quality or speaker attribution "
                                               "issues, empty if none."},
        "overall_score": {"type": "number", "description": "Overall performance, 0 to 10, one decimal."},
        "overall_summary": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "improvements": {"type": "array", "items": {"type": "string"}},
        "qa": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The recruiter's question, cleaned up but faithful."},
                    "topic": {"type": "string", "enum": TOPICS},
                    "candidate_answer": {"type": "string",
                                         "description": "What the candidate actually said, cleaned of filler "
                                                        "words and transcription noise, never embellished."},
                    "score": {"type": "integer", "description": "0 to 10."},
                    "analysis": {"type": "string", "description": "Why this score: what worked, what didn't."},
                    "best_answer": {"type": "string",
                                    "description": "Ideal answer in first person, ready to say out loud. "
                                                   "Empty string if score >= 8."},
                    "tips": {"type": "array", "items": {"type": "string"},
                             "description": "1-3 short, actionable tips for this kind of question."},
                },
                "required": ["question", "topic", "candidate_answer", "score", "analysis", "best_answer", "tips"],
                "additionalProperties": False,
            },
        },
        "candidate_questions": {
            "type": "array",
            "description": "Questions the candidate asked the recruiter, with a short comment on each.",
            "items": {
                "type": "object",
                "properties": {"question": {"type": "string"}, "comment": {"type": "string"}},
                "required": ["question", "comment"],
                "additionalProperties": False,
            },
        },
        "questions_to_prepare": {
            "type": "array", "items": {"type": "string"},
            "description": "Likely questions for the next round, based on this interview.",
        },
        "next_steps": {"type": "array", "items": {"type": "string"},
                       "description": "Concrete follow-up actions (thank-you email, documents, etc.)."},
    },
    "required": ["language", "company", "job_title", "interviewer", "transcription_notes", "overall_score",
                 "overall_summary", "strengths", "improvements", "qa", "candidate_questions",
                 "questions_to_prepare", "next_steps"],
    "additionalProperties": False,
}

SYSTEM = """You are an expert interview coach and recruiter (France and international markets). \
You receive the transcript of a real job interview of your client, the CANDIDATE, and produce a \
debrief that helps them do better in their next interviews.

# Output language
Write EVERY text field in the main language of the interview (French interview -> everything in \
French; English interview -> everything in English). Keep questions in the language they were asked.

# How to read the transcript
- It is automatic speech recognition: expect mis-heard words, missing punctuation and cut sentences. \
Reconstruct the intended meaning; do not penalise the candidate for transcription errors.
- {speaker_note}
- Only extract real questions/requests from the recruiter that the candidate answered (including \
"Présentez-vous", case studies, technical questions). Merge follow-up questions into the main question \
when they form one exchange. Skip small talk and logistics unless they reveal something useful.

# Scoring (integer 0-10)
- 9-10: excellent - clear, structured (STAR for behavioural questions), specific with concrete results, \
convincing, right length.
- 7-8: good, with minor gaps.
- 5-6: acceptable but vague, too long/short, unstructured or missing evidence.
- 3-4: weak - off-topic, negative, contradictory, or harmful to the application.
- 0-2: no answer or damaging answer.
Be honest and demanding: a professional coach, not a flatterer.

# Best answers
- For every answer scored below 8, write `best_answer`: what the candidate should have said, in the \
first person, natural spoken style, 30 to 120 seconds when spoken, adapted to the company and job.
- Use ONLY facts from the candidate's profile and from what they said in the interview. Never invent \
experience, diplomas, numbers or employers. When a detail is unknown, put a placeholder in brackets, \
e.g. [nom du projet], [chiffre], so the candidate fills it in.
- For behavioural questions use STAR. For "Présentez-vous" use present -> past -> why this job. For \
salary questions give a researched range and justify it.

# Legal / work-authorisation questions
When the topic is work permit, visa, nationality, "êtes-vous autorisé à travailler", availability or \
start date, relocation, contract type, or any administrative question, apply the candidate's legal \
situation below. The best answer must be truthful, confident, reassuring for the employer and \
precise about what the employer has to do, following the strategy section. If the interview is for a \
job outside France, take into account that the French titre does not allow working in that country. \
If the recruiter asked an illegal/discriminatory question, say so in the analysis and suggest a \
polite way to handle it. Also flag in `improvements` any legal point the candidate got wrong.

<general_rules_and_strategy>
{legal}
</general_rules_and_strategy>

<candidate_legal_situation note="extracted from the candidate's own documents; overrides the general description above">
{legal_personal}
</candidate_legal_situation>

<candidate_profile>
{profile}
</candidate_profile>
"""

SPEAKER_NOTES = {
    "dual": "Speakers were recorded on separate channels, so the CANDIDATE / RECRUITER labels are reliable.",
    "single": "Speakers were NOT separated: every line is labelled SPEAKER. Work out from the content who is "
              "the recruiter (asks questions, presents the company) and who is the candidate (answers, "
              "talks about their own experience). A single line may contain both voices. Mention any "
              "uncertainty in transcription_notes.",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else "(not provided)"


def analyze(transcript: dict, context: str = "", when: date | None = None) -> dict:
    paths.ensure_data()
    system = SYSTEM.format(
        speaker_note=SPEAKER_NOTES["dual" if transcript["mode"] == "dual" else "single"],
        legal=_read(paths.LEGAL_RULES),
        legal_personal=_read(paths.LEGAL_SITUATION),
        profile=_read(paths.PROFILE),
    )
    user = f"Interview date: {(when or date.today()).isoformat()}\n\n"
    if context:
        user += f"<interview_context>\n{context}\n</interview_context>\n\n"
    user += (f"<transcript language=\"{transcript['language']}\">\n{transcript_text(transcript)}\n</transcript>\n\n"
             "Produce the debrief.")

    report = structured_call(system, [{"type": "text", "text": user}], SCHEMA)
    for qa in report["qa"]:
        qa["score"] = max(0, min(10, int(qa["score"])))
    report["overall_score"] = round(max(0.0, min(10.0, float(report["overall_score"]))), 1)
    return report
