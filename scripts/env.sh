#!/usr/bin/env bash
# Makes env/*.env from the examples, with a random value for every change-me. What
# is already there stays, and a setting an example gained since then is added.
set -euo pipefail
cd "$(dirname "$0")/../env"
umask 077

for example in *.env.example; do
  file=${example%.example}
  new=; [ -f "$file" ] || { new=yes; : > "$file"; }
  while IFS= read -r line; do
    case $line in
      [A-Z]*=*)
        name=${line%%=*}
        ! grep -q "^$name=" "$file" || continue
        [ "${line#*=}" != change-me ] || line="$name=$(openssl rand -hex 16)"
        [ -n "$new" ] || echo "env/$file: added $name"
        ;;
      *) [ -n "$new" ] || continue ;;
    esac
    printf '%s\n' "$line" >> "$file"
  done < "$example"
  [ -z "$new" ] || echo "Made env/$file"
done
