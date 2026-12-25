#!/bin/sh
# Baut core/static/core/argon2_worker.js: Argon2id aus @noble/hashes in einer Datei (ADR-0006).
#
# Versionen und Prüfsummen der Pakete stehen in package-lock.json. Gleiche Versionen
# ergeben dieselbe Datei; ihre Prüfsumme steht in SHA256SUMS (core/test_argon2_worker.py).
#
#   sh scripts/argon2_worker/build.sh          bauen und Prüfsumme schreiben
#   sh scripts/argon2_worker/build.sh --check  nur nachbauen und vergleichen
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
target=core/static/core/argon2_worker.js
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cp "$here/package.json" "$here/package-lock.json" "$here/worker.mjs" "$work/"
cd "$work"
npm ci --ignore-scripts --no-audit --no-fund >&2
noble=node_modules/@noble/hashes
{
  echo "/*"
  echo " * Argon2id für die Chat-Passphrase. Nicht von Hand ändern: scripts/argon2_worker/build.sh"
  echo " * Enthält @noble/hashes $(node -p "require('./$noble/package.json').version") (https://github.com/paulmillr/noble-hashes)"
  echo " *"
  sed 's/^/ * /; s/ *$//' "$noble/LICENSE"
  echo
  echo " */"
} > banner.txt
node_modules/.bin/esbuild worker.mjs --bundle --format=iife --target=es2022 --charset=utf8 \
  --log-level=warning --outfile=bundle.js
cat banner.txt bundle.js > argon2_worker.js

if [ "${1:-}" = "--check" ]; then
  cmp argon2_worker.js "$root/$target"
  echo "Unverändert nachgebaut."
  exit 0
fi
cp argon2_worker.js "$root/$target"
cd "$root"
sha256sum "$target" > "$here/SHA256SUMS"
cat "$here/SHA256SUMS"
