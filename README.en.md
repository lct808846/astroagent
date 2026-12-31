<div align="center">
  <img src="frontend/public/siderfolio-logo.png" alt="Firmament logo" width="88" height="88" />
  <h1>Firmament</h1>
  <p><a href="README.md" lang="zh-CN">简体中文</a> · <strong>English</strong></p>
  <p><strong>An AI-assisted workbench for astronomy research</strong></p>
  <p>Institute of Astronomy and Information, <a href="https://www.dali.edu.cn/twy/">Dali University</a></p>
  <p><a href="https://www.siderfolio.com/">Website</a> · <a href="https://www.siderfolio.com/login">Sign in</a></p>
</div>

## Overview

Firmament, developed in the AstroAgent repository, brings catalog search, image inspection, literature review, scientific computing, and LaTeX collaboration into one research workspace. Use an AI assistant to frame queries and draft analyses, then verify coordinates, units, filters, and citations against the returned data. Projects keep conversations, datasets, snapshots, and research outputs together.

[Quick start](#quick-start) · [Architecture](#architecture) · [Documentation](#documentation)

This documentation tracks v2.8.15. See the [release acceptance record](docs/test-records/v2.8.15/README.md) for verified tests and deployment boundaries. The institute deployment must be verified separately. Historical screenshots do not show all changes in this version.

## Screenshots

Responsive light and dark themes and interactive astronomical visuals. See the [homepage visual credits](docs/HOME_VISUAL_ASSETS.md) for source and reconstruction information.

The homepage and paper list show v2.8.0, the personal and shared library lists show v2.8.6, and the guides and public-paper detail show the v2.8.7 candidate. The workbench screenshot shows v2.8.8; the deliverable download screenshot shows the v2.8.13 candidate; the PDF reader and translation settings show the v2.8.11 candidate. All workspace screenshots use synthetic data and read-only UI display fixtures.

### Public homepage

Find an overview of the platform, research examples, and the workbench sign-in.

![Public homepage in Chinese](docs/assets/screenshots/v2.8.0/home.jpg)

### Query workbench

Start with a sample catalog, target, or literature query and organize conversations in your personal workspace or a research project. Supported models offer a per-conversation reasoning effort; new chats inherit the most recent choice.

![Query workbench with new starter prompts](docs/assets/screenshots/v2.8.8/workbench.png)

![v2.8.13 deliverable download in progress (isolated synthetic transport fixture)](docs/assets/screenshots/v2.8.13/download-busy.png)

![v2.8.13 selecting 40 models for one provider (synthetic directory)](docs/assets/screenshots/v2.8.13/model-selection-40.png)

![Bilingual guide directory](docs/test-records/v2.8.7/guides/guide-directory-dark-en.png)

### Literature and library

Organize private PDF, EPUB, DOCX, TXT, Markdown, TeX, and HTML files and read them online. Authorized submissions become shared holdings only after administrator review; signed-in members can read, download or save references.

![Literature workspace](docs/assets/screenshots/v2.8.6/literature.jpg)

![Shared library with catalog filters and administrator publishing entry](docs/assets/screenshots/v2.8.6/library.jpg)

![Public literature details with full text and the tools panel](docs/test-records/v2.8.7/library-detail/detail-emerald-1440.png)

The PDF readers in both libraries support selection, page, full-document and immersive translation, synchronized scrolling, OCR for scanned pages, and side-by-side, stacked bilingual and translation-only PDF export. Account-scoped translation preferences and personal terminology support CSV import/export, Agent management, and title/abstract translation. Full-document translation is separate from the ordinary Agent's hourly call quota, with usage accounting, concurrency protection and resumable checkpoints. Zotero sync imports all eligible PDF attachments for one reference, preserves original bytes, deduplicates files and supports independent retries.

![PDF reader with side-by-side translation (v2.8.11)](docs/assets/screenshots/v2.8.11/pdf-reader.png)

![Translation settings and personal glossary (v2.8.11)](docs/assets/screenshots/v2.8.11/translation-settings.png)

### LaTeX collaboration

Start from an Astronomy & Astrophysics (A&A) or Chinese XeLaTeX template, or import an existing project as a ZIP archive.

![LaTeX collaboration workspace with a paper list and template entry points](docs/assets/screenshots/v2.8.0/papers.jpg)

## Features

| Area | Capabilities |
| --- | --- |
| Astronomy databases | Query SIMBAD (Strasbourg, Harvard, and South Africa failover), NASA ADS, Gaia DR4, and VizieR; retain historical Gaia DR3 data. Review units, coordinate epochs, source links, and result limits. |
| Research projects | Organize conversations, datasets, and reproducible snapshots; compare or rerun tool queries; archive projects or export project materials as a ZIP file. Exports default to literature metadata only (full source files require separate confirmation), analysis tables and full simulation results are exported separately, and project ZIP files cannot directly restore a project. |
| Catalog analysis | Import FITS tables, VOTable, ECSV, CSV, and TSV; filter, transform coordinates, cross-match on the sky, fit, and plot data while retaining provenance. Initial previews are limited to 50 rows without truncating full exports or matches. |
| Shared library and reading | Private PDF, EPUB, DOCX, TXT, Markdown, TeX, and HTML files (100 MiB per PDF/EPUB/DOCX; 10 MiB per text file), subject classification, submissions with rights confirmation, administrator review, and shared holdings for authenticated users. |
| FITS image library | Search by sky region and observing conditions, inspect footprints and thumbnails, and download cutouts or original files. Projects may reference images without copying the shared original. Additional databases are placeholders, not available services. |
| Literature and project knowledge | Organize ADS records and import references by DOI or ADS bibcode. Retrieve evidence from uploaded PDF or Markdown files with lexical and vector search. |
| Scientific plotting and simulation | An explicit chat request runs supported Matplotlib charts or queues REBOUND and PeTar simulations. The plotting workspace handles custom Python and Gnuplot scripts. |
| LaTeX collaboration | Manage source files, versions, review comments, and collaborators. Build PDFs in a dedicated XeLaTeX container. |
| Attachments and tools | Analyze documents, tables, and images. Use built-in skills, optional approved MCP tools, and model-assisted memory. Manually added memories are global by default; projects can limit recall to their own memories. |
| Accounts and administration | Invitation registration and administrator review (email activation when SMTP is configured), password and session controls, cumulative usage, audit logs, and personal data export. |

## Architecture

The browser reaches FastAPI through a same-origin gateway. The model discovers the relevant tool groups and skills on demand; the backend validates permissions and executes actions through registered services. Streaming progress, checkpoints, and actual receipts connect the research workflow to isolated runtimes and data stores.

![Firmament architecture: browser, same-origin gateway, FastAPI, data and search, services, and isolated compute](docs/assets/siderfolio-architecture.en.svg)

- **Tenant isolation:** PostgreSQL separates account and service metadata from each user's research schema.
- **Execution boundaries:** Retrieved documents and tool responses are treated as untrusted reference data. Explicit requests do not trigger a second confirmation card. The server still enforces data scope, execution isolation, and exact outbound MCP authorization.
- **On-demand capability discovery:** A compact initial toolset lets the model select the relevant tools and skills rather than route by keywords. System actions reuse the authorized application services. See the [Agent capability guide](docs/AGENT_CAPABILITIES.md).
- **Shared API contract:** FastAPI OpenAPI definitions generate the frontend TypeScript types.

## Tech stack

| Layer | Technologies |
| --- | --- |
| Frontend | Vue 3, TypeScript, Vite, Pinia, Vue Router, KaTeX, markdown-it, PDF.js |
| Backend and storage | Python 3.12+, FastAPI, Uvicorn, Pydantic, psycopg, PostgreSQL (17 in CI), pgvector, pg_trgm |
| Astronomy and computing | Astropy, astroquery, NumPy, Matplotlib, Gnuplot, REBOUND, PeTar, XeLaTeX |
| Deployment and testing | Docker Compose, Caddy, GitHub Actions, GHCR, Pytest, Ruff, Vitest, Playwright |

## Repository layout

```text
src/astroagent/       FastAPI backend, research tools, and agent orchestration
frontend/             Vue application and browser tests
containers/           Application, isolated runners, and deployment configuration
scripts/              Development, API generation, and release tooling
tests/                Backend and PostgreSQL integration tests
docs/                 Architecture, testing, and operations guides
```

## Quick start

### Docker development on macOS

Open Docker Desktop and have PowerShell 7 available, then run from the repository root:

```bash
./scripts/dev-mac.sh -Action Start
```

Open [the local workbench](http://127.0.0.1:5173). The development stack uses its own PostgreSQL database and supports frontend and backend hot reload. For a fresh instance, follow the [development guide](docs/DEVELOPMENT_AND_RELEASE.md) to initialize identity and create a local account. Configure local models and compute services only if you need them.

```bash
./scripts/dev-mac.sh -Action Update
./scripts/dev-mac.sh -Action Status
./scripts/dev-mac.sh -Action Logs -Service backend
./scripts/dev-mac.sh -Action Stop
```

Windows remains an optional alternative using WSL2 Docker Desktop and `.\scripts\dev.ps1 -Action Start` in PowerShell. Each machine has its own data volumes.

### Run from source

Install Python 3.12+, Node.js 24.15+, and PostgreSQL matching the instance major version (17 in CI) with pgvector and pg_trgm. Copy the relevant settings from [the example environment file](.env.example) and initialize the database and local account before starting the backend.

```bash
python -m pip install -e ".[dev,mcp,rag]"
python -m uvicorn astroagent.main:app --host 127.0.0.1 --port 8000 --workers 1

# In another terminal
cd frontend
npm ci
npm run dev
```

Keep model keys, ADS tokens, database credentials, SMTP settings, and MCP credentials on the server. Never add secrets to frontend `VITE_*` variables or commit them. For Ubuntu and Caddy/HTTPS deployment, see the [production deployment guide](containers/gcp/README.md).

## Checks and tests

```bash
python -m ruff check src tests scripts
python -m ruff format --check src tests scripts
python -m pytest -m "not live and not postgres" -q
python scripts/generate_frontend_types.py --check

cd frontend
npm run typecheck
npm run lint
npm test
npm run build
npm run test:browser
```

## Documentation

The detailed guides are currently in Chinese.

- [Development and release](docs/DEVELOPMENT_AND_RELEASE.md)
- [Production deployment](containers/gcp/README.md)
- [UI design](docs/UI_DESIGN_SPEC.md)
- [Domain email and feedback](docs/SIDERFOLIO_MAIL_AND_FEEDBACK.md)
- [Testing](docs/TESTING.md)
- [Brand guidelines](docs/BRAND_GUIDELINES.md)
- [Visual assets and credits](docs/HOME_VISUAL_ASSETS.md)
- [Deployment task draining](docs/DEPLOYMENT_DRAIN.md)
- [Institute deployment](containers/college/README.md)
