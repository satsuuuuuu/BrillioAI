# Brillio AI Companion

Local AI assistant and task execution workbench powered by **Ollama** and **FastAPI** with a browser workbench (rontend/) and specialized engines for research showcards, topline reconciliation, survey/data preparation, document generation, and data auditing.

## Project Structure

```text
BrillioAI/
├── app/
│   ├── main.py                     # FastAPI app entrypoint, middleware, and routes
│   ├── ai/
│   │   └── ollama_client.py          # Ollama integration and streaming/chat client
│   ├── api/
│   │   ├── files.py                  # File upload/intake endpoints
│   │   ├── knowledge.py              # Knowledge base browsing and search endpoints
│   │   ├── system.py                 # System health and status endpoints
│   │   └── tasks.py                  # Task execution and SSE streaming endpoints
│   ├── core/
│   │   ├── config.py                 # Environment and runtime configuration
│   │   └── database.py               # Database connection and session setup
│   ├── knowledge/                    # Knowledge base package helpers
│   ├── routers/                      # Additional API route modules
│   ├── services/
│   │   ├── dynamic_task_engine.py    # Dynamic task routing and execution
│   │   ├── file_reader.py            # Input parsing for DOCX, PDF, and spreadsheets
│   │   ├── showcard_schema.py        # Showcard schema definitions and validation
│   │   ├── task_executor.py          # Core task orchestration and audit logging
│   │   └── _archive/
│   │       └── topline_engine_legacy.py
│   └── skills/
│       ├── qpsmr_engine.py           # QPSMR data preparation engine (BR-DP-001)
│       ├── showcard_engine.py        # Showcard generation engine (DP-SC-001)
│       ├── topline_engine.py         # Topline reconciliation engine (BR-DP-002)
│       └── zero_skip_engine.py       # Zero-skip / audit verification engine
├── frontend/
│   ├── index.html                    # Workbench UI structure
│   ├── css/styles.css                # Workbench styling and layout
│   ├── js/app.js                     # Task triggers, streaming, file staging, and preview UI
│   └── assets/                       # Status animations and UI media
├── scripts/
│   └── _fix_db.py                    # Database maintenance helper script
├── storage/
│   ├── knowledge_base/
│   │   ├── DOC_AUDIT_MISTAKES_LESSONS.md
│   │   ├── data_processing/instructions/
│   │   │   ├── BR-DP-001_v1.2/       # 12-stage data processing SOP (00 through 11)
│   │   │   └── BR-DP-002_v1.5/       # Hedonics, Just-Right, and compare/report SOP + TRIGGER.md
│   │   ├── ext_de_wiki/pipeline_quality_notes.md
│   │   └── research_department/instructions/showcard_generation/
│   │       ├── CLASSIFICATION_RULES.md
│   │       ├── EXTRACTION_RULES.md
│   │       ├── FORMATTING_RULES.md
│   │       ├── PROCEDURE.md
│   │       ├── VALIDATION_RULES.md
│   │       ├── examples/showcards_example.json
│   │       ├── references/NERO_R4/   # Reference questionnaire.docx & showcards_positive.pdf
│   │       ├── schemas/showcard_schema.json
│   │       └── templates/showcard_template.docx
│   └── workspace/
│       └── questionnaire.docx        # Active workspace input document
├── tests/
│   └── unit/
│       └── test_topline_engine.py    # Unit tests for topline reconciliation
├── Modelfile                         # Custom Ollama model definition
├── docker-compose.yml                # Container service definition
└── requirements.txt                  # Python dependencies
```
