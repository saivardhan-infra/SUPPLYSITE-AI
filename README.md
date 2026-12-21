# Supplysite AI – A RAG-Grounded Multi-Agent Framework for Fair Collective Vehicle Purchasing

Suplicit AI is a research prototype for exploring collective vehicle purchasing. It combines buyer profiles, rule-based group and vehicle analysis, retrieval-grounded negotiation strategies, and fairness simulations in a FastAPI backend with a React dashboard.

The project addresses a practical information problem: individual buyers may have limited negotiating leverage and may need to compare their needs with those of other buyers. Suplicit AI provides a workflow to examine compatible groups and hypothetical allocation outcomes. It does not negotiate with dealers, make purchases, verify dealer offers, or establish that one allocation policy is universally fair.

## Table of contents

- [Key features](#key-features)
- [System architecture](#system-architecture)
- [Technology stack](#technology-stack)
- [Multi-agent workflow](#multi-agent-workflow)
- [RAG pipeline](#rag-pipeline)
- [Research and fairness evaluation](#research-and-fairness-evaluation)
- [Project structure](#project-structure)
- [Installation and setup](#installation-and-setup)
- [API documentation](#api-documentation)
- [Testing](#testing)
- [Research reports and visualizations](#research-reports-and-visualizations)
- [Limitations and future improvements](#limitations-and-future-improvements)
- [Contributing](#contributing)
- [License](#license)

## Key features

- **Buyer Profile Agent** — creates a structured buyer summary and follow-up questions from recorded profile information.
- **Buyer Grouping Agent** — forms explainable groups using known buyer budgets and preferences.
- **Vehicle Matching Agent** — checks vehicle eligibility against available group requirements.
- **Vehicle Comparison Agent** — compares eligible candidates using configured criteria.
- **RAG-Grounded Negotiation Agent** — uses retrieved brochure evidence and an LLM to draft a negotiation strategy and dealer questions.
- **Fairness Evaluation** — evaluates buyer-level outcomes under an explicitly selected allocation method.
- **Fairness Simulation** — compares individual baselines, equal allocation, and quantity-proportional allocation using decimal monetary arithmetic.
- **Experimental Evaluation** — runs reproducible synthetic and database-snapshot scenarios, including discount sensitivity.
- **Collective Purchase Workflow** — connects buyer selection, matching, explicit vehicle selection, negotiation, simulation, evaluation, and report generation in one API request.
- **React dashboard** — supports buyer and vehicle discovery, workflow assumptions, and returned negotiation, fairness, and research results.

## System architecture

```mermaid
flowchart LR
    User[Buyer or researcher] --> UI[React + Vite dashboard]
    UI --> API[FastAPI routers]

    API --> Workflow[CollectivePurchaseWorkflowService]
    API --> BuyerService[Buyer and vehicle services]
    Workflow --> BuyerService
    BuyerService --> DB[(PostgreSQL)]

    API --> Profile[BuyerProfileAgent]
    Workflow --> Grouping[Buyer grouping agent]
    Workflow --> Matching[Vehicle matching and comparison agents]
    Workflow --> Negotiation[Collective negotiation agent]
    Workflow --> Simulation[Fairness simulation agent]
    Simulation --> Evaluation[Fairness evaluation agent]
    Workflow --> Report[In-memory research report]

    Profile <--> Groq[Groq API]
    Negotiation --> Retriever[RAGRetriever]
    Retriever --> Embedder[Sentence Transformers embedder]
    Embedder --> Chroma[(ChromaDB)]
    Negotiation <--> Groq

    PDF[Creta brochure PDF] -. indexing components .-> Loader[PDF text extraction and chunking]
    Loader --> Embedder
    ExperimentScripts[Experiment scripts] --> DB
    ExperimentScripts --> Experiment[Experiment and report agents]
    Experiment --> Files[JSON reports and Matplotlib charts]
```

The workflow API reads buyer and vehicle records through backend services. Deterministic agents perform grouping, matching, comparison, and fairness calculations; Groq is used for language generation in buyer-profile and negotiation features. Experiment scripts produce report files and charts separately from the interactive workflow.

The repository includes PDF loading, chunking, embedding, and vector-store components, but does not currently provide a single API endpoint or command that orchestrates PDF ingestion end to end. ChromaDB therefore needs to contain indexed documents for retrieval to return evidence.

## Technology stack

| Area | Technologies |
|---|---|
| Backend | Python, FastAPI, Pydantic, SQLAlchemy |
| Database | PostgreSQL, Psycopg |
| Frontend | React, TypeScript, Vite, native `fetch` |
| Retrieval and document processing | ChromaDB, Sentence Transformers, PyMuPDF |
| Language generation | Groq API |
| Research charts | Matplotlib |
| Backend tests | Python `unittest` |
| Frontend tests | Vitest, Testing Library, jsdom |

## Multi-agent workflow

The end-to-end `POST /workflow/collective-purchase` request follows this sequence:

1. **Load explicit buyer IDs.** The workflow retrieves the requested records and rejects missing buyers.
2. **Validate one compatible group.** The grouping agent applies the existing group-size and compatibility rules to the complete requested set.
3. **Match and compare vehicles.** The matching agent determines eligible candidates. Pairwise comparison is available when there are at least two eligible candidates; otherwise the response reports `not_available_insufficient_candidates`.
4. **Require explicit vehicle selection.** The caller must select an eligible vehicle. The workflow does not select one automatically.
5. **Generate negotiation guidance.** The negotiation agent combines the selected group and vehicle with retrieved evidence and asks Groq to draft a strategy. Unsupported variant-level features are framed for dealer confirmation rather than asserted as inclusions.
6. **Simulate allocations.** The caller supplies quantities for every selected buyer, a discount assumption, currency, decimal precision, and an allocation method for evaluation. The discount remains hypothetical.
7. **Evaluate and report.** The selected simulation allocation is passed to the fairness evaluator. The in-memory report includes the evaluation result, method, assumptions, provenance, and limitations. Workflow results are not persisted.

The vehicle matching score is an eligibility result based on known constraints; a score of `100` is **not** an overall vehicle-quality rating.

## RAG pipeline

The RAG modules provide these stages:

1. `extract_text_from_pdf` extracts page text from PDF documents.
2. `chunk_documents` splits page text into overlapping chunks (default: 500 words with 100 words of overlap) and retains page numbers.
3. `TextEmbedder` generates embeddings with the Sentence Transformers `all-MiniLM-L6-v2` model.
4. `ChromaVectorStore` stores and searches embeddings in the local persistent vector store at `data/chroma_db/`.
5. `RAGRetriever` embeds a query and retrieves the top matching chunks.
6. The negotiation agent passes retrieved context to Groq when generating a strategy.

Retrieved brochure passages may describe the Creta model generally. Model-level evidence does not establish that a feature is included in a particular variant, such as Creta E. The response labels evidence scope and asks the dealer to confirm uncertain variant applicability. The output guard is lexical; it is not a complete semantic verifier. Empty retrieval results must not be treated as evidence.

The repository currently contains a Creta brochure at [`data/documents/creta.pdf`](data/documents/creta.pdf). PDF ingestion modules use PyMuPDF, but `pymupdf` is not currently listed in [`backend/requirements.txt`](backend/requirements.txt); see [Installation and setup](#installation-and-setup).

## Research and fairness evaluation

Fairness simulations compare the same hypothetical group benefit using three allocation approaches:

- **Individual baseline** — estimates each buyer's outcome without a group discount.
- **Equal allocation** — divides the hypothetical group benefit equally among group members.
- **Quantity-proportional allocation** — allocates benefit in proportion to each buyer's assumed purchase quantity.

The simulation uses `Decimal` monetary values and an explicit currency precision and rounding policy. The evaluator reports the selected method's buyer-level outcomes and fairness indicators; it does not determine a universally fair policy.

The repository keeps synthetic scenarios separate from live database-snapshot reports. The synthetic fixture is for exercising and comparing methodology. Live experiments use recorded buyer and vehicle inputs from a PostgreSQL snapshot and caller-supplied assumptions. The saved discount sensitivity experiment examines **0%, 2.5%, 5%, and 7.5%** as independent hypothetical scenarios. A 0% discount correctly yields no discount-derived benefit.

All reported discount savings are **hypothetical calculations**, not dealer offers, realized savings, or statistically validated market findings. Live reports retain source/provenance metadata and make assumptions and limitations explicit; they do not imply that a database snapshot verifies currency or dealer pricing.

## Project structure

This high-level tree is based on the current repository. Local environments, caches, `node_modules`, frontend build output, and generated ChromaDB runtime files are omitted.

```text
.
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   ├── api/
│   │   ├── models/
│   │   ├── optimization/
│   │   ├── rag/
│   │   │   ├── embeddings/
│   │   │   ├── generation/
│   │   │   ├── ingestion/
│   │   │   ├── llm/
│   │   │   ├── processing/
│   │   │   ├── retrieval/
│   │   │   └── vectorstore/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── simulation/
│   │   ├── database.py
│   │   └── main.py
│   └── requirements.txt
├── data/
│   └── documents/
│       └── creta.pdf
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   │   ├── client.ts
│   │   │   └── types.ts
│   │   ├── components/
│   │   │   ├── AssumptionsSection.tsx
│   │   │   ├── BuyerSection.tsx
│   │   │   ├── VehicleSection.tsx
│   │   │   └── WorkflowResults.tsx
│   │   ├── lib/
│   │   │   └── validation.ts
│   │   ├── App.tsx
│   │   └── styles.css
│   ├── .env.example
│   └── package.json
├── reports/
│   ├── fairness_experiment_v1/
│   ├── fairness_research_comparison_v1/
│   ├── live_fairness_discount_sensitivity/
│   ├── live_fairness_experiment_v1/
│   └── live_fairness_experiments/
├── scripts/
│   ├── build_fairness_research_comparative_analysis.py
│   ├── generate_fairness_experiment_report.py
│   ├── generate_live_fairness_experiment_report.py
│   ├── generate_live_fairness_discount_sensitivity.py
│   ├── live_fairness_experiment_data.py
│   ├── visualize_fairness_experiment_report.py
│   ├── visualize_live_fairness_experiment_report.py
│   └── visualize_live_fairness_discount_sensitivity.py
├── tests/
│   ├── fixtures/
│   │   └── fairness_experiment_dataset_v1.json
│   └── test_*.py
├── .env.example
├── .gitignore
├── .run_live_experiment.ps1
├── run_live_experiment.ps1
└── README.md
```

## Installation and setup

### Prerequisites

- Python 3.10 or later.
- Node.js 20.19+ or 22.12+ (required by the configured Vite version).
- PostgreSQL with the buyer table provisioned, plus buyer and vehicle records to use (or register after the schema is ready).
- A Groq API key for LLM-backed profile and negotiation features.

### Clone and configure the backend

Replace `<repository-url>` with the URL of your repository. After cloning, change to the directory created by `git clone` before running the remaining commands:

```powershell
git clone <repository-url>

py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
```

Edit the local `.env` file with these settings:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string used by SQLAlchemy. |
| `GROQ_API_KEY` | Required for LLM-backed buyer profiles and negotiation strategy generation. |
| `GROQ_MODEL` | Optional Groq model override; the application has a default. |
| `FRONTEND_ORIGIN` | Optional single allowed browser origin; defaults to `http://localhost:5173`. |

The committed example contains placeholders only; do not commit real credentials. `VITE_API_BASE_URL` belongs in `frontend/.env`, not the backend environment file.

The backend startup currently creates the `vehicles` table only. The buyer table must already be provisioned, and the repository does not include a database seed script or a migration command. A blank PostgreSQL database is therefore not sufficient to run the complete workflow.

For PDF ingestion, install PyMuPDF separately until it is included in the backend requirements:

```powershell
python -m pip install pymupdf
```

Start the backend from the `backend` directory with the virtual environment active:

```powershell
Set-Location backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API reads `FRONTEND_ORIGIN` as one explicit HTTP(S) origin. It defaults to `http://localhost:5173`; wildcard origins and URL paths are rejected. Set a different single origin in the backend process environment if needed.

### Start the frontend

In another PowerShell terminal:

```powershell
Set-Location frontend
Copy-Item .env.example .env
npm ci
npm run dev
```

The frontend defaults to `http://127.0.0.1:8000`. Set `VITE_API_BASE_URL` in `frontend/.env` to use a different backend URL. The dashboard displays API records and does not include fake demo buyers or vehicles.

## API documentation

Interactive OpenAPI documentation is available at [`http://127.0.0.1:8000/docs`](http://127.0.0.1:8000/docs) after the backend starts.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | API health check |
| `GET` | `/health/db` | Database connectivity check |
| `GET`, `POST` | `/buyers` | List and register buyers |
| `GET` | `/buyers/{buyer_id}` | Retrieve a buyer |
| `POST` | `/buyers/{buyer_id}/profile` | Generate a buyer profile summary |
| `POST` | `/buyers/group` | Group available buyers using configured size limits |
| `GET`, `POST` | `/vehicles` | List and register vehicles |
| `POST` | `/vehicles/match` | Match vehicles against selected buyers |
| `POST` | `/vehicles/compare` | Compare selected vehicles |
| `POST` | `/negotiations/strategy` | Generate a negotiation strategy |
| `POST` | `/fairness/evaluate` | Evaluate a selected allocation |
| `POST` | `/fairness/simulate` | Simulate allocation outcomes |
| `POST` | `/fairness/experiments/simulate` | Run multi-scenario fairness simulations |
| `POST` | `/workflow/collective-purchase` | Run the end-to-end collective purchase workflow |

The workflow request requires explicit buyer and comparison vehicle IDs, a selected eligible vehicle, per-buyer quantities, simulation assumptions, and a fairness evaluation method. See the generated OpenAPI schema in Swagger for the exact request and response models.

## Testing

Run backend tests from the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Run frontend tests and a production build:

```powershell
Set-Location frontend
npm test
npm run build
```

In the last recorded project validation, the backend suite passed **270 tests** and the frontend suite passed **22 tests**. Re-run the commands above to verify the current checkout.

## Research reports and visualizations

These are saved research artifacts, not live API responses:

| Artifact | Description |
|---|---|
| [Fairness research comparison](reports/fairness_research_comparison_v1/analysis.md) · [JSON](reports/fairness_research_comparison_v1/analysis.json) | Reconciles and interprets the available experiment results and limitations. |
| [Synthetic experiment fixture](tests/fixtures/fairness_experiment_dataset_v1.json) | Deterministic input data for synthetic experiment tests. |
| [Synthetic experiment charts](reports/fairness_experiment_v1/) | Total benefit, per-buyer benefit, and benefit-range visualizations for synthetic scenarios. |
| [Day 20 live experiment report](reports/live_fairness_experiments/07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c/report.json) | Database-snapshot report with explicit hypothetical assumptions and provenance. |
| [Day 21 live total-benefit chart](reports/live_fairness_experiment_v1/live-db-buyers-3-4-5-vehicle-7-q1-2-3-rate-0.05_total_benefit.png) · [per-buyer chart](reports/live_fairness_experiment_v1/live-db-buyers-3-4-5-vehicle-7-q1-2-3-rate-0.05_per_buyer_benefit.png) · [benefit-range chart](reports/live_fairness_experiment_v1/live-db-buyers-3-4-5-vehicle-7-q1-2-3-rate-0.05_benefit_range.png) | Visualizes the saved live report; each chart includes its research disclosures. |
| [Day 22 sensitivity report](reports/live_fairness_discount_sensitivity/591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e/report.json) | Independent 0%, 2.5%, 5%, and 7.5% hypothetical discount scenarios. |
| [Sensitivity total-benefit chart](reports/live_fairness_discount_sensitivity/591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e/charts/total_benefit_by_rate.png) · [per-buyer chart](reports/live_fairness_discount_sensitivity/591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e/charts/per_buyer_benefit_by_rate.png) · [spread and worst-off chart](reports/live_fairness_discount_sensitivity/591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e/charts/benefit_spread_and_worst_off_by_rate.png) | Shows total, individual, and distribution outcomes across the saved discount scenarios. |

The `generate_live_*` scripts read from PostgreSQL and write report artifacts; they are not required to use the frontend or run the unit tests. The visualizer scripts read report JSON files and do not need database access.

## Limitations and future improvements

- Negotiation strategies are generated guidance, not dealer quotations or commitments.
- Discount rates and purchase quantities are hypothetical caller assumptions. Currency is not independently verified, and vehicle prices are ex-showroom rather than on-road.
- Vehicle matching depends on recorded fields; eligibility does not establish dealer inventory, vehicle quality, or affordability after taxes and other costs.
- Grouping and allocation methods are deterministic rules for comparison, not proof of a globally optimal group or universally fair allocation.
- General model-level brochure evidence may not establish equipment on a specific variant. The output guard reduces unsupported affirmative claims but is not a semantic verification system.
- The workflow requires a provisioned buyer table; database migrations and seed tooling are not included.
- RAG ingestion is not exposed as a complete command or API workflow. The local embedding model may need to be downloaded before first use, and PyMuPDF is missing from the backend requirements file.
- Unknown or unrecorded vehicle information is a limitation, not evidence that a feature or value is absent or zero.
- Current saved live experiments are limited snapshots and hypothetical scenarios. They do not provide statistical validation, causal evidence, or predictions of real dealer behavior.
- The API does not provide authentication or authorization and should not be treated as production-ready.

Potential next steps include adding schema migrations and controlled sample-data setup, a reproducible PDF indexing command with declared dependencies, stronger variant-specific evidence sources, authenticated API access, and broader pre-specified experiments before making statistical claims.

## Contributing

Contributions should preserve the distinction between recorded facts and caller assumptions. Keep monetary calculations decimal-based, retain provenance and limitations in research artifacts, and add focused tests for behavior changes. Backend tests should use mocks for database and external-service boundaries where possible.

Do not commit `.env` files, API keys, database credentials, local vector-store contents, or generated runtime caches. Run the relevant backend or frontend checks before submitting a change, and describe any unverified behavior clearly.

## License

No license has been added to this repository. Until a license is provided, reuse and redistribution permissions are not specified.
