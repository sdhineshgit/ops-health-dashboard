#!/bin/sh
set -eu
base_tar=$1
layer_tar=$2
out_tar=$3

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -xf "$base_tar" -C "$work"
old_config=$(sed -n 's/.*"Config":"\([^"]*\)".*/\1/p' "$work/manifest.json")

if command -v sha256sum >/dev/null 2>&1; then
  hash_file() { sha256sum "$1" | awk '{print $1}'; }
elif command -v openssl >/dev/null 2>&1; then
  hash_file() { openssl dgst -sha256 "$1" | awk '{print $NF}'; }
else
  echo "The runner needs sha256sum or openssl."
  exit 1
fi
if ! command -v gzip >/dev/null 2>&1; then
  echo "The runner needs gzip."
  exit 1
fi

diff_hex=$(hash_file "$layer_tar")
gzip -c "$layer_tar" > "$work/new-layer.tar.gz"
blob_hex=$(hash_file "$work/new-layer.tar.gz")
mv "$work/new-layer.tar.gz" "$work/${blob_hex}.tar.gz"

cfg="$work/$old_config"
sed \
  -e 's#],"Cmd":\["python3"\]#,"TZ=Asia/Kolkata","DATABASE_PATH=/data/health.db","PYTHONDONTWRITEBYTECODE=1","PYTHONUNBUFFERED=1"],"Cmd":["python","-m","app.serve"],"WorkingDir":"/srv","User":"1000","ExposedPorts":{"8080/tcp":{}}#' \
  -e 's#"empty_layer":true}],"os":"linux"#"empty_layer":true},{"created":"2026-10-20T00:00:00Z","created_by":"COPY application"}],"os":"linux"#' \
  "$cfg" > "$cfg.mid"
awk -v diff="$diff_hex" '{
  sub(/\]}}$/, ",\"sha256:" diff "\"]}}")
  print
}' "$cfg.mid" > "$cfg"
rm -f "$cfg.mid"
grep -q 'app.serve' "$cfg"
grep -q "$diff_hex" "$cfg"
new_hex=$(hash_file "$cfg")
new_name="sha256:${new_hex}"
mv "$cfg" "$work/$new_name"

awk -v old="$old_config" -v cfg="$new_name" -v layer="${blob_hex}.tar.gz" '{
  gsub(old, cfg)
  sub(/\.tar\.gz"]}]$/, ".tar.gz\",\"" layer "\"]}]")
  print
}' "$work/manifest.json" > "$work/manifest.json.new"
mv "$work/manifest.json.new" "$work/manifest.json"
grep -q "$blob_hex" "$work/manifest.json"
set --
for f in "$work"/*; do
  set -- "$@" "$(basename "$f")"
done
tar -cf "$out_tar" -C "$work" "$@"
