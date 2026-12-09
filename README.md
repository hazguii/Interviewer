# Interviewer — debrief automatique de tes entretiens

Records an interview (your voice + the recruiter's), transcribes it **locally** with Whisper,
then Claude extracts every question, grades your answer /10, explains why, and writes the
best answer you could have given — taking your profile and your legal situation
(VLS-TS travailleur temporaire) into account. The result is a Word document written in the
language of the interview (French or English).

```
recording (.wav) ──► Whisper on your Mac ──► transcript ──► Claude ──► reports/2026-12-09_Company_Job.docx
```

## 1. One-time setup

```bash
cd ~/Documents/Interviewer
brew install ffmpeg                     # already done
/opt/homebrew/bin/python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt   # already done
brew install anthropics/tap/ant && ant auth login   # Claude API sign-in (or: export ANTHROPIC_API_KEY=sk-ant-...)
```

**Fill in `config/profile.md`** (CV, experience, dates of your titre de séjour, salary expectations).
The suggested answers use only what is written there, so the more detail, the better.
`config/legal_context.md` holds the rules about your visa; update it if your situation changes.

### To record video-call interviews (Teams, Meet, Zoom...) — BlackHole

With headphones, your mic cannot hear the recruiter, so the call audio is captured with the free
virtual device **BlackHole**:

1. `brew install --cask blackhole-2ch` (asks for your Mac password), then restart the Mac.
2. Open **Audio MIDI Setup** → `+` → **Create Multi-Output Device** → tick **BlackHole 2ch** and your
   headphones/speakers (put the headphones first, tick "Drift correction" on BlackHole).
3. Before an interview, set **System Settings → Sound → Output** to that Multi-Output Device
   (or select it as the speaker in Teams/Zoom). You hear the call normally, and BlackHole gets a copy.
4. Your terminal app must be allowed to use the microphone
   (System Settings → Privacy & Security → Microphone).

Result: your voice goes on the left channel and the recruiter's on the right, so the transcript
knows exactly who said what.

## 2. Usage

```bash
./interviewer.sh devices                                   # list audio inputs
./interviewer.sh record --context "Capgemini, Data Engineer, Paris"
#   ... interview ... press Ctrl+C at the end → transcription + analysis + report

./interviewer.sh record --system none                      # in-person interview: mic only
./interviewer.sh process ~/Downloads/teams_recording.mp4   # existing audio/video file
./interviewer.sh report reports/transcripts/interview_2026-12-09_14-00.json   # re-run the analysis only
```

Options: `--lang fr|en` (force the language), `--context "..."` (company, job, round — helps a lot),
`--delete-audio` (delete the recording after the report), `--mic "MacBook"` (choose the mic).

Outputs:
- `reports/<date>_<company>_<job>.docx` — the debrief (overall score, summary table, each question with
  your answer, score, analysis, recommended answer, tips; questions to prepare; full transcript).
- `reports/transcripts/` — the raw transcript (.txt / .json) and Claude's analysis (.analysis.json).
- `recordings/` — the audio.

## Notes
- **Consent:** tell the recruiter you are recording (or ask). Recording someone without their
  knowledge can be illegal depending on the country, and recordings are personal data. Keep them
  private, and use `--delete-audio` if you don't need them.
- Transcription runs on your Mac (Apple Silicon). The first run downloads the Whisper model (~1.5 GB).
  Only the text transcript is sent to Claude, never the audio.
- Cost: one Claude Opus 5.5 call per interview, typically a few tens of cents for a 45-minute interview.
- The legal advice is general guidance, not legal advice: check service-public.fr / ANEF for current
  thresholds and procedures.
