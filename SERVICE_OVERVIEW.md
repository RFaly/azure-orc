# AI Docsense Microservice — Overview

## 1) What this service does (high level)
This repo exposes a small **FastAPI** microservice that takes a **signed URL** to a document (typically PDF), runs **Azure Document Intelligence** (prebuilt-layout) to OCR/structure the document, then builds a large list of **extraction candidates** (key/value pairs, table cells, regex-detected lines, checkboxes, etc.). Finally it calls an **LLM (OpenAI)** to convert these candidates into clean, business-oriented **"variables métier"** (name/value/description/type + page/polygon).

**Main API endpoint**:
- `POST /api/v1/analyze` with `{ document_id, signed_url }`

## 2) End-to-end data flow
1. **API** receives `document_id` + `signed_url`.
2. `DocumentProcessor.process()` calls Azure Document Intelligence (ADI).
3. ADI returns a large JSON (`pages`, `lines`, `tables`, `keyValuePairs`, `paragraphs`, ...).
4. `CandidateBuilder` builds a unified list of candidates from multiple sources.
5. Candidates are deduped + compacted.
6. `VariableEnricherLLM` prompts the LLM (with constraints) to output **strict JSON**: `{ "variables": [...] }`.
7. Service returns variables formatted as an object keyed by variable name (with suffixes for duplicates).

## 3) Repository structure (what each file/folder is for)

### Root
- `.env`
  - Local environment variables for Azure DI, OpenAI, ports, and strictness.
  - **Security note**: this file contains secrets (API keys). It should not be committed publicly and keys should be rotated if leaked.

- `Dockerfile`
  - Builds a Python 3.11 image, installs `requirements.txt`, and starts the server using `uvicorn app.main:app` on port `8000`.

- `docker-compose.yml`
  - Defines 2 services:
    - `api`: the FastAPI container (mounts `./tmp` and `./data`).
    - `db`: a `pgvector/pgvector:pg16` Postgres instance for vector search.
  - Note: the DB is currently provisioned but the Python code does not yet store/query vectors.

- `requirements.txt`
  - Python dependencies.
  - Notably includes `llama-index` + pgvector adapter, but **the current codebase does not import/use LlamaIndex yet**.

- `Readme.md`
  - Minimal start instructions: `docker compose up --build -d`.

- `adi_ocr_note_return.json`
  - Large sample/trace JSON (likely an ADI output snapshot used for debugging or dev).

- `tmp/`
  - Runtime output folder. `DocumentProcessor` writes ADI raw results here (`adi_<document_id>_<timestamp>.json`).

- `data/`
  - Mounted into the container. Currently unused by the code shown, but can be used for local storage/indexes.

### `app/` (application code)
- `app/main.py`
  - FastAPI application factory.
  - Adds CORS middleware and includes the API router from `app/api/routes.py`.
  - Root endpoint `GET /` returns a ready message.

#### `app/api/`
- `app/api/routes.py`
  - Defines the API routes under prefix `/api/v1`.
  - `POST /api/v1/analyze`:
    - Calls `DocumentProcessor.process(document_id, signed_url)`.
    - Post-processes variables into the output schema expected by the caller (`nom`, `bbox`, `page`, `valeur`, `description`, `type_de_variable`).
    - Handles errors:
      - `ValueError` -> 400
      - `RuntimeError` -> 502
      - other -> 500

#### `app/core/`
- `app/core/config.py`
  - Loads `.env` using `python-dotenv`.
  - Central place for config constants (Azure DI endpoint/key/version, OpenAI key, DB URLs).
  - Note: Some DB connection strings are hardcoded to `localhost:5433` while docker-compose uses `db:5432` for the container.

#### `app/services/` (business logic)
- `app/services/adi_client.py`
  - Thin wrapper around `azure-ai-documentintelligence`.
  - `AzureDocumentIntelligenceService.analyze_layout(signed_url, model_id="prebuilt-layout", features=[...])`:
    - Starts ADI analysis using URL source.
    - Returns `result.as_dict()`.
    - Normalizes Azure endpoint formatting.
    - Converts Azure SDK errors into `RuntimeError`.

- `app/services/candidate_builder.py`
  - Converts the raw ADI analysis JSON into a list of **candidate extraction items**.
  - Candidate fields typically include:
    - `raw_key`, `raw_value`, `page`, `polygon`, `source`, and sometimes `context_only`, `table_index`, `row_index`, `col_index`.
  - Candidate sources:
    - `from_content_excerpt()` and `from_sections_excerpt()` produce **context-only** candidates (used to understand document context).
    - `from_key_value_pairs()` extracts ADI `keyValuePairs`.
    - `from_tables()` extracts table cells and tries to interpret header/value.
    - `from_paragraphs()` extracts inline `clé: valeur` and bracket placeholders (`[à compléter]`) while filtering noise.
    - `from_lines_regex()` extracts strong signals from lines via regex (emails, phones, SIRET, dates, amounts) and checkbox-like patterns.
    - `from_selection_marks()` converts ADI `selectionMarks` to checkbox candidates with `:selected:` / `:unselected:`.
  - Utilities:
    - placeholder detection ("à compléter", dotted lines, underscores) -> normalized to empty values.
    - `dedupe()` removes duplicates and balances across pages.
    - `compact_for_llm()` reduces candidates to the minimal fields required for LLM.

- `app/services/llm_enricher.py`
  - Calls OpenAI Chat Completions to convert candidates into structured business variables.
  - Loads a system prompt from `prompt/extraction_variables_document.txt`.
  - Key behaviors:
    - Builds `payload` with `allowed_types`, `candidates` (extraction candidates) and `context_candidates` (context-only).
    - Uses chunking (`LLM_CANDIDATES_CHUNK_SIZE`, default 120) to split large candidate sets.
    - Adds "Contexte global" as a balanced sample by page.
    - Validates output: strict JSON, required fields, description length rules, type consistency, booleans true/false.
    - If invalid, performs repair calls (and optionally a “description-only” repair pass).
    - Final dedupe by `(name, value, page)`.

- `app/services/document.py`
  - Orchestrator for the full pipeline.
  - `DocumentProcessor.process(document_id, signed_url)`:
    - Calls ADI (`AzureDocumentIntelligenceService`).
    - Writes ADI raw JSON to `tmp/` (best-effort).
    - Builds candidates using `CandidateBuilder` from multiple sources.
    - Dedupe + compact.
    - Calls LLM enrichment in a thread (`asyncio.to_thread`).
    - If LLM fails:
      - if `LLM_STRICT=1` -> raises.
      - else uses `VariableEnricherLLM.fallback_variables()` (currently returns an empty list).

### `prompt/`
- `prompt/extraction_variables_document.txt`
  - The system prompt guiding variable extraction.
  - Enforces:
    - JSON-only response
    - no hallucination / values must come from candidates
    - French snake_case variable names
    - strong business descriptions
    - checkbox rules
    - multi-section handling

## 4) Observations / current state
- **LlamaIndex is installed but not used** in Python code yet.
- `docker-compose.yml` provides `pgvector` DB; code does not currently create embeddings nor write to Postgres.
- `fallback_variables()` currently returns `[]`, meaning if the LLM fails and strict mode is off you will get no variables.

## 5) Where to extend next (typical)
- Add persistence of:
  - ADI analysis JSON and/or extracted candidates
  - extracted variables
  - embeddings for retrieval (RAG)
- Add a second endpoint for “search” or “question answering” over past documents.
