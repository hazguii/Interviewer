# Interviewer

A macOS app that turns each job interview into a debrief. Press **Start** when the interview
begins and **Stop** at the end (or let it stop by itself after a silence). The app then:

1. transcribes the conversation **on your Mac** (Whisper), keeping your voice and the recruiter's apart;
2. has the AI (**Claude** by default, or **Gemini**) extract every question, grade your answer /10, explain the grade and write the best answer
   you could have given, using your CV and your legal situation (VLS-TS travailleur temporaire…);
3. writes a **Word report** in the language of the interview (French or English) and opens it.

## Install / update

Requirements: a Mac with Apple Silicon and macOS 14.2+, Homebrew, Xcode command line tools.

```bash
cd ~/Documents/Interviewer
brew install ffmpeg python@3.13
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/pip install -e .
scripts/build_app.sh            # builds and installs ~/Applications/Interviewer.app
```

Then open **Interviewer** from Spotlight or Launchpad. Run `scripts/build_app.sh` again after any code change.

### First launch
1. **Settings → AI service**: choose Claude or Gemini and paste its API key (stored in your Keychain).
   - Claude: sign in once with `ant auth login` (no key needed), or create a key at
     <https://platform.claude.com/settings/keys>. Claude Console account, billed per use.
   - Gemini: create a key at <https://aistudio.google.com/apikey>. On Google's free tier, Google may use
     what you send to improve its products; the paid tier does not.
2. **My profile → Import my CV**: the AI fills in your profile. Complete it by hand (numbers, STAR stories).
3. **Legal documents → Add documents**: photos/scans/PDFs of your titre de séjour, VLS-TS validation,
   autorisation de travail, contract… The AI writes a summary and warns about deadlines.
4. On the first recording macOS asks for permission to use the **microphone** and **system audio
   recording**: allow both (System Settings › Privacy & Security if you said no).

## Mock interview (practice with an AI recruiter)
In the **Mock interview** tab, describe the position or paste the job ad, choose the type (mixed, HR,
technical), the tone, the number of questions and the language, then press **Start**:
- the recruiter speaks each question out loud (macOS voice) and shows it on screen;
- answer out loud: your answer ends after a few seconds of silence, or press **Space**;
- it reacts to your answers, asks follow-ups when they are vague, and closes the interview;
- **Repeat the question** and **End the interview** are available at any time;
- at the end you get the usual debrief (scores, best answers, Word report), also listed in History.

Use headphones. For a more natural voice, download a Premium or Enhanced voice (e.g. Thomas or Audrey
in French, Ava in English) in System Settings › Accessibility › Spoken Content › System voice › Manage
Voices…; the app lists them first.

## During an interview
- **Your microphone**: the mic you speak into (headset, AirPods, built-in…).
- **Call audio**: "Sound played by this Mac" captures Teams / WhatsApp / Meet / Zoom, with no setup.
  Choose "None" for an in-person interview (one mic records both people).
- **You listen on**: your headphones or speakers.
- The lists update by themselves when you plug a headset or a mic in or out.
- Headphones give the cleanest result. Without them the app filters out the echo of the recruiter.

## Privacy
- Teams/WhatsApp are not notified: the app shares the microphone (macOS allows it) and reads the sound through
  a private audio tap that adds no device they could see. The menu-bar microphone dot is shown only to you.
- The window is hidden from screen sharing and screenshots (Settings). To be safe, share a window, not
  your whole screen.
- Audio is transcribed locally. Only text (transcript, profile) and documents you import are sent to the AI service you chose.
- Recording someone without telling them may be illegal where you or they are: tell the recruiter or ask for consent.

## Where things are
| What | Where |
|---|---|
| App data: profile, legal summary, documents, interviews (audio, transcript, report) | `~/Library/Application Support/Interviewer` (Settings › Open the data folder) |
| General legal rules used by the analysis | `config/legal_context.md` |
| Version number | `pyproject.toml` (`version = …`) |

## Development
```bash
.venv/bin/python -m interviewer.gui.app      # run from source (uses ./data)
.venv/bin/interviewer process recording.m4a --context "Company, job"
.venv/bin/python scripts/bump_version.py patch|minor|major [--release]   # like mvn versions:set
```
Code: `interviewer/` (Python: pipeline, transcription, AI analysis (Claude or Gemini), report, Qt GUI) and
`native/audiotap.swift` (device list/hot-plug, microphone and system-audio capture).
The git repository is **local only** — do not add a remote.
