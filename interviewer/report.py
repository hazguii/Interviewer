"""Builds the Word (.docx) debrief, in the language of the interview."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .transcribe import transcript_text

LABELS = {
    "fr": {
        "title": "Compte rendu d'entretien",
        "date": "Date", "company": "Entreprise", "job": "Poste", "interviewer": "Recruteur",
        "overall": "Note globale", "summary": "Synthèse", "strengths": "Points forts",
        "improvements": "Axes d'amélioration", "overview": "Récapitulatif des questions",
        "col_q": "Question", "col_topic": "Thème", "col_score": "Note",
        "details": "Analyse question par question", "question": "Question",
        "your_answer": "Ta réponse", "score": "Note", "analysis": "Analyse",
        "best_answer": "Réponse recommandée", "tips": "Conseils",
        "legal_badge": "Question liée à ta situation administrative",
        "your_questions": "Questions que tu as posées", "prepare": "Questions à préparer pour la suite",
        "next_steps": "Prochaines étapes", "transcript": "Annexe : transcription complète",
        "notes": "Remarques sur la transcription",
        "speakers": {"me": "MOI", "them": "RECRUTEUR", "unknown": "INTERVENANT"},
        "topics": {
            "introduction": "Présentation", "motivation": "Motivation", "experience": "Expérience",
            "technical": "Technique", "behavioral": "Comportemental", "situational": "Mise en situation",
            "strengths_weaknesses": "Qualités / défauts", "salary": "Salaire", "availability": "Disponibilité",
            "legal_status": "Situation administrative", "mobility": "Mobilité",
            "company_knowledge": "Connaissance de l'entreprise", "career_goals": "Projet professionnel",
            "languages": "Langues", "other": "Autre",
        },
    },
    "en": {
        "title": "Interview debrief",
        "date": "Date", "company": "Company", "job": "Position", "interviewer": "Interviewer",
        "overall": "Overall score", "summary": "Summary", "strengths": "Strengths",
        "improvements": "Areas for improvement", "overview": "Questions overview",
        "col_q": "Question", "col_topic": "Topic", "col_score": "Score",
        "details": "Question-by-question analysis", "question": "Question",
        "your_answer": "Your answer", "score": "Score", "analysis": "Analysis",
        "best_answer": "Recommended answer", "tips": "Tips",
        "legal_badge": "Question related to your legal / work-permit situation",
        "your_questions": "Questions you asked", "prepare": "Questions to prepare for next round",
        "next_steps": "Next steps", "transcript": "Appendix: full transcript",
        "notes": "Transcription notes",
        "speakers": {"me": "ME", "them": "RECRUITER", "unknown": "SPEAKER"},
        "topics": {
            "introduction": "Introduction", "motivation": "Motivation", "experience": "Experience",
            "technical": "Technical", "behavioral": "Behavioural", "situational": "Situational",
            "strengths_weaknesses": "Strengths / weaknesses", "salary": "Salary", "availability": "Availability",
            "legal_status": "Legal / work permit", "mobility": "Mobility",
            "company_knowledge": "Company knowledge", "career_goals": "Career goals",
            "languages": "Languages", "other": "Other",
        },
    },
}

LEGAL_TOPICS = {"legal_status", "availability", "mobility"}


def _score_color(score: float) -> RGBColor:
    if score >= 8:
        return RGBColor(0x1E, 0x8E, 0x3E)  # green
    if score >= 6:
        return RGBColor(0xE3, 0x7F, 0x00)  # orange
    return RGBColor(0xC6, 0x28, 0x28)      # red


def _shade(cell, hex_fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def _bullets(doc, items):
    for item in items:
        doc.add_paragraph(item, style="List Bullet")


def _labelled(doc, label: str, text: str, italic: bool = False, lang: str = "fr"):
    p = doc.add_paragraph()
    p.add_run(f"{label} : " if lang == "fr" else f"{label}: ").bold = True
    run = p.add_run(text)
    run.italic = italic
    return p


def build_report(report: dict, transcript: dict, out_path: Path, when: datetime | None = None) -> Path:
    lang = report.get("language") if report.get("language") in LABELS else "fr"
    L = LABELS[lang]
    when = when or datetime.now()

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    doc.add_heading(L["title"], level=0)
    meta = [(L["date"], when.strftime("%d/%m/%Y" if lang == "fr" else "%Y-%m-%d"))]
    for key, label in (("company", L["company"]), ("job_title", L["job"]), ("interviewer", L["interviewer"])):
        if report.get(key):
            meta.append((label, report[key]))
    for label, value in meta:
        _labelled(doc, label, value, lang=lang)

    p = doc.add_paragraph()
    p.add_run(f"{L['overall']} : " if lang == "fr" else f"{L['overall']}: ").bold = True
    r = p.add_run(f"{report['overall_score']}/10")
    r.bold = True
    r.font.size = Pt(16)
    r.font.color.rgb = _score_color(report["overall_score"])

    doc.add_heading(L["summary"], level=1)
    doc.add_paragraph(report["overall_summary"])
    if report["strengths"]:
        doc.add_heading(L["strengths"], level=2)
        _bullets(doc, report["strengths"])
    if report["improvements"]:
        doc.add_heading(L["improvements"], level=2)
        _bullets(doc, report["improvements"])

    # Overview table
    doc.add_heading(L["overview"], level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for cell, text in zip(table.rows[0].cells, ["#", L["col_q"], L["col_topic"], L["col_score"]]):
        cell.text = text
        cell.paragraphs[0].runs[0].bold = True
    for i, qa in enumerate(report["qa"], 1):
        cells = table.add_row().cells
        cells[0].text = str(i)
        cells[1].text = qa["question"]
        cells[2].text = L["topics"].get(qa["topic"], qa["topic"])
        cells[3].text = f"{qa['score']}/10"
        run = cells[3].paragraphs[0].runs[0]
        run.bold = True
        run.font.color.rgb = _score_color(qa["score"])

    # Details
    doc.add_heading(L["details"], level=1)
    for i, qa in enumerate(report["qa"], 1):
        doc.add_heading(f"{i}. {qa['question']}", level=2)
        if qa["topic"] in LEGAL_TOPICS:
            badge = doc.add_paragraph()
            br = badge.add_run(f"⚖ {L['legal_badge']}")
            br.italic = True
            br.font.color.rgb = RGBColor(0x15, 0x65, 0xC0)
        _labelled(doc, L["your_answer"], qa["candidate_answer"], italic=True, lang=lang)
        sp = doc.add_paragraph()
        sp.add_run(f"{L['score']} : " if lang == "fr" else f"{L['score']}: ").bold = True
        sr = sp.add_run(f"{qa['score']}/10")
        sr.bold = True
        sr.font.color.rgb = _score_color(qa["score"])
        _labelled(doc, L["analysis"], qa["analysis"], lang=lang)
        if qa.get("best_answer"):
            box = doc.add_table(rows=1, cols=1)
            box.style = "Table Grid"
            box.autofit = False
            cell = box.rows[0].cells[0]
            cell.width = Inches(6.3)
            _shade(cell, "E8F5E9")
            cp = cell.paragraphs[0]
            cp.add_run(f"✅ {L['best_answer']}").bold = True
            cell.add_paragraph(qa["best_answer"])
            doc.add_paragraph()
        if qa.get("tips"):
            doc.add_paragraph().add_run(L["tips"]).bold = True
            _bullets(doc, qa["tips"])

    if report["candidate_questions"]:
        doc.add_heading(L["your_questions"], level=1)
        for cq in report["candidate_questions"]:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(cq["question"]).bold = True
            p.add_run(f" — {cq['comment']}")
    if report["questions_to_prepare"]:
        doc.add_heading(L["prepare"], level=1)
        _bullets(doc, report["questions_to_prepare"])
    if report["next_steps"]:
        doc.add_heading(L["next_steps"], level=1)
        _bullets(doc, report["next_steps"])
    if report.get("transcription_notes"):
        doc.add_heading(L["notes"], level=2)
        doc.add_paragraph(report["transcription_notes"])

    doc.add_page_break()
    doc.add_heading(L["transcript"], level=1)
    for line in transcript_text(transcript, L["speakers"]).splitlines():
        para = doc.add_paragraph(line)
        para.paragraph_format.space_after = Pt(2)
        for run in para.runs:
            run.font.size = Pt(9)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    return out_path
