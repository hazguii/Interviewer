"""Keeps the app's knowledge about you up to date from your documents.

* CV (PDF, DOCX, images)            -> data/profile.md
* Legal documents (images, PDFs)    -> data/legal_situation.md

Originals are copied into data/documents/ and stay on your Mac. They are sent to the Claude
API only when you import them (or click "Re-read all documents").
"""
from __future__ import annotations

import shutil
from datetime import date, datetime
from pathlib import Path

from . import paths
from .claude_client import SUPPORTED, ClaudeError, file_to_blocks
from .llm import structured_call

PROFILE_SCHEMA = {
    "type": "object",
    "properties": {
        "profile_markdown": {"type": "string", "description": "The complete updated profile, in Markdown."},
        "changes": {"type": "array", "items": {"type": "string"},
                    "description": "Short list of what changed compared to the previous profile."},
        "questions": {"type": "array", "items": {"type": "string"},
                      "description": "Useful information missing from the CV that the candidate should add."},
    },
    "required": ["profile_markdown", "changes", "questions"],
    "additionalProperties": False,
}

LEGAL_SCHEMA = {
    "type": "object",
    "properties": {
        "legal_situation_markdown": {"type": "string",
                                     "description": "The complete updated legal situation, in Markdown."},
        "changes": {"type": "array", "items": {"type": "string"}},
        "warnings": {"type": "array", "items": {"type": "string"},
                     "description": "Deadlines, expiring documents, inconsistencies or risks to act on."},
    },
    "required": ["legal_situation_markdown", "changes", "warnings"],
    "additionalProperties": False,
}

PROFILE_SYSTEM = """You maintain the profile of a job seeker. It is used later to write \
interview answers that must be true to the person, so accuracy matters more than style.

Rules:
- Merge the new documents into the current profile. Keep everything the person wrote themselves \
unless a newer document clearly contradicts it.
- Follow the structure of the template (same headings, Markdown bullet lists). Fill in identity, \
languages, education (say whether a diploma is master's level / Bac+5), experience with dates and \
concrete achievements (numbers when the documents have them), skills, and draft 2-3 STAR stories \
from real achievements in the documents, marked "(draft, check it)".
- Never invent facts, numbers, employers or dates. Leave a field empty when unknown.
- Do not copy personal identifiers (full address, phone, email, ID/passport numbers, social \
security number): they are not useful for interviews.
- Keep the "Legal situation" section exactly as a pointer to the legal documents tab.
- Write in the language of the current profile (English headings), keeping proper names, job \
titles and diplomas in their original language."""

LEGAL_SYSTEM = """You keep track of the personal immigration / work-authorisation situation \
of a Tunisian job seeker living in France, from the official documents they provide (titre de \
séjour, VLS-TS visa and its validation, autorisation de travail, work contracts, ANEF receipts, \
récépissés, passport...). This summary is used to answer interview questions about their right \
to work, so it must be exact.

Rules:
- Extract the facts: document type and category (e.g. VLS-TS "travailleur temporaire", carte \
"salarié", passeport talent...), issue and expiry dates, validation status, employer and job on \
the autorisation de travail, contract type and dates, any mention such as "autorise son titulaire \
à travailler" or restrictions.
- Merge with the current summary; newer documents override older ones. Keep a short dated list \
of the documents provided.
- Mask identifiers: never write full document, passport or foreigner numbers (keep only the last \
3 characters, e.g. "…123"), and no address.
- Today is {today}. Compute how long each document is still valid, and add warnings for anything \
expiring within 4 months, renewals to request, inconsistencies between documents, or anything \
unclear. Renewal requests are usually made on the ANEF platform in the months before expiry: \
remind the candidate to check the exact deadline on their ANEF account.
- End with a section "What this means for a new employer" that applies the general rules below to \
these facts (what the employer must file, whether a labour-market test may apply, best route).
- Never invent facts. If a document is unreadable, say so in warnings.

General rules (reference):
<rules>
{rules}
</rules>"""


def _store(files: list[Path], kind: str) -> list[Path]:
    dest_dir = paths.DOCUMENTS / kind
    dest_dir.mkdir(parents=True, exist_ok=True)
    stored = []
    for f in files:
        f = Path(f)
        if f.suffix.lower() not in SUPPORTED:
            raise ClaudeError(f"Unsupported file type: {f.name} (use PDF, DOCX or an image)")
        if f.resolve().parent == dest_dir.resolve():
            stored.append(f)
            continue
        target = dest_dir / f"{datetime.now():%Y-%m-%d}_{f.name}"
        n = 2
        while target.exists():
            target = dest_dir / f"{datetime.now():%Y-%m-%d}_{n}_{f.name}"
            n += 1
        shutil.copy2(f, target)
        stored.append(target)
    return stored


def list_documents(kind: str) -> list[Path]:
    d = paths.DOCUMENTS / kind
    return sorted(p for p in d.glob("*") if p.suffix.lower() in SUPPORTED) if d.exists() else []


def update_profile(files: list[Path]) -> dict:
    """Import CV files and update data/profile.md. Returns {changes, questions, profile_markdown}."""
    paths.ensure_data()
    stored = _store(files, "cv")
    content: list[dict] = [
        {"type": "text", "text": "<template>\n" + (paths.TEMPLATES / "profile.md").read_text("utf-8") + "\n</template>"},
        {"type": "text", "text": "<current_profile>\n" + paths.PROFILE.read_text("utf-8") + "\n</current_profile>"},
        {"type": "text", "text": "New documents:"},
    ]
    for f in stored:
        content += file_to_blocks(f)
    content.append({"type": "text", "text": "Update the profile with these documents."})
    result = structured_call(PROFILE_SYSTEM, content, PROFILE_SCHEMA)
    paths.PROFILE.write_text(result["profile_markdown"].strip() + "\n", "utf-8")
    return result


def update_legal(files: list[Path] | None = None, reread_all: bool = False) -> dict:
    """Import legal documents and update data/legal_situation.md."""
    paths.ensure_data()
    stored = _store(files or [], "legal")
    if reread_all:
        stored = list_documents("legal")
    if not stored:
        raise ClaudeError("No legal documents to read.")
    system = LEGAL_SYSTEM.format(today=date.today().isoformat(),
                                 rules=paths.LEGAL_RULES.read_text("utf-8"))
    current = (paths.TEMPLATES / "legal_situation.md").read_text("utf-8") if reread_all \
        else paths.LEGAL_SITUATION.read_text("utf-8")
    content: list[dict] = [
        {"type": "text", "text": "<current_summary>\n" + current + "\n</current_summary>"},
        {"type": "text", "text": "Documents:"},
    ]
    for f in stored:
        content += file_to_blocks(f)
    content.append({"type": "text", "text": "Update the legal situation summary."})
    result = structured_call(system, content, LEGAL_SCHEMA)
    paths.LEGAL_SITUATION.write_text(result["legal_situation_markdown"].strip() + "\n", "utf-8")
    return result
