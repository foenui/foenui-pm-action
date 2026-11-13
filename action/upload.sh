#!/usr/bin/env bash
set -euo pipefail

fail() { printf 'foenui-pm action: %s\n' "$*" >&2; exit 1; }
require_value() { [[ -n "$2" ]] || fail "input '$1' is required"; }

require_value source "$INPUT_SOURCE"
require_value package "$INPUT_PACKAGE"
require_value version "$INPUT_VERSION"
require_value os "$INPUT_OS"
require_value arch "$INPUT_ARCH"
require_value token "$INPUT_TOKEN"
require_value api_url "$INPUT_API_URL"
[[ -n "$INPUT_OWNER" ]] || fail "repository owner could not be detected"
[[ "$INPUT_OVERWRITE" == "false" ]] || fail "published artifacts are immutable; overwrite must be false"

owner="${INPUT_OWNER,,}"
organization="$INPUT_ORGANIZATION"
if [[ "$organization" == "auto" || -z "$organization" ]]; then
  owner_type="$INPUT_REPOSITORY_OWNER_TYPE"
  if [[ "$owner_type" != "User" && "$owner_type" != "Organization" ]]; then
    owner_type="$(python3 - "$GITHUB_EVENT_PATH" <<'PY'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        event = json.load(f)
    owner = ((event.get("repository") or {}).get("owner") or {})
    print(owner.get("type", ""))
except Exception:
    print("")
PY
)"
  fi
  if [[ "$owner_type" != "User" && "$owner_type" != "Organization" ]]; then
    [[ -n "${GITHUB_REPOSITORY:-}" ]] || fail "could not detect GitHub repository"
    api_response="$(mktemp)"
    api_config="$(mktemp)"
    chmod 600 "$api_config"
    printf 'header = "Authorization: Bearer %s"\nheader = "Accept: application/vnd.github+json"\n' "$GH_API_TOKEN" > "$api_config"
    if ! curl --silent --show-error --fail --connect-timeout 10 --max-time 30 --config "$api_config" \
      "https://api.github.com/repos/$GITHUB_REPOSITORY" --output "$api_response"; then
      rm -f -- "$api_response" "$api_config"
      fail "could not detect whether repository owner is a user or organization"
    fi
    owner_type="$(python3 - "$api_response" <<'PY'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        print(((json.load(f).get("owner") or {}).get("type")) or "")
except Exception:
    print("")
PY
)"
    rm -f -- "$api_response" "$api_config"
  fi
  case "$owner_type" in
    Organization) organization="true" ;;
    User) organization="false" ;;
    *) fail "GitHub API returned an unsupported repository owner type: $owner_type" ;;
  esac
fi
[[ "$organization" == "true" || "$organization" == "false" ]] || fail "organization must be auto, true or false"
[[ -f "$INPUT_SOURCE" && -r "$INPUT_SOURCE" ]] || fail "source file does not exist or is not readable: $INPUT_SOURCE"

filename="$INPUT_FILENAME"
if [[ -z "$filename" ]]; then filename="$(basename -- "$INPUT_SOURCE")"; fi
[[ "$filename" != "." && "$filename" != ".." && "$filename" != */* && "$filename" != *\\* ]] || fail "filename must be a basename without path separators"

local_sha="$(sha256sum -- "$INPUT_SOURCE" | awk '{print $1}')"
api_base="${INPUT_API_URL%/}"
response_file="$(mktemp)"
curl_config="$(mktemp)"
cleanup() { rm -f -- "$response_file" "$curl_config"; }
trap cleanup EXIT
chmod 600 "$curl_config"
printf 'header = "Authorization: Bearer %s"\n' "$INPUT_TOKEN" > "$curl_config"

http_code="$(curl --silent --show-error --fail-with-body \
  --connect-timeout 20 --max-time 1800 \
  --config "$curl_config" \
  --output "$response_file" --write-out '%{http_code}' \
  --request POST "$api_base/packages/upload" \
  --form-string "owner=$owner" \
  --form-string "organization=$organization" \
  --form-string "package=$INPUT_PACKAGE" \
  --form-string "version=$INPUT_VERSION" \
  --form-string "os=$INPUT_OS" \
  --form-string "arch=$INPUT_ARCH" \
  --form-string "overwrite=false" \
  --form-string "filename=$filename" \
  --form-string "expected_sha256=$local_sha" \
  --form "file=@$INPUT_SOURCE;filename=$filename" || true)"

if [[ ! "$http_code" =~ ^2[0-9][0-9]$ ]]; then
  detail="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("message") or d.get("error") or "")' "$response_file" 2>/dev/null || true)"
  [[ -n "$detail" ]] || detail="API returned HTTP $http_code"
  fail "$detail"
fi

field() {
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); v=d.get(sys.argv[2]); sys.exit(1) if v is None else print(str(v).lower() if isinstance(v,bool) else v)' "$response_file" "$1"
}
api_sha="$(field sha256)" || fail "API response is missing sha256"
url="$(field url)" || fail "API response is missing url"
checksum_url="$(field checksum_url)" || fail "API response is missing checksum_url"
size="$(field size)" || fail "API response is missing size"
success="$(field success)" || fail "API response is missing success flag"
[[ "$success" == "true" ]] || fail "API did not report a successful upload"
[[ "$api_sha" == "$local_sha" ]] || fail "server SHA-256 does not match the local file"

{
  printf 'url=%s\n' "$url"
  printf 'checksum_url=%s\n' "$checksum_url"
  printf 'sha256=%s\n' "$api_sha"
  printf 'size=%s\n' "$size"
} >> "$GITHUB_OUTPUT"
printf 'Uploaded %s (%s bytes)\n' "$filename" "$size"
printf 'Download URL: %s\n' "$url"
printf 'Checksum URL: %s\n' "$checksum_url"
printf 'SHA-256: %s\n' "$api_sha"
