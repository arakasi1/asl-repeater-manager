#!/usr/bin/env bash
# Checks the Web SDR dock in a browser, on a running hub demo (tools/demo.sh start hub PORT), whose made-up Web SDR it
# uses: that it opens, hides and remembers, leaves the page its room, follows a change of band, says what is wrong when there
# is nothing to show, lets go when it is only watching, switches radios, and never connects where or when it shouldn't. And
# that a click listens: what would come out of the speakers is measured, and kept from them. The same for the page that a phone
# has in place of the dock.
#
#   tools/web-sdr-check.sh PORT [--browser firefox|webkit] [--shots DIR] [--only PART[,PART]...]
#
# Without --browser it is playwright-cli's own, a Chromium. Run it with the map on and off (--set site.network_map=no). It
# presses the buttons of the demo's Web SDR (full, stopped and so on), so not twice at once on one demo, and not on one that
# somebody is looking at. --shots writes pictures to DIR, to look at. What is checked is in tools/web-sdr-check/run.js, whose
# parts --only picks from.
#
# Exits 0 if all is right, 1 if anything isn't, and 2 for wrong usage or a demo or browser it can't use. Needs node, curl and
# playwright-cli, and the demo's ASL_RM_DEMO_STATE if it was started with one.
set -euo pipefail

TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  sed -n '8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

refuse() {
  echo "web-sdr-check: $1" >&2
  exit 2
}

for need in node playwright-cli curl; do
  command -v "$need" > /dev/null || refuse "needs $need"
done
[[ "${1:-}" =~ ^[0-9]+$ ]] || usage
port="$1"
shift
engine=() shots="" only=""
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || usage
  case "$1" in
    --browser) [[ "$2" =~ ^(firefox|webkit)$ ]] || usage; engine=(--browser="$2") ;;
    --shots) shots="$2" ;;
    --only) [[ "$2" =~ ^[a-z,]+$ ]] || usage; only="$2" ;;
    *) usage ;;
  esac
  shift 2
done

boot="$(curl -sf "http://127.0.0.1:$port/api/bootstrap")" || refuse "nothing answers on port $port; start a demo with: tools/demo.sh start hub $port"
[[ "$boot" == *'"web_sdr"'* ]] || refuse "the demo on port $port has no Web SDR for its visitors"
"$TOOLS/demo.sh" login "$port" admin > /dev/null || refuse "can't log in to the demo on port $port; was it started with this ASL_RM_DEMO_STATE?"
if [[ -n "$shots" ]]; then
  mkdir -p "$shots" || refuse "can't write to $shots"
  shots="$(cd "$shots" && pwd)"
fi

# A browser of this run's own, in a folder of its own, so runs side by side don't meet.
session="web-sdr-check-$port-$$"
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

browser open about:blank "${engine[@]}" > "$work/open.txt" 2>&1 || refuse "playwright-cli can't open a browser: $(tail -n 3 "$work/open.txt")"
{
  echo "async (page) => {"
  cat "$TOOLS/web-sdr-check/run.js" "$TOOLS/web-sdr-check/sound.js"
  node -e 'const [port, shots, only] = process.argv.slice(1);
    console.log(`return JSON.stringify(await checkWebSdr(page, ${JSON.stringify({ port, shots, user: "demo-admin", only: only.split(",").filter(Boolean) })}));`)' "$port" "$shots" "$only"
  echo "}"
} > "$work/check.js"
# In the background, so a signal is acted on at once and not when the run is over.
browser --raw run-code --filename="$work/check.js" > "$work/result.txt" 2>&1 &
wait $! || true
node -e 'const text = require("fs").readFileSync(process.argv[1], "utf8");
  let result;
  // Among other lines at times: playwright-cli also says here that there is a newer one.
  try { result = JSON.parse(JSON.parse(text.split("\n").find((line) => line.startsWith("\"{")))); } catch { console.error(`web-sdr-check: the browser gave up:\n${text.slice(0, 2000)}`); process.exit(2); }
  console.log(result.lines.join("\n"));
  process.exit(result.code)' "$work/result.txt"
