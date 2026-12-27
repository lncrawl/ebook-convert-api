#!/bin/sh
# Validate a version and split it into the parts the image tags are built from.
#
# Output is `key=value` lines, ready to append to $GITHUB_OUTPUT. This is the one
# place that decides which tags float and which one is the fixed pin.
#
# Usage: .github/version-parts.sh 0.3.1
set -eu

version="${1:-}"
version="${version#v}"

# Semver, with an optional prerelease suffix. Anything else would produce image
# tags nobody can reason about.
if ! printf '%s' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$'; then
	echo "'$version' is not a semantic version (want 0.3.1 or 0.3.1-rc.1)" >&2
	exit 1
fi

major="${version%%.*}"
rest="${version#*.}"
minor="$major.${rest%%.*}"

prerelease=false
case "$version" in *-*) prerelease=true ;; esac

# A prerelease moves no floating tag at all: pushing a release candidate onto
# everyone who tracks `latest` is the failure this avoids.
floating=false
if [ "$prerelease" = false ]; then
	floating=true
fi

# No bare major tag while it is 0. Before 1.0 a minor release may break things,
# so a `v0` tag would carry someone from 0.3.x straight into an incompatible 0.4.
floating_major=false
if [ "$prerelease" = false ] && [ "$major" != 0 ]; then
	floating_major=true
fi

cat <<EOF
version=$version
major=$major
minor=$minor
prerelease=$prerelease
floating=$floating
floating_major=$floating_major
EOF
