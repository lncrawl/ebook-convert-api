#!/bin/sh
# Print the CHANGELOG.md section for a version, or fail if there is none.
#
# CHANGELOG.md is written by hand and is the only place release notes exist, so
# this is what the release workflow publishes. Failing when a section is missing
# is the point: it stops a version from shipping with nothing said about it.
#
# Usage: .github/release-notes.sh 0.3.1
set -eu

version="${1:-}"
if [ -z "$version" ]; then
	echo "usage: $0 <version>" >&2
	exit 2
fi
version="${version#v}"

changelog="$(dirname "$0")/../CHANGELOG.md"

# The dots are escaped so that 0.3.1 cannot match a heading like 0.3.10 or 0x3y1.
pattern=$(printf '%s' "$version" | sed 's/\./\\\\./g')

# Stops at the next version heading, or at the link definitions in the footer.
# The oldest section runs into those, and they belong to the file, not to any
# one release.
notes=$(awk -v pattern="$pattern" '
	$0 ~ "^## \\[" pattern "\\]" { found = 1; next }
	found && /^## / { exit }
	found && /^\[[^]]+\]:/ { exit }
	found { print }
' "$changelog")

if [ -z "$(printf '%s' "$notes" | tr -d '[:space:]')" ]; then
	echo "CHANGELOG.md has no '## [$version]' section. Move [Unreleased] into one first." >&2
	exit 1
fi

# Trim the blank lines that sit on either side of a section in the file.
printf '%s\n' "$notes" | sed -e '/./,$!d' | sed -e ':a' -e '/^\n*$/{$d;N;}' -e '/\n$/ba'
