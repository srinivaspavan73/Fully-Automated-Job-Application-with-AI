# Autonomous AI Career & Job Application Agent

Autonomous local-first career co-pilot that monitors 1,500+ direct company career portals, discovers job postings, evaluates candidate match fit, compiles zero-hallucination tailored resumes with claim-level provenance, navigates dynamic ATS portals, and executes job applications using a risk-based policy engine and First-Class Human-In-The-Loop (HITL) system.

---

## Phase 1 Implementation — Project Foundation & Database Core

Phase 1 provides the foundational architecture:
- **FastAPI Core**: Asynchronous API server factory with `/api/v1/health` checks.
- **SQLAlchemy 2.0 ORM**: Strict typing with SQLite database support for zero-cost local development.
- **Alembic Database Migrations**: Automated revision generation and database migrations.
- **Pydantic Settings & `.env` Security**: Strongly-typed environment configuration and secret handling.
- **Sensitive Data Redaction Logging**: Redacting filter masking passwords, API tokens, auth headers, email addresses, and phone numbers from application logs.
- **8 Core Entities**:
  - `Company`: Target company directory & domain registry.
  - `PortalCapability`: ATS classification, extraction tier, and platform health tracking.
  - `JobPosting`: Normalized job metadata and multi-signal canonical deduplication hash.
  - `CandidateProfile`: Master JSON candidate profile (Single Source of Truth).
  - `Application`: Transactional application state machine.
  - `GeneratedResume`: Tailored resume content, Typst source, PDF path, and verification status.
  - `HITLIntervention`: Human-in-the-loop escalation payload and user decision records.
  - `AuditLog`: Action logs for security and decision reconstruction.

---

## Installation & Setup Guide

### 1. Prerequisites
- Python 3.10+ (Tested on Python 3.12.4)
- Git

### 2. Environment Setup
```bash
# Navigate to project root
cd d:\Job

# Create virtual environment
python -m venv .venv

# Activate virtual environment (Windows PowerShell)
.\.venv\Scripts\Activate.ps1

# Upgrade pip & install dependencies in editable mode
python -m pip install --upgrade pip
pip install -e .
```

### 3. Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

---

## Running Database Migrations

Apply Alembic migrations to initialize the local SQLite database (`career_agent.db`):
```bash
# Run latest database migrations
alembic upgrade head

# Generate a new migration script after changing models
alembic revision --autogenerate -m "Describe migration"
```

---

## Running Unit Tests

Run the `pytest` test suite:
```bash
pytest -v
```

The test suite covers:
- Configuration loader & environment overrides (`tests/test_config.py`)
- Log sanitizer & sensitive data redaction (`tests/test_logging.py`)
- Database models CRUD, relationships, cascade deletes, and unique constraints (`tests/test_db_models.py`)
- FastAPI health check endpoint (`/api/v1/health`)

---

## Running the Application Server

Start the local development server using Uvicorn:
```bash
uvicorn career_agent.app.main:app --reload --port 8000
```

Access the interactive API documentation:
- Swagger UI: `http://localhost:8000/docs`
- Health Endpoint: `http://localhost:8000/api/v1/health`

---

## Known Phase 1 Limitations
- **Local Dev Database**: Phase 1 uses SQLite (`career_agent.db`). Postgres + `pgvector` migration support is architected for Phase 11 scaling.
- **No Active Job Scraping**: System A (Job Discovery Engine) and System B (Application Automation Engine) are scheduled for Phase 4 and Phase 7.

---

## Phase 2 Implementation — Master Candidate Profile & Provenance Engine

Phase 2 adds candidate profile management, claim provenance verification, and Typst PDF compilation:
- **Master Candidate Profile Schema (`career_agent.schemas.candidate`)**: Pydantic models for personal details, work experience, education, projects, certifications, skills matrix, and standard screening answers.
- **Profile Manager API (`/api/v1/candidate/profile`)**: CRUD endpoints for creating, activating, updating, and querying active master candidate profiles.
- **AST Claim-Level Provenance Verifier (`career_agent.services.provenance`)**: Zero-hallucination verification engine that validates source references (`source_refs`), flags unverified skills/technologies, detects fabricated metrics/percentages, and catches unverified job titles.
- **Typst ATS PDF Compiler (`career_agent.services.resume_compiler`)**: Typst template renderer and PDF compiler utilizing Python `typst` bindings for instant, pristine ATS-friendly PDF resume compilation.

## Phase 3 Implementation — Company Dataset Import & ATS Capability Registry

Phase 3 adds company batch ingestion and dynamic ATS capability classification:
- **Automatic ATS Detector (`career_agent.services.ats_detector`)**: Classifies target portals into Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Workable, or Custom HTML/JSON-LD fallbacks with extraction tier routing.
- **Company Dataset Batch Importer (`career_agent.services.company_import`)**: Processes target company CSV datasets (e.g. 1,500 company files), normalizes URLs, extracts clean domain identifiers, handles duplicates, and seeds `PortalCapability` records.
- **Company Management REST API (`/api/v1/company`)**: Endpoints for batch CSV uploads (`/import-csv`), on-demand ATS detection (`/detect-ats`), company directory filtering (`/list?ats_filter=GREENHOUSE`), and capability detail inspection.

## Phase 4 Implementation — System A: Job Discovery Engine

