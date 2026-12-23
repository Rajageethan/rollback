#!/bin/bash
# Runs once on a new server, after Docker is installed. Makes .env, then starts the proxy and
# Rollback. The shops start with the first deploy.
set -euo pipefail
cd "$(dirname "$0")/.."

umask 077 # only root may read .env
if [ -e .env ]; then
  echo ".env already exists, so this server is already set up" >&2
  exit 1
fi
sed -e "s|^SHOP_IMAGE=.*|SHOP_IMAGE=ghcr.io/rajageethan/rollback-shop|" \
  -e "s|^PROXY_PORT=.*|PROXY_PORT=80|" \
  -e "s|^RESTART=.*|RESTART=unless-stopped|" \
  -e "s|^DEPLOY_KEY=.*|DEPLOY_KEY=$(openssl rand -hex 32)|" \
  -e "s|^OWNER_KEY=.*|OWNER_KEY=$(openssl rand -hex 32)|" \
  -e "s|^GITHUB_REPO=.*|GITHUB_REPO=Rajageethan/rollback|" \
  .env.example > .env

docker compose up -d --build --no-deps proxy rollback
