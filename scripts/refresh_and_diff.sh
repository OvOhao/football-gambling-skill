#!/bin/zsh
# refresh_and_diff.sh — the ~T-75min pre-bet refresh, in one command.
#
# Operationalises the information-speed playbook (references/data_sources.md
# "Information SPEED & freshness"): before acting on ANY edge, take a SECOND
# snapshot at ~T-75min with the CONFIRMED XIs + a fresh market read, diff it
# against the early (predicted-XI) snapshot, and let the news radar flag any
# move the market priced in that you can't yet explain.
#
# You (the agent) still gather the confirmed XIs via web tools FIRST and write
# them into NEW_EXTRA_JSON (player_ratings + confirmed lineups, fastest source
# per the speed table: Sofascore/FotMob/official X). This script does the
# mechanical rest.
#
# Usage:
#   refresh_and_diff.sh FIXTURE_ID HOME AWAY VENUE_ID KICKOFF_UTC \
#       NEW_EXTRA_JSON OLD_SNAPSHOT [OUT_DIR]
set -e
SKILL=~/.claude/skills/worldcup-prediction
PY=/opt/anaconda3/bin/python3
FX=$1; HOME_T=$2; AWAY_T=$3; VENUE=$4; KO=$5; EXTRA=$6; OLD=$7
OUT=${8:-$SKILL/snapshots}
set -a; source $SKILL/.env; set +a

echo "== 1) T-75min snapshot (confirmed XIs + fresh market) =="
RES=$($PY $SKILL/scripts/snapshot.py --fixture-id "$FX" --home "$HOME_T" \
  --away "$AWAY_T" --venue-id "$VENUE" --kickoff-utc "$KO" --out "$OUT" \
  --extra-json "$EXTRA" --lineups-confirmed)
echo "$RES"
NEW=$(echo "$RES" | $PY -c 'import sys,json;print(json.load(sys.stdin)["snapshot"])')
NEW=$SKILL/$NEW
[[ -f "$NEW" ]] || NEW=$(echo "$RES" | $PY -c 'import sys,json;print(json.load(sys.stdin)["snapshot"])')

echo "\n== 2) line_movement + NEWS RADAR (old -> new) =="
$PY $SKILL/scripts/line_movement.py --old "$OLD" --new "$NEW" \
  | $PY -c '
import sys,json
d=json.load(sys.stdin)
print(json.dumps({"minutes_to_kickoff":d.get("minutes_to_kickoff"),
  "lineups_confirmed":d.get("lineups_confirmed"),
  "fair_probability_shift":d.get("fair_probability_shift"),
  "news_radar":d.get("news_radar")}, indent=2, ensure_ascii=False))'

echo "\n== 3) ESPN live status (state cross-check) =="
curl -s "http://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/scoreboard" \
  | $PY -c "
import sys,json
try:
  for e in json.load(sys.stdin).get('events',[]):
    if any(t in e.get('name','') for t in ['$HOME_T','$AWAY_T']):
      print('  ',e['name'],'->',e['status']['type']['description'])
except Exception as ex: print('  espn parse:',ex)"
echo "\n>> If the radar says MATERIAL MOVE and you have no news for it, STOP:"
echo ">> find what the market saw before re-running EDGE/kelly."
