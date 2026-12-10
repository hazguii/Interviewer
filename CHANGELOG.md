# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org): MAJOR.MINOR.PATCH.
The version number lives in `pyproject.toml`; bump it with `scripts/bump_version.py`.

## [Unreleased]

## [0.4.0] - 2026-12-10
### Added
- Mock interview tab: describe the position (or paste the job ad), choose the type (mixed, HR, technical),
  the tone (friendly, neutral, demanding), the length and the language, then talk with an AI recruiter by
  voice. The recruiter speaks with a macOS voice, listens to your answer (ends after a few seconds of
  silence, or press Space), asks follow-ups on vague answers, tailors questions to your CV, and closes the
  interview. "Repeat the question" and "End the interview" at any time. The conversation is then analysed
  like a real interview: scores, best answers and the Word report, also listed in History.
- Choice of voice (Premium/Enhanced macOS voices are listed first), speed, microphone and speaker.
### Fixed
- Drop-downs of the Audio section (and other forms) were tiny on macOS: fields now use the full width.
- Text was hard to read in dark mode (grey on dark grey): colours adapt to dark mode.
- Gemini "auto" model: Google still lists models it refuses to new users, and free keys have no quota for
  some models. Auto now tries the models in order, follows Google's "use model X instead" hint, skips
  retired, over-quota and overloaded models, and remembers the one that works. Test connection makes a
  real (tiny) call, so "Connected" means the analysis will work.

## [0.3.0] - 2026-12-10
### Added
- Gemini (Google) as an alternative AI service: choose Claude or Gemini in Settings, with its own key
  (saved in the macOS Keychain) and a model choice ("auto" = newest stable Gemini Pro model of the key).
  Analysis, CV import and legal documents all use the chosen service. Claude stays the default.
### Changed
- On-screen wording says "AI" instead of "Claude" where either service may be used.
### Fixed
- Saving an API key from the app failed silently (macOS refuses Keychain access to unsigned apps): the app
  is now signed locally (ad-hoc), errors are shown in Settings, and if the Keychain still refuses, the key
  goes to a private file in the data folder (readable only by you).

## [0.2.0] - 2026-12-09
### Added
- Desktop app (Interviewer.app) with Interview, History, My profile, Legal documents and Settings tabs.
- One-click flow: Start → recording → transcription → analysis by Claude → Word report, all chained
  automatically. Optional auto-stop after a few minutes of silence; notification and report opening at the end.
- Native audio helper (Swift): records the call audio through a private macOS audio tap (no BlackHole, no
  virtual device visible to Teams/WhatsApp) and the microphone of your choice.
- Choice of microphone, call-audio source and listening device; the lists refresh by themselves when a
  headset or microphone is plugged in or removed.
- Window hidden from screen sharing and screenshots (option).
- Import your CV (PDF, Word, images): Claude updates your profile.
- Import legal documents (photos, scans, PDF of titre de séjour, autorisation de travail, contracts…):
  Claude extracts dates and conditions, masks document numbers, warns about upcoming deadlines, and the
  analysis uses this summary for every right-to-work question.
- Echo filter: if you don't wear headphones, the recruiter's voice picked up by your microphone is removed
  from your side of the transcript.
- Interview history with re-analysis (e.g. after updating your profile) and import of existing recordings.
- Claude API key stored in the macOS Keychain.
- Versioning: `pyproject.toml` as single source of truth, `scripts/bump_version.py`, this changelog.

### Changed
- Personal data (profile, legal situation, documents, interviews) moved out of the code: in
  `~/Library/Application Support/Interviewer` for the app, `data/` when run from source.
- The command line is optional (`interviewer process|reanalyse|gui`).

### Removed
- ffmpeg/BlackHole-based recorder of the CLI.

## [0.1.0] - 2026-12-09
### Added
- Command-line tool: record (ffmpeg + BlackHole), transcribe locally with Whisper, analyse with Claude,
  generate a Word debrief with a score per answer and recommended answers.
