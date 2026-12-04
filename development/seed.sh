#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p work/ha-config
for file in configuration.yaml dashboard.yaml; do
  if [ ! -e "work/ha-config/$file" ]; then
    cp "development/homeassistant/$file" "work/ha-config/$file"
  fi
done
