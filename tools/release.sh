#!/usr/bin/env bash
# Write a fork release's version and changelog entry. The commit is left to you.
#
#   tools/release.sh X.Y.Z+forkN < bullets     # "* text" or "- text", wrapped lines indented
#   tools/release.sh X.Y.Z+forkN               # on a terminal, opens $EDITOR
#
# It works on the checkout it lives in. The entry gets the previous entry's name
# and email and today's date. If anything is refused, no file changes.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHANGELOG="$REPO/debian/changelog"
INIT="$REPO/smelite/__init__.py"

die() {
  echo "release.sh: $*" >&2
  exit 1
}

[[ $# -eq 1 && "$1" != -* ]] || { sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2; }
version="$1"
number='(0|[1-9][0-9]*)'  # dpkg reads 048 as 48, so a leading zero would pass as a newer version
[[ "$version" =~ ^$number\.$number\.$number\+fork$number$ ]] || die "the version must look like X.Y.Z+forkN, with no leading zeros, got '$version'"

code_version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$INIT")"
[[ -n "$code_version" && "$code_version" != *$'\n'* ]] || die "expected one __version__ line in $INIT"
log_version="$(dpkg-parsechangelog -l "$CHANGELOG" -S Version)"
[[ -n "$log_version" ]] || die "no version in $CHANGELOG"
for current in "$code_version" "$log_version"; do
  dpkg --compare-versions "$version" gt "$current" || die "$version is not above the current $current"
done

header="$(sed -n '1p' "$CHANGELOG")"
maintainer="$(sed -n '/^ -- /{s/^ -- \(.*>\)  .*/\1/p;q}' "$CHANGELOG")"
[[ "$header" == *" ($log_version) "* && -n "$maintainer" ]] || die "can't read the newest entry of $CHANGELOG"

scratch="$(mktemp -d)"
new_changelog=""
new_init=""
old_init=""
cleanup() {
  rm -rf "$scratch"
  rm -f "$new_changelog" "$new_init" "$old_init"
}
trap cleanup EXIT

if [[ -t 0 ]]; then
  draft="$scratch/entry"
  printf '\n# Bullets for %s: "* text" or "- text", wrapped lines indented.\n# Lines starting with "# " are dropped. Leave it empty to stop.\n' \
    "$version" > "$draft"
  # Through sh, as git does, so an EDITOR with arguments works.
  editor="${EDITOR:-editor}"
  sh -c "$editor \"\$@\"" "$editor" "$draft" || die "the editor failed"
  input="$(sed '/^#\( \|$\)/d' "$draft")"
else
  input="$(cat)"
fi

# The first bullet's indent is the margin. A marker there starts a bullet; anything further in
# belongs to it, sub-bullets included, and keeps its depth below the changelog's own four spaces.
bullets=()
margin=-1
bare='^[[:space:]]*[*-][[:space:]]*$'
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line//$'\t'/    }"
  line="${line%"${line##*[![:space:]]}"}"
  [[ -n "$line" ]] || continue
  text="${line#"${line%%[! ]*}"}"
  indent=$((${#line} - ${#text}))
  [[ ! "$line" =~ $bare ]] || die "a bullet with no text"
  if [[ "$text" == [*-]" "* ]] && ((margin < 0 || indent <= margin)); then
    ((margin >= 0)) || margin=$indent
    text="${text:2}"
    bullets+=("  * ${text#"${text%%[! ]*}"}")
  else
    ((margin >= 0)) || die "the entry must start with a bullet ('* ' or '- '), got: $text"
    depth=$((indent - margin + 2))
    ((depth >= 4)) || depth=4
    printf -v pad '%*s' "$depth" ''
    bullets+=("$pad$text")
  fi
done <<< "$input"
((${#bullets[@]})) || die "the entry is empty"

# Both new files are built and checked beside the old ones, then renamed into place.
# The copies are for the file modes, which mktemp would otherwise narrow.
new_changelog="$(mktemp "$CHANGELOG.XXXXXX")"
new_init="$(mktemp "$INIT.XXXXXX")"
old_init="$(mktemp "$INIT.XXXXXX")"
cp -p "$CHANGELOG" "$new_changelog"
cp -p "$INIT" "$new_init"
cp -p "$INIT" "$old_init"
{
  printf '%s\n\n' "${header/"($log_version)"/"($version)"}"
  printf '%s\n' "${bullets[@]}"
  printf '\n -- %s  %s\n\n' "$maintainer" "$(date -R)"
  cat "$CHANGELOG"
} > "$new_changelog"
sed "s/^__version__ = \".*\"\$/__version__ = \"$version\"/" "$INIT" > "$new_init"

parsed="$(dpkg-parsechangelog -l "$new_changelog" -S Version)"
[[ "$parsed" == "$version" ]] || die "dpkg-parsechangelog reads '$parsed' from the new changelog, not $version"
old_size="$(stat -c %s "$CHANGELOG")"
(($(stat -c %s "$new_changelog") > old_size)) || die "the new changelog did not grow"
tail -c "$old_size" "$new_changelog" | cmp -s - "$CHANGELOG" || die "the new changelog does not end with the old one"

mv "$new_init" "$INIT"
if ! mv "$new_changelog" "$CHANGELOG"; then
  mv "$old_init" "$INIT"
  die "couldn't replace $CHANGELOG"
fi

echo "Wrote $version to smelite/__init__.py and debian/changelog."
echo "Check them, then commit as: Release $version"
