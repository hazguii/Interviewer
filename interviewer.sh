#!/bin/zsh
# Usage: ./interviewer.sh record | process <file> | devices | report <transcript.json>
DIR="${0:A:h}"
exec "$DIR/.venv/bin/python" -m interviewer "$@"
