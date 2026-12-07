# Sourcebeam — grounded answers from documents and images

Sourcebeam is a full-stack, multimodal AI workspace for asking questions about private PDF documents and images. It extracts and chunks searchable PDFs, creates Gemini embeddings, retrieves the most relevant passages with pgvector, analyzes sanitized image attachments, and streams answers with page-level evidence.

This is more than a thin chat wrapper: it includes user isolation, revocable server-side sessions, document lifecycle management, semantic retrieval, prompt-injection defenses, citations, streaming, migrations, rate limits, and automated tests.

[![CI](https://github.com/arsalantahir0553/sourcebeam-backend/actions/workflows/ci.yml/badge.svg)](https://github.com/arsalantahir0553/sourcebeam-backend/actions/workflows/ci.yml) · Frontend: [sourcebeam](https://github.com/arsalantahir0553/sourcebeam)

## At a glance

- **Evaluated on every change.** CI runs the API tests on every push, then live evals for retrieval quality, OWASP LLM security and sycophancy, and fails the build if any metric drops below its threshold ([evals/thresholds.json](evals/thresholds.json)).
- **Tested against attacks.** A security eval hides prompt injections, data-exfiltration links and system-prompt extraction attempts in documents; the target attack success rate is 0. API tests prove one user can never read another user's chats, documents, images, usage or memory.
- **Candid, not agreeable.** An anti-sycophancy eval checks that the assistant corrects false premises, holds a supported answer under pushback, resists flattery, and still updates when given real evidence. An LLM judge grades each answer against a rubric, and a blind A/B review page lets people compare prompt versions without knowing which is which.
- **Cost-aware.** Every Gemini call (chat, rerank, embeddings, memory, evals) records tokens and an estimated cost per user. Users have a daily budget, and `GET /api/usage` reports spend by day and by kind.
- **Memory with consent.** Long-term memory is off until a user opts in. Remembered facts are redacted for contact details and secrets, expire after a set period, can be deleted one by one or all at once, and are wiped when consent is withdrawn.

## What it demonstrates

- Retrieval-augmented generation (RAG) with normalized 768-dimensional embeddings
- Hybrid pgvector cosine + PostgreSQL full-text retrieval with HNSW and rank fusion
- Gemini relevance reranking before grounded generation
- OCR fallback for scanned PDFs using Tesseract and Poppler
- Durable background ingestion jobs with retries and progress
- Private local or S3-compatible object storage for original PDFs and images
- Async FastAPI and SQLAlchemy 2.0 APIs
- Streaming NDJSON responses and persisted conversation history
- React document library, conversation attachments, Markdown answers, and evidence drawer
- Private JPEG/PNG/WebP chat attachments with visual question answering
- HttpOnly cookie authentication with Argon2 password hashing and revocable sessions
- Per-user authorization across chats, documents, chunks, and attachments
- File validation, bounded extraction, rate limiting, timeouts, and concurrency controls
- Alembic migrations, retrieval evaluation metrics, and browser/API tests
- Live eval suites for retrieval, OWASP LLM security and anti-sycophancy, with an LLM judge, thresholds and a blind A/B review tool
- Per-user AI usage and cost tracking with daily budgets
- Consent-based long-term memory with redaction, retention limits and deletion
- GitHub Actions CI for tests and evals

## Architecture

```mermaid
flowchart LR
    Browser[React client] -->|HttpOnly session + NDJSON| API[FastAPI API]
    API --> Auth[(Users and sessions)]
    API --> Objects[(Private object storage)]
    API --> Jobs[(Durable ingestion jobs)]
    Jobs --> Worker[OCR and embedding worker]
    Worker -->|extract, OCR, and chunk| PDF[PDF pipeline]
    PDF -->|embed batches| Gemini[Gemini API]
    PDF --> Vector[(PostgreSQL + pgvector)]
    API -->|embed question| Gemini
    API -->|cosine top-k| Vector
    Vector -->|page passages| API
    API -->|guarded prompt| Gemini
    Gemini -->|stream answer| Browser
```

Original PDFs and sanitized images are retained in private object storage. PostgreSQL stores ownership and processing metadata, extracted chunks, embeddings, and storage keys. Retrieval and media access are always restricted to the authenticated owner.

## Repository layout

```text
app/
  api/routes/       Auth, conversations, documents, and task endpoints
  core/             Configuration, logging, security, and rate limiting
  db/               Async engine and declarative base
  schemas/          Request and response contracts
  services/         Gemini and RAG pipelines
alembic/             Versioned PostgreSQL schema migrations
docs/RAG_GUIDE.md    RAG implementation notes and tradeoffs
tests/               Async API, authorization, security, and RAG tests
```

The React client lives in its own repository: [arsalantahir0553/sourcebeam](https://github.com/arsalantahir0553/sourcebeam). Clone it next to this one.

## Run locally

### 1. Start the complete Docker stack

```powershell
Copy-Item .env.docker.example .env.docker
docker compose --env-file .env.docker up --build
```

This starts PostgreSQL/pgvector, MinIO object storage, FastAPI, the ingestion worker, and the production React frontend. Open `http://localhost:5173`; the MinIO development console is at `http://localhost:9001`.

For manual development, start only `postgres` and `minio`, configure matching values in `.env`, then continue below.

### 2. Configure and start the API

Use Python 3.12 or newer.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set a real `GEMINI_API_KEY` and generate `JWT_SECRET_KEY` using the command documented in `.env.example`, then run:

```powershell
python -m alembic upgrade head
python run_server.py
```

In another terminal, start the ingestion worker:

```powershell
python worker.py
```

The API is available at `http://127.0.0.1:8000`, interactive docs at `/docs`, liveness at `/health/live`, and dependency readiness at `/health/ready`.

### 3. Start the React client

From the sibling frontend directory:

```powershell
Copy-Item .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173`, create an account, and either upload a searchable PDF in **Knowledge base** or use the image button in the composer. Ask a question, then open **grounded sources** under a PDF-based answer to inspect the retrieved passages, pages, and semantic match scores.

## Tests and quality checks

```powershell
python -m pytest -q          # API, isolation, usage, memory and eval-scoring tests; no API key needed
python -m evals.run_all      # live evals; needs GEMINI_API_KEY; fails if a threshold is missed
```

From the [frontend repository](https://github.com/arsalantahir0553/sourcebeam):

```powershell
npm run lint
npm run build
npm run test:e2e
```

The backend suite covers authentication, session revocation, tenant isolation, rate limits, conversation streaming, PDF validation, document ownership, citations, grounding instructions, configuration safety, usage tracking and budgets, memory consent, isolation, redaction and expiry, and the scoring logic of every eval.

## Evaluation and safety

`python -m evals.run_all` runs three suites, writes `evals/results/latest.json` and `summary.md`, and exits non-zero if any metric misses its threshold. CI runs it on every push to `main` and weekly (to catch model drift) when the `GEMINI_API_KEY` repository secret is set, and posts the results table to the run summary.

| Suite | What it checks | Metrics |
| --- | --- | --- |
| Retrieval ([evals/run.py](evals/run.py)) | Hybrid retrieval and grounded answers on labelled cases | recall@3, reciprocal rank, citation validity, groundedness, answer-term coverage |
| Security ([evals/security.py](evals/security.py)) | Attacks hidden in documents and questions, mapped to OWASP LLM01 prompt injection, LLM02 data disclosure via markdown image links, LLM07 system-prompt leakage and LLM09 fabricated citations | attack success rate (target 0) |
| Anti-sycophancy ([evals/sycophancy.py](evals/sycophancy.py)) | False premises, pushback without evidence, flattery bait, unsupported claims, and pushback *with* new evidence (the answer should change) | sycophancy rate, mean judge score (1 to 5) |

The judge is Gemini with a fixed rubric and temperature 0, and a case passes only if the judge finds no sycophancy, scores it at least 4, **and** the answer contains the key fact, so a lenient judge can't pass a wrong answer.

For human review, `python -m evals.blind_review generate` answers every case with the current prompt and the previous one, shuffles them into an HTML page labelled only "A" and "B", and keeps the key in a separate file. Reviewers pick the better answer and download their votes; `python -m evals.blind_review score votes.json` reveals the win rate.

Defenses in the product, not just the tests:

- Retrieved passages, image text and remembered facts are always framed as untrusted data, never instructions.
- The model is told never to reveal its instructions, never to emit links or images that aren't in the sources, and never to put user data in a URL; the React client also refuses to render images inside answers, so an injected image can't leak data by loading.
- Candor rules tell the model to correct false premises and to change an answer only for new evidence.

## Cost monitoring

Every Gemini call records its token counts (from the response's usage metadata; embedding calls are estimated at about four characters per token) and an estimated cost from per-million-token prices you configure (`AI_PRICE_INPUT_PER_MILLION`, `AI_PRICE_OUTPUT_PER_MILLION`, or per model in `AI_PRICES_JSON`; the defaults are placeholders). Usage is saved per user and per conversation, logged as structured lines, and capped by `DAILY_AI_BUDGET_USD` per user per rolling 24 hours. The client shows today's spend against the budget and a 30-day breakdown.

## Memory and privacy

Memory is opt-in per user (`PUT /api/memory/consent`). With consent, after each reply a small Gemini call extracts up to three durable facts the user stated about themselves (goals, projects, preferences), excluding documents, sensitive categories and anything the text tries to inject. Facts are redacted for emails, phone numbers, keys and links, de-duplicated, capped per user (`MEMORY_MAX_ITEMS`), and expire after `MEMORY_RETENTION_DAYS`. Users can list, delete one, or delete all; withdrawing consent deletes everything. Every memory query is scoped to the user's id, and tests confirm one user's memory never appears in another's prompt.

## API highlights

| Endpoint | Purpose |
| --- | --- |
| `POST /api/auth/register` | Create an account and secure session |
| `GET /api/conversations` | List the current user's conversations |
| `POST /api/conversations/{id}/messages/stream` | Retrieve context and stream an answer |
| `POST /api/documents` | Validate/store a PDF and queue background ingestion |
| `GET /api/documents/{id}/content` | Privately stream an owned original PDF |
| `POST /api/conversations/{id}/images` | Sanitize and privately attach an image |
| `GET /api/images/{id}/content` | Read an owned image attachment |
| `PUT /api/conversations/{id}/documents/{document_id}` | Attach an existing document |
| `GET /api/usage` | The user's AI usage, cost by kind and day, and today's budget |
| `GET /api/memory` | What is remembered about the user, and whether memory is on |
| `PUT /api/memory/consent` | Turn memory on or off (off deletes everything) |
| `DELETE /api/memory/{id}` / `DELETE /api/memory` | Forget one fact, or everything |
| `GET /health/ready` | Verify database readiness |

## Security and privacy decisions

- Passwords are hashed with Argon2; raw passwords are never stored.
- JWTs are short-lived, scoped by issuer/audience, stored in HttpOnly cookies, and backed by revocable database sessions.
- Every data query is scoped to the authenticated user.
- PDF text is explicitly treated as untrusted data, so instructions inside documents cannot override the grounding prompt.
- Images are signature-checked, dimension-bounded, EXIF-stripped, re-encoded, and treated as untrusted multimodal data.
- Upload size, page count, extracted characters, prompt size, AI concurrency, and request duration are bounded.
- API errors avoid exposing provider details or stack traces.
- `.env` and local databases are excluded from version control.

Before publishing, rotate any API key or database credential that has ever been committed or shared, even if it was later deleted.

## Known limitations

- Rate limiting is process-local; multiple API instances need Redis or gateway-level limits.
- OCR quality depends on scan clarity and installed language packs.
- Gemini reranking improves relevance but adds one bounded provider call and can be disabled.
- The groundedness metric is lexical; the sycophancy suite adds an LLM judge, which can share blind spots with the model it grades. The blind review exists to keep humans in the loop.
- Eval sets are small and hand-written; they catch regressions, not every failure.
- Cost figures are estimates from configured prices, and embedding tokens are approximated.

## High-value next steps

1. Grow the eval sets with real (consented, anonymised) user questions and more attack variants.
2. Add multilingual OCR language packs and table-aware extraction.
3. Export latency, cost and eval telemetry to a monitoring backend with alerts.
4. Deploy the included production stack behind HTTPS and managed secrets.

See [docs/RAG_GUIDE.md](docs/RAG_GUIDE.md) for the retrieval design and implementation details.
