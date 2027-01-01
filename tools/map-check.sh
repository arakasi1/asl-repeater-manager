#!/usr/bin/env bash
# Checks what the network map draws, in a running hub demo (tools/demo.sh start hub PORT): puts the map in made-up states
# the demo doesn't show, and holds rules to the lines on the page, for example that none cross and everyone has just one.
#
#   tools/map-check.sh PORT [--cases a,b] [--widths 1440,390,360] [--theme NAME] [--reduced] [--shots DIR] [--web-sdr]
#   tools/map-check.sh --list                            # the states' names
#
# --cases checks only these states; --theme is a theme's id (dark, light, ...); --reduced asks for reduced motion;
# --shots writes a picture of the map in each state to DIR. The page isn't told of the demo's made-up Web SDR, which would
# cover part of the map; --web-sdr leaves it in. The states are in tools/map-check/states.js and the rules in
# tools/map-check/rules.js.
#
# Exits 0 if every state passes, 1 if any fails, and 2 for wrong usage or a demo or browser it can't use. Needs node and
# playwright-cli, and the demo's ASL_RM_DEMO_STATE if it was started with one.
set -euo pipefail

TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARTS="$TOOLS/map-check"

usage() {
  sed -n '5,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

refuse() {
  echo "map-check: $1" >&2
  exit 2
}

state_names() {
  node -e "$(cat "$PARTS/states.js"); console.log(Object.keys(STATES).join('\n'))"
}

for need in node playwright-cli curl; do
  command -v "$need" > /dev/null || refuse "needs $need"
done
if [[ "${1:-}" == "--list" ]]; then
  state_names
  exit 0
fi
[[ "${1:-}" =~ ^[0-9]+$ ]] || usage
port="$1"
shift
cases="" widths="1440,390,360" theme="" reduced=false shots="" web_sdr=false
while [[ $# -gt 0 ]]; do
  [[ "$1" == "--reduced" || "$1" == "--web-sdr" || $# -ge 2 ]] || usage
  case "$1" in
    --cases) cases="$2"; shift 2 ;;
    --widths) widths="$2"; shift 2 ;;
    --theme) theme="$2"; shift 2 ;;
    --shots) shots="$2"; shift 2 ;;
    --reduced) reduced=true; shift ;;
    --web-sdr) web_sdr=true; shift ;;
    *) usage ;;
  esac
done

[[ "$widths" =~ ^[1-9][0-9]{2,3}(,[1-9][0-9]{2,3})*$ ]] || refuse "--widths takes widths in pixels, as in 1440,390"
names="$(state_names)"
[[ -n "$cases" ]] || cases="$(paste -sd, <<< "$names")"
IFS=, read -ra wanted <<< "$cases"
for name in "${wanted[@]}"; do
  grep -qxF -- "$name" <<< "$names" || refuse "no state \"$name\"; tools/map-check.sh --list names them"
done

curl -sf "http://127.0.0.1:$port/api/health" > /dev/null || refuse "nothing answers on port $port; start a demo with: tools/demo.sh start hub $port"
cookie="$("$TOOLS/demo.sh" login "$port" admin)" || refuse "can't log in to the demo on port $port; was it started with this ASL_RM_DEMO_STATE?"
if [[ -n "$shots" ]]; then
  mkdir -p "$shots" || refuse "can't write to $shots"
  shots="$(cd "$shots" && pwd)"
fi

# A browser of this run's own, in a folder of its own, so runs side by side don't meet.
session="map-check-$port-$$"
work="$(mktemp -d)"
browser() {
  (cd "$work" && playwright-cli "-s=$session" "$@")
}
finish() {
  browser close > /dev/null 2>&1 || true
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

browser open about:blank > "$work/open.txt" 2>&1 || refuse "playwright-cli can't open a browser: $(tail -n 3 "$work/open.txt")"
worst=0
IFS=, read -ra sizes <<< "$widths"
for width in "${sizes[@]}"; do
  {
    echo "async (page) => {"
    cat "$PARTS"/{states,message,drawing,rules,run}.js
    node -e 'const [port, cookie, width, cases, theme, reduced, shots, webSdr] = process.argv.slice(1);
      const options = { port, cookie: cookie.replace("asl-rm=", ""), width: Number(width), cases: cases.split(","), theme, reduced: reduced === "true", shots, webSdr: webSdr === "true" };
      console.log(`return JSON.stringify(await checkMap(page, ${JSON.stringify(options)}));`)' \
      "$port" "$cookie" "$width" "$cases" "$theme" "$reduced" "$shots" "$web_sdr"
    echo "}"
  } > "$work/check.js"
  # In the background, so a signal is acted on at once and not when the run is over.
  browser --raw run-code --filename="$work/check.js" > "$work/result.txt" 2>&1 &
  wait $! || true
  code=0
  node -e 'const text = require("fs").readFileSync(process.argv[1], "utf8");
    let result;
    // Among other lines at times: playwright-cli also says here that there is a newer one.
    try { result = JSON.parse(JSON.parse(text.split("\n").find((line) => line.startsWith("\"{")))); } catch { console.error(`map-check: the browser gave up:\n${text.slice(0, 2000)}`); process.exit(2); }
    console.log(result.lines.join("\n"));
    process.exit(result.code)' "$work/result.txt" || code=$?
  [[ "$code" -le 1 ]] || exit 2
  [[ "$code" -eq 0 ]] || worst=1
done
exit "$worst"
