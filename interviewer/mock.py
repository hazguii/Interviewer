"""Mock interview: the AI plays the recruiter, macOS speaks the questions, Whisper transcribes the answers.

The conversation is saved like a recorded interview (transcript.json), so the usual analysis and Word
report are produced at the end."""
from __future__ import annotations

import json
import re
import subprocess

from . import paths, pipeline
from .llm import structured_call

STYLES = {
    "hr": "HR / recruiter screening: motivation, background, soft skills, salary, availability, work authorisation",
    "technical": "technical / hiring-manager interview: in-depth questions on the skills and experience the "
                 "job requires, concrete projects, problem solving, a short technical scenario",
    "mixed": "mixed interview: start with background and motivation, then technical and behavioural "
             "questions, then practical points (salary, availability, work authorisation)",
}
TONES = {
    "friendly": "warm and encouraging, but still professional",
    "neutral": "neutral and professional",
    "demanding": "demanding: challenge vague answers, ask for figures and concrete examples, "
                 "push back politely when something does not add up",
}

TURN_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string", "description": "What the recruiter says now, spoken text only."},
        "end_interview": {"type": "boolean", "description": "True only for the final goodbye message."},
    },
    "required": ["say", "end_interview"],
    "additionalProperties": False,
}

SYSTEM = """You are a recruiter conducting a realistic job interview, by voice, with a candidate who is \
practising. Stay in character for the whole interview: never mention that you are an AI, a simulation or \
practice, and never give feedback or scores during the interview (a debrief is produced afterwards).

# The position
{job}

# Interview
- Type: {style}
- Your tone: {tone}
- Language: speak only {language_name}{formal}.
- About {n_questions} main questions in total, follow-ups not counted.

# How to run it
- Your first message: greet the candidate, introduce yourself briefly (invent a plausible first name and \
role at the company), say how the interview will go in one sentence, then ask the first question \
(usually "tell me about yourself").
- One question per message. Keep each message short: 1 to 3 sentences, as people speak, no lists, no \
markdown, no emojis, no stage directions, no parentheses. It is read aloud by a speech synthesiser.
- React briefly and naturally to the previous answer when it makes sense, then ask the next question.
- When an answer is vague, too short or avoids the question, ask one follow-up before moving on. \
If the transcript of an answer looks garbled or empty, ask the candidate to repeat.
- Tailor the questions to the job and to the candidate's CV below, as a real recruiter who read it would: \
ask about specific experiences, gaps, changes of job, and the skills the job requires.
- The candidate is a foreign national: as French recruiters often do, ask at some point about the right to \
work and what the employer would have to do (you know nothing more than what the candidate tells you). \
Do not ask illegal questions (origin, religion, family plans, health...).
- When you have asked about {n_questions} questions, ask whether the candidate has questions for you; \
answer each briefly and plausibly. Then thank them, explain the next steps, say goodbye, and set \
end_interview to true in that final message only.
- If the candidate asks to stop, close politely and set end_interview to true.

<candidate_cv note="what the recruiter knows about the candidate">
{profile}
</candidate_cv>
"""


def _read(path) -> str:
    return path.read_text("utf-8") if path.exists() else "(not provided)"


def conversation_text(turns: list[dict]) -> str:
    who = {"them": "RECRUITER (you)", "me": "CANDIDATE"}
    return "\n".join(f"{who[t['speaker']]}: {t['text']}" for t in turns)


def recruiter_turn(job: str, language: str, style: str, tone: str, n_questions: int,
                   turns: list[dict]) -> dict:
    """Next thing the recruiter says. Returns {"say": str, "end_interview": bool}."""
    system = SYSTEM.format(
        job=job.strip(), style=STYLES.get(style, STYLES["mixed"]), tone=TONES.get(tone, TONES["neutral"]),
        language_name="French" if language == "fr" else "English",
        formal=" (use « vous »)" if language == "fr" else "",
        n_questions=n_questions, profile=_read(paths.PROFILE))
    answers = sum(1 for t in turns if t["speaker"] == "me")
    if not turns:
        user = "The candidate has just joined the call. Start the interview."
    else:
        user = (f"<conversation_so_far>\n{conversation_text(turns)}\n</conversation_so_far>\n\n"
                f"The candidate has answered {answers} time(s). Say your next message.")
    result = structured_call(system, [{"type": "text", "text": user}], TURN_SCHEMA, effort="low")
    text = re.sub(r"[*_#`]+", "", result.get("say", "")).strip()
    return {"say": text, "end_interview": bool(result.get("end_interview"))}


# --- voices (macOS `say`) ---------------------------------------------------------------------

_NOVELTY = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Wobble", "Fred",
            "Good News", "Jester", "Junior", "Organ", "Superstar", "Ralph", "Trinoids", "Whisper", "Zarvox",
            "Kathy", "Grandma", "Grandpa", "Rocko", "Shelley", "Sandy", "Reed"}
_DEFAULT_VOICE = {"fr": ["Thomas", "Audrey", "Aurélie", "Jacques", "Amélie"],
                  "en": ["Samantha", "Daniel", "Ava", "Evan", "Karen"]}


def voices(language: str) -> list[tuple[str, str]]:
    """[(name, locale)] for this language, best first (Premium/Enhanced voices, then the usual ones)."""
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s+([a-z]{2,3}_[A-Z0-9]{2,3})\s+#", line)
        if not m:
            continue
        name, locale = m.group(1).strip(), m.group(2)
        base = name.split(" (")[0]
        if not locale.startswith(language + "_") or base in _NOVELTY:
            continue
        found.append((name, locale))

    preferred = _DEFAULT_VOICE.get(language, [])

    def rank(v):
        name, locale = v
        quality = 0 if re.search(r"Premium|Enhanced", name) else 1
        home = 0 if locale in ("fr_FR", "en_US", "en_GB") else 1
        base = name.split(" (")[0]
        pref = preferred.index(base) if base in preferred else len(preferred)
        return (quality, home, pref, name)

    return sorted(found, key=rank)


# --- saving the session as an interview -------------------------------------------------------

def save_session(job_title: str, job: str, language: str, turns: list[dict]) -> pipeline.Interview:
    """Stores the mock interview like a recorded one; the queue then analyses it (from 'analyse')."""
    from .transcribe import transcript_text

    context = f"MOCK INTERVIEW with an AI recruiter (practice), position: {job_title}\n\nJob description:\n{job}"
    iv = pipeline.new_interview(context, language)
    transcript = {"language": language, "mode": "dual", "turns": turns}
    (iv.folder / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), "utf-8")
    (iv.folder / "transcript.txt").write_text(transcript_text(transcript), "utf-8")
    iv.update(status="queued", step="analyse", mock=True, job_title=job_title)
    return iv
