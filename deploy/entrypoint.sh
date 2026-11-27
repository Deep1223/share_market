#!/bin/sh
set -eu

mkdir -p "${CANDLECAST_MARKET_DIR}" "${CANDLECAST_MODELS_DIR}" "${CANDLECAST_BACKUP_DIR}" \
  "$(dirname "${CANDLECAST_BROKER_FILE}")"

if [ -d /opt/candlecast/seed-models ]; then
  for source in /opt/candlecast/seed-models/*; do
    [ -f "$source" ] || continue
    target="${CANDLECAST_MODELS_DIR}/$(basename "$source")"
    [ -e "$target" ] || cp "$source" "$target"
  done
fi

exec "$@"
