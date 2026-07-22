#!/bin/zsh
# browser_fetch.sh — load a bot-blocked / JS-heavy sports page in REAL Chrome
# (agent-browser) and dump embedded structured data. FBref/Sofascore/FotMob
# return 403 to curl/WebFetch; a real browser passes. Their JSON APIs stay
# Cloudflare-challenged, so we extract from the RENDERED page:
#   Next.js sites (FotMob): __NEXT_DATA__ JSON (default) | else --text
# best-effort: sites change & rate-limit. Polite 2s sleep; keep volume low;
# respect each site's ToS (personal-research use).
# Usage: browser_fetch.sh URL [--text] [--session NAME] [--out FILE]
set -e
export PATH="$HOME/.npm-global/bin:$PATH"
PY=/opt/anaconda3/bin/python3
URL=$1; MODE=next; SESS=wcfetch; OUT=/dev/stdout; shift
while [[ $# -gt 0 ]]; do case $1 in
  --text) MODE=text;; --next-data) MODE=next;;
  --session) SESS=$2; shift;; --out) OUT=$2; shift;; esac; shift; done
agent-browser --session $SESS open "$URL" >/dev/null 2>&1
agent-browser --session $SESS wait --load networkidle >/dev/null 2>&1 || true
sleep 2
if [[ $MODE == next ]]; then
  agent-browser --session $SESS eval 'var n=document.getElementById("__NEXT_DATA__");n?n.textContent:"__NONE__"' 2>/dev/null \
    | $PY -c "import json,sys; s=sys.stdin.read().strip(); print(json.loads(s) if s.startswith(chr(34)) else s)" > $OUT
else
  agent-browser --session $SESS eval 'document.body.innerText' 2>/dev/null \
    | $PY -c "import json,sys; s=sys.stdin.read().strip(); print(json.loads(s) if s.startswith(chr(34)) else s)" > $OUT
fi
