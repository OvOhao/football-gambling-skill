#!/bin/zsh
# fotmob_ratings.sh — semi-auto player_ratings from FotMob, by team SLUG.
# Resolves slug->id via assets/fotmob_team_ids.json, fetches the team page in
# real Chrome (browser_fetch.sh, bypasses 403), parses __NEXT_DATA__
# (fotmob_extract.py). Output = player_ratings block (real squad heights +
# stat leaders: rating/xG/xA/chances). Polite, best-effort.
# Usage: fotmob_ratings.sh <team-slug> [--name "Germany"]   (slug e.g. germany, curacao)
set -e
D=~/.claude/skills/worldcup-prediction; PY=/opt/anaconda3/bin/python3
SLUG=$1; NAME=""; shift
while [[ $# -gt 0 ]]; do case $1 in --name) NAME=$2; shift;; esac; shift; done
ID=$($PY -c "import json;print(json.load(open('$D/assets/fotmob_team_ids.json')).get('$SLUG',''))")
[[ -z "$ID" ]] && { echo "{\"error\":\"slug '$SLUG' not in fotmob_team_ids.json\"}"; exit 1; }
TMP=$(mktemp)
$D/scripts/browser_fetch.sh "https://www.fotmob.com/teams/$ID/overview/$SLUG" --out "$TMP" >/dev/null 2>&1
$PY $D/scripts/fotmob_extract.py --team-json "$TMP" --team-name "${NAME:-$SLUG}"
rm -f "$TMP"
