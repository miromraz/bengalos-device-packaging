#!/bin/bash
# Run on the build host with the two Calls 4699208 trees after selector.patch.
# Only the second tree should have selector-name.patch.
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: $0 REFERENCE CANDIDATE" >&2; exit 2; }
here=$(dirname "$0")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
flags=(-DBASELINE)
for tree in "$@"; do
    {
        grep '^#define STR_IS_NULL_OR_EMPTY(' "$tree/src/calls-util.h"
        awk '/^(on_party_changed|set_party) \(/ { print "static void"; emit = 1 }
             emit { print }
             /^}/ { emit = 0 }' "$tree/src/calls-call-selector-item.c"
    } >"$tmp/selector.inc"
    # As in test-overlap.sh, set CC, RUN and PKG_CONFIG_LIBDIR for a cross test.
    ${CC:-cc} -Wall -Werror -O1 "${flags[@]}" -I"$tmp" "$here/test-selector.c" \
        $(pkg-config --cflags --libs gobject-2.0) -o "$tmp/probe"
    G_DEBUG=fatal-warnings ${RUN:-} "$tmp/probe"
    flags=()
done
