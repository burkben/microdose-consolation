#!/usr/bin/env bash
# Puts the consolation bracket on GitHub Pages.
#
#   ./setup.sh                 first time: create the repo, upload Yahoo secrets,
#                              turn on Pages, run the first update
#   ./setup.sh --secrets-only  later: re-upload the Yahoo token (if the Action
#                              starts failing with invalid_grant)
#
# Secrets are read from your engine's .env and data/yahoo_token.json and piped
# straight into `gh secret set`. They are never printed or written to this repo.
set -euo pipefail

REPO_NAME="${REPO_NAME:-microdose-consolation}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ENGINE="${ENGINE_DIR:-$(cd "$HERE/.." && pwd)}"
ENV_FILE="$ENGINE/.env"
TOKEN_FILE="$ENGINE/data/yahoo_token.json"

die() { echo "setup: $*" >&2; exit 1; }
command -v gh >/dev/null 2>&1 || die "GitHub CLI not found. Install it with: brew install gh"
command -v git >/dev/null 2>&1 || die "git not found"
command -v python3 >/dev/null 2>&1 || die "python3 not found"
gh auth status >/dev/null 2>&1 || die "sign in to GitHub first: gh auth login"
[ -f "$ENV_FILE" ] || die "can't find $ENV_FILE"
[ -f "$TOKEN_FILE" ] || die "can't find $TOKEN_FILE (run: uv run warroom yahoo auth)"

OWNER="$(gh api user --jq .login)"
REPO="$OWNER/$REPO_NAME"

env_value() {
  # Trim whitespace and surrounding quotes, the way python-dotenv reads .env.
  grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- \
    | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' \
          -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//" \
          -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'
}

upload_secrets() {
  echo "Uploading Yahoo secrets to $REPO (values are not shown)"
  local v
  v="$(env_value YAHOO_CLIENT_ID)";     [ -n "$v" ] || die "YAHOO_CLIENT_ID is empty in $ENV_FILE"
  printf '%s' "$v" | gh secret set YAHOO_CLIENT_ID --repo "$REPO"
  v="$(env_value YAHOO_CLIENT_SECRET)"; [ -n "$v" ] || die "YAHOO_CLIENT_SECRET is empty in $ENV_FILE"
  printf '%s' "$v" | gh secret set YAHOO_CLIENT_SECRET --repo "$REPO"
  v="$(env_value YAHOO_REDIRECT_URI)"
  printf '%s' "${v:-oob}" | gh secret set YAHOO_REDIRECT_URI --repo "$REPO"
  python3 -c 'import json, sys; sys.stdout.write(json.load(open(sys.argv[1]))["refresh_token"])' "$TOKEN_FILE" \
    | gh secret set YAHOO_REFRESH_TOKEN --repo "$REPO"
  unset v
}

run_update() {
  for _ in 1 2 3 4 5 6; do
    if gh workflow run update.yml --repo "$REPO" >/dev/null 2>&1; then
      echo "Update started: https://github.com/$REPO/actions"
      return 0
    fi
    sleep 5
  done
  echo "Couldn't start the workflow yet. Run it from https://github.com/$REPO/actions"
}

if [ "${1:-}" = "--secrets-only" ]; then
  upload_secrets
  run_update
  exit 0
fi

cd "$HERE"

# Keep this folder out of the parent FantasyFootball repo (a local-only ignore).
if [ -d "$ENGINE/.git" ]; then
  exclude="$ENGINE/.git/info/exclude"
  mkdir -p "$(dirname "$exclude")"
  grep -qxF "consolation-tracker/" "$exclude" 2>/dev/null || echo "consolation-tracker/" >> "$exclude"
fi

# The Action's definition ships as workflow/update.yml; GitHub reads it from .github/workflows/.
mkdir -p .github/workflows
cp workflow/update.yml .github/workflows/update.yml

[ -d .git ] || git init -q -b main
git add -A
git commit -q -m "Consolation bracket tracker" || true

if gh repo view "$REPO" >/dev/null 2>&1; then
  echo "Repo $REPO already exists; reusing it"
  git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$REPO.git"
else
  gh repo create "$REPO" --public --source . --remote origin \
    --description "Seeds 8-14 consolation bracket for Monday Night Microdose"
fi

upload_secrets
git push -q -u origin main || die "push failed. If it mentions the workflow scope, run:
  gh auth refresh -s workflow && gh auth setup-git
then run ./setup.sh again."

# Serve Pages from the GitHub Actions workflow rather than a branch.
gh api -X POST "repos/$REPO/pages" -f build_type=workflow >/dev/null 2>&1 \
  || gh api -X PUT "repos/$REPO/pages" -f build_type=workflow >/dev/null

run_update
echo
echo "Site (ready in about 2 minutes): https://$OWNER.github.io/$REPO_NAME/"
echo "Same page with sample scores:    https://$OWNER.github.io/$REPO_NAME/?demo"
