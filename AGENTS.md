---
noindex: true
searchable: false
---

# AGENTS.md

Instructions for coding agents working in this repository. Don't add a
`CLAUDE.md`: Claude Code reads this file only when there isn't one. Skills live in `.claude/skills`, with a
symlink to each in `.agents/skills` for agents that look there.

## Project overview

This is the documentation site for [Pipecat](https://github.com/pipecat-ai/pipecat), hosted at [docs.pipecat.ai](https://docs.pipecat.ai). It's built with [Mintlify](https://mintlify.com/) and contains several hundred MDX files covering guides, API references, and deployment docs.

## Development commands

```bash
# Install the Node version in .nvmrc, then dependencies and Git hooks
nvm install
npm install

# Start local dev server
npx mint dev

# Check for broken links, matching what CI runs. Without --check-anchors an
# in-page link to a heading that doesn't exist passes locally and fails in CI;
# note that <ParamField> does not create an anchor, only headings do.
npx mint broken-links --check-anchors --check-redirects

# Lint frontmatter metadata: title/description uniqueness, lengths,
# llms.txt + llms-full.txt staleness (also runs in CI)
node scripts/docs-meta-lint.mjs

# Verify every `from pipecat... import ...` in a code sample resolves against
# the framework source. This is a CI check: CI clones pipecat itself (the latest
# release, or main for next/pipecat). Running it locally is optional and only
# meaningful when ../pipecat is on the revision the docs describe — against a stale or
# feature-branch checkout it can pass an import CI will reject, or reject one
# CI accepts. --fix rewrites unambiguous renames.
node scripts/check-imports.mjs [--pipecat PATH]

# Compare the API reference, code samples and CLI pages with pipecat's source
# (also runs in CI). Maintainer guide: scripts/check-reference.md
python3 scripts/check-reference.py [--pipecat PATH]

# Tests for the scripts in scripts/ (also run in CI when they change)
python3 -m unittest discover -s scripts/tests

# Collect what a community integration review needs. CI runs this and then an
# agent with scripts/review-integration.md on every PR that adds a community
# page (.github/workflows/review-integration.yml), and comments on the PR.
# Add --check to fail on a missing hard requirement, as check-integration.yml does.
python3 scripts/review-integration.py --pr NUMBER --out DIR

# Check that every listed community integration still installs and imports
# (needs Docker). CI runs this monthly and opens a report issue
# (.github/workflows/monthly-integrations.yml); the integration-followup skill
# in .claude/skills acts on it.
python3 scripts/check-integrations.py check --out DIR [--only NAME]
python3 scripts/check-integrations.py report --results DIR/results.json

# Regenerate llms.txt (tiered index) and llms-full.txt (full content dump)
# after adding, moving, retitling, or editing pages
# (CI fails if the checked-in files are stale)
node scripts/gen-llms-txt.mjs

# Format the whole site with Prettier
npm run format
```

## Branches

`main` holds docs for what has shipped. Docs for unreleased software go in a
holding branch: `next/pipecat`, `next/cloud`, or `next/client-web` (web client
SDK and transports). Before starting a change, decide which one it describes,
branch from it, and use it as the PR base. See
`.github/DEPLOYMENT.md`.

## Project structure

The content directories correspond one-to-one with the navigation tabs in `docs.json`:

```
docs.json          # Site config: navigation, tabs, theme, metadata
overview/          # Intro and ecosystem overview
pipecat/           # Pipecat framework docs (fundamentals, learn, features, telephony, deployment)
client/            # Client SDK docs (concepts, guides)
pipecat-flows/     # Pipecat Flows docs
pipecat-cloud/     # Pipecat Cloud docs (fundamentals, guides, security)
api-reference/     # Reference for server, client, CLI, Flows, and Cloud REST
snippets/          # Reusable MDX snippets (shared across pages)
images/ logo/ videos/   # Static assets
```

## Content conventions

Writing style (what to document, what to leave out, page templates, how to
size an edit) is in [STYLE.md](STYLE.md). Read it before writing or editing a
page. This section covers frontmatter, navigation, and components.

### MDX frontmatter

Every page needs a `title` and a `description`. The frontmatter `title` becomes
the `<title>` tag, the H1, the llms.txt entry, and the citation label in AI
tools (Kapa, Pipecat Context Hub) — so it must be unique across the site and
self-describing without navigation context. `sidebarTitle` controls only the
sidebar label; use it to keep nav labels short when the title carries context.

```mdx
---
title: "Deepgram Speech-to-Text"
sidebarTitle: "Deepgram"
description: "Streaming STT with DeepgramSTTService and DeepgramFluxSTTService: Nova models, Flux turn detection, and SageMaker variants."
---
```

Conventions (enforced by `scripts/docs-meta-lint.mjs`, which runs in CI):

- **Titles**: short and readable — the title renders verbatim as the page H1.
  ≤ 50 chars; no ` - Pipecat` suffix (Mintlify appends it). Duplicate titles
  are tolerated (they only warn), but every page's **effective unfurl title**
  — `"og:title"` if set, else `title` — must be globally unique. When two
  pages legitimately share a short title (e.g. `Daily WebRTC Transport` across
  SDKs), add a disambiguating `"og:title"`: e.g.
  `"og:title": "Daily WebRTC Transport - iOS SDK"`. Titles over 30 chars
  require a `sidebarTitle`.
- **Descriptions**: 110–140 chars target (50–160 hard band); include the class
  names the page documents and the literal modality acronym (STT/TTS/LLM/VAD)
  where relevant; avoid boilerplate openers like "service implementation using".
- After adding, moving, retitling, or editing a page, run
  `node scripts/gen-llms-txt.mjs` to regenerate the checked-in `llms.txt` and
  `llms-full.txt` — CI fails if either is stale.

### Adding pages to navigation

All pages must be registered in `docs.json` under `navigation.tabs[].groups[].pages`. The path is relative to the repo root without the `.mdx` extension (e.g., `"overview/introduction"`).

### Redirects

Add an entry to `docs.json` `redirects` only when an existing, published page
moves or is deleted, so its old URL keeps working. A new page has no old URL
and needs no redirect.

Most of the existing entries map `/server/...` to `/api-reference/server/...`.
They date from when the server reference moved under `/api-reference`, and they
only cover pages that existed at that point. Don't copy that pattern for a new
service page: a `/server/services/...` source for a page that never lived there
redirects a URL nobody has.

### Mintlify components

Use Mintlify's built-in components for structured content:

- `<Tip>`, `<Note>`, `<Warning>`, `<Info>` — callout blocks
- `<Steps>`, `<Step>` — numbered step sequences
- `<Tabs>`, `<Tab>` — tabbed content (e.g., Python vs JS examples)
- `<Card>`, `<CardGroup>` — linked card grids
- `<Accordion>`, `<AccordionGroup>` — collapsible sections
- `<Frame>` — image wrapper with caption support
- `<CodeGroup>` — multi-language code block switcher

## Formatting

Prettier is configured via `.prettierrc`:

- 2-space indentation (spaces, not tabs)
- Double quotes
- Semicolons enabled

A husky pre-commit hook runs lint-staged, which formats staged files. The whole
site is Prettier-clean, so `npm run format` should be a no-op on a clean tree.

## CI/CD

A GitHub Actions workflow (`.github/workflows/broken-links.yml`) runs `mint broken-links --check-anchors --check-redirects` on PRs and pushes to `main`. It comments on PRs if broken links are detected. Run it with the same flags locally — the bare command skips anchor checking.

## Pipecat source reference

The main Pipecat framework repo is typically located at `../pipecat` (sibling directory). Cross-reference it when documenting API behavior or verifying parameter names against source code.
