# Deployment & Release Process

## Overview

| Branch            | Holds                           | URL                             | Updated by            |
| ----------------- | ------------------------------- | ------------------------------- | --------------------- |
| `production`      | The live site                   | https://docs.pipecat.ai         | Release to Production |
| `main`            | Ready to ship (staging)         | https://daily-main.mintlify.app | Merged PRs            |
| `next/pipecat`    | Waiting on a Pipecat release    | Branch preview                  | Merged PRs, sync      |
| `next/cloud`      | Waiting on a Cloud release      | Branch preview                  | Merged PRs, sync      |
| `next/client-web` | Waiting on a web client release | Branch preview                  | Merged PRs, sync      |

Mintlify's **deployment branch** is set to `production` (Dashboard → Settings →
Deployment → Git Settings), so merging a PR never touches the live site.

Everything on `main` must be safe to publish at any time. Docs for unreleased
software go in that software's holding branch, so each can ship on its own
schedule.

## Which branch a PR goes to

- **Docs bot PRs** are routed by the workflow in each source repo:

  | Source repo                     | Head branch            | Base              |
  | ------------------------------- | ---------------------- | ----------------- |
  | `pipecat`                       | `docs/pr-N`            | `next/pipecat`    |
  | `pipecat-cloud`                 | `docs/cloud-pr-N`      | `next/cloud`      |
  | `pipecat-client-web`            | `docs/client-web-pr-N` | `next/client-web` |
  | `pipecat-client-web-transports` | `docs/transports-pr-N` | `next/client-web` |

  The **Check base branch** workflow enforces this. To publish one now, because
  what it documents has already shipped, target `main` and add the `release-now`
  label.

- **Other PRs** go to `main`, unless they describe something unreleased. The
  checks on `main` compare with the latest Pipecat release, which catches
  unreleased Pipecat classes, parameters and imports. They can't catch
  unreleased behavior described in prose, or anything unreleased in Cloud or the
  client SDKs, so check that in review.

## Staging

- Merging any PR into `main` triggers the **Mintlify Preview** workflow, which
  redeploys the stable staging preview at **https://daily-main.mintlify.app**.
  Staging always reflects the current tip of `main`.
- Open pull requests targeting `main` get their own per-branch preview
  (URL pattern `https://daily-<branch>.mintlify.app`, with slashes replaced by
  dashes). The workflow posts and keeps updated a single preview-link comment on
  the PR.

## Releasing to production

Actions → **Release to Production** → Run workflow, and pick what to release:

- **none** publishes `main` as it is. Use this for community integrations, fixes
  and other interim releases.
- **pipecat**, **cloud** or **client-web** merges that holding branch into
  `main`, checks the result, and publishes it. The other branches stay held.

Publish the software release first. The checks run against the latest Pipecat
release, and nothing is pushed if they fail.

## Keeping holding branches current

**Sync holding branches** merges `main` into every `next/*` branch after each
push to `main`, regenerating `llms.txt` and `llms-full.txt`. If a page itself
conflicts, that branch's job fails and its summary shows the commands to merge by
hand. Don't delete `next/*` branches.

## Workflows

- `.github/workflows/mintlify-preview.yml` — staging, holding-branch and per-PR
  previews via the Mintlify preview API.
- `.github/workflows/promote-to-production.yml` (display name: **Release to
  Production**) — releases to `production`.
- `.github/workflows/sync-holding-branches.yml` — merges `main` into `next/*`.
- `.github/workflows/check-base-branch.yml` — keeps bot PRs on their branch.

## Configuration

Repository → Settings → Secrets and variables → Actions:

- **Secret** `MINTLIFY_API_KEY` — Mintlify admin API key (prefixed `mint_`).
- **Variable** `MINTLIFY_PROJECT_ID` — Mintlify project ID.

Both values come from the Mintlify dashboard's API keys page. The preview
workflow fails if either is missing.

- **Secrets** `DOCS_BOT_APP_ID` and `DOCS_BOT_PRIVATE_KEY` — the docs bot GitHub
  App, the same one the source repos use. Releasing a holding branch needs them.

Branch rules (Settings → Rules → Rulesets) for `main`: require a review and the
`check-base-branch`, `check-imports` and `check-reference` checks, with the docs
bot app on the bypass list. The app needs that to push a release to `main`.

## Common tasks

- **View staging** — https://daily-main.mintlify.app
- **View a PR's preview** — see the preview comment on the PR, or visit
  `https://daily-<branch>.mintlify.app`, with slashes replaced by dashes.
- **Roll back production** — revert the offending commit(s) on `main`, then run
  **Release to Production**. Do not push directly to `production`; doing so
  diverges it from `main` and the next release will fail.