Phase 4 adds the multi-tier job extraction engine, deduplication pipeline, and scheduler:
- **ATS Direct REST API Adapters (`career_agent.adapters`)**: Direct JSON API integration for Greenhouse (`boards-api.greenhouse.io`), Lever (`api.lever.co`), and Ashby (`api.ashbyhq.com`).
- **Embedded Data & HTML Scrapers (`JSONLDScraper`, `HTMLScraper`)**: Tier 2 `Schema.org/JobPosting` JSON-LD microdata scraper and Tier 3 BeautifulSoup4 link parser for custom HTML career portals.
- **5-Tier Extraction Hierarchy Manager (`career_agent.services.job_discovery`)**: Coordinates job extraction, normalizes descriptions, computes multi-signal `canonical_hash` for deduplication, and updates portal health reliability metrics.
- **Async Scheduler (`career_agent.services.scheduler`)**: Background `AsyncIOScheduler` executing periodic career portal scans every 12 hours.
- **Job Discovery REST API (`/api/v1/discovery`)**: Endpoints for on-demand company scanning (`/scan-company/{company_id}`), batch scan triggering (`/scan-all`), and querying discovered jobs (`/jobs?is_remote=true`).

## Phase 5 Implementation — Hybrid Job Matching Engine

Phase 5 adds hard pre-filtering, technical skill overlap matrix evaluation, and application recommendation decisions:
- **Job Preferences & Thresholds Schema (`career_agent.schemas.preferences`)**: Models target roles, excluded roles, excluded keywords, location preferences, remote settings, minimum salary, and matching/auto-apply thresholds.
- **Hard Rule Pre-Filter Engine (`career_agent.services.matching.pre_filter`)**: Fast deterministic rule evaluator rejecting jobs matching excluded roles, excluded keywords, location exclusions, or remote requirements prior to expensive processing.
- **Hybrid Matching Engine (`career_agent.services.matching.matching_engine`)**: Calculates weighted match scores (0.0 to 1.0) based on title alignment, technical skill overlap matrix, and location compatibility. Generates detailed match rationales and recommendations (`ELIGIBLE_FOR_AUTO_APPLY`, `REQUIRES_REVIEW`, `REJECTED`).
- **Job Matching REST API (`/api/v1/matching`)**: Endpoints for updating preferences (`/preferences`), evaluating single or batch jobs (`/evaluate-job/{job_id}`, `/evaluate-all`), and listing applications (`/applications?status_filter=MATCHED`).

## Phase 6 Implementation — Truthful Resume Generation Pipeline

Phase 6 adds job-specific resume tailoring, 100% provenance verification, and PDF compilation:
- **Tailored Content Selector (`career_agent.services.resume_generator`)**: Selects top relevant work experience bullets matching target job requirements, attaches explicit `source_refs` for every claim, and reorders technical skills.
- **Zero-Hallucination Provenance Verification Gate**: Integrates `ProvenanceVerifier` to validate claim-level source references, preventing fabricated skills, unsupported metrics, or altered job titles before compiling.
- **Typst PDF Resume Compilation & Storage**: Renders ATS-formatted Typst markup, compiles PDF binary via Rust Typst engine to `./storage/resumes/app_{id}_resume.pdf`, creates database `GeneratedResume` record, and advances `Application.status` to `RESUME_GENERATED`.
- **Resume Tailoring REST API (`/api/v1/resume`)**: Endpoints for triggering resume generation (`/generate/{application_id}`), inspecting resume metadata and Typst source (`/{resume_id}`), and downloading compiled PDF binary files (`/{resume_id}/pdf`).

---

## Running Unit Tests

Run the full `pytest` test suite:
```bash
pytest -v
```

The test suite (49 tests total) covers:
- Tailored content selection, bullet relevance, source_refs mapping, and application status transitions (`tests/test_resume_generator.py`)
- Resume generation, metadata inspection, and PDF file download REST APIs (`tests/test_resume_api.py`)
- Deterministic hard pre-filter rules (`tests/test_pre_filter.py`)
- Hybrid matching engine, skill overlap matrix, and application persistence (`tests/test_matching_engine.py`, `tests/test_matching_api.py`)
- Greenhouse, Lever, Ashby, JSON-LD microdata, and HTML scrapers (`tests/test_ats_adapters.py`)
- Job discovery scanning, database persistence, and deduplication (`tests/test_job_discovery.py`, `tests/test_job_discovery_api.py`)
- ATS platform detection (`tests/test_ats_detector.py`)
- Batch CSV import & domain deduplication (`tests/test_company_import.py`, `tests/test_company_api.py`)
- Candidate profile schema validation & REST APIs (`tests/test_candidate_profile.py`)
- Zero-hallucination provenance verification & claim validation (`tests/test_provenance.py`)
- Typst markup generation & compiled PDF binary validation (`tests/test_resume_compiler.py`)
- Database models CRUD, cascade deletes, and unique constraints (`tests/test_db_models.py`)
- Configuration loader & log sensitive data redaction (`tests/test_config.py`, `tests/test_logging.py`)

---

## Next Steps (Phase 7 Preview)
**Phase 7 — System B: Application Form Understanding & Browser Agent**:
- Playwright browser automation integration.
- Accessibility Tree & DOM Form Inspector (Extracting field labels, ARIA attributes, control types, and placeholders).
- Risk-Based Automation Policy Decision Engine (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL` risk classes).
- Form field mapping with confidence scoring.
