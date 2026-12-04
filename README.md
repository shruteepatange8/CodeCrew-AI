# CodeCrew AI — Multi-Agent Software Engineering Platform

> **Current Phase: Phase 5 — Debugger / Self-Correction**

---

## 1. Project Overview

**CodeCrew AI** is a Generative AI-powered multi-agent software engineering platform. The platform enables developers and product managers to input software requirements in natural language and automatically orchestrate specialized AI agents to plan, architect, generate, test, debug, secure, and document software codebases.

---

## 2. Project Objective

The goal of CodeCrew AI is to streamline full-stack software development by acting as an autonomous AI engineering team in a box. Rather than relying on simple single-prompt chatbot generation, CodeCrew AI divides engineering responsibilities among distinct, collaborative agents (Architect, Developer, Tester, Security Analyst, and Debugger).

---

## 3. Technology Stack

### Frontend
- **Framework**: React.js 18
- **Build Tool**: Vite
- **Styling**: Tailwind CSS
- **Routing**: React Router DOM (v6)
- **HTTP Client**: Axios

### Backend
- **Language**: Python 3.10+
- **Framework**: FastAPI
- **Data Validation**: Pydantic v2 & Pydantic Settings
- **ORM Layer**: SQLAlchemy 2.0
- **Database**: PostgreSQL (with SQLite fallback for local testing)

### Infrastructure & Development
- **Database Container**: Docker Compose (PostgreSQL 15 Alpine)
- **Version Control**: Git
- **Testing**: pytest & FastAPI TestClient

---

## 4. Folder Structure

```text
codecrew-ai/
│
├── frontend/                  # React + Vite + Tailwind CSS
│   ├── src/
│   │   ├── components/        # Header, Footer, StatusBadge, ProjectCard, FileExplorer, CodeEditor, AgentActivity
│   │   ├── pages/             # LandingPage, Dashboard, CreateProjectPage, ProjectWorkspace
│   │   ├── layouts/           # MainLayout
│   │   ├── services/          # Axios instance (api.js) and projectService.js
│   │   ├── hooks/             # Custom useProjects hook
│   │   ├── context/           # ProjectContext state management
│   │   ├── utils/             # Formatters and status color configs
│   │   ├── App.jsx            # Application route definitions
│   │   └── main.jsx           # Entry point
│   ├── package.json
│   ├── vite.config.js
│   ├── tailwind.config.js
│   └── index.html
│
├── backend/                   # Python FastAPI service
│   ├── app/
│   │   ├── api/
│   │   │   └── routes/        # health.py, projects.py
│   │   ├── core/              # config.py (Pydantic Settings)
│   │   ├── database/          # base.py, session.py
│   │   ├── models/            # project.py (SQLAlchemy ORM)
│   │   ├── schemas/           # project.py (Pydantic schemas)
│   │   ├── services/          # project_service.py (CRUD business logic)
│   │   ├── agents/            # [Phase 2 Placeholder] Multi-agent orchestration
│   │   └── main.py            # FastAPI application entry point
│   ├── tests/                 # Unit & integration tests (test_health.py, test_projects.py)
│   ├── requirements.txt       # Python dependencies
│   └── .env.example           # Environment template
│
├── docs/                      # Architectural docs & roadmap
│   └── architecture.md
├── docker-compose.yml         # PostgreSQL container service configuration
├── .gitignore                 # Git ignore rules
└── README.md                  # Project documentation
```

---

## 5. Environment Variables

Create `.env` inside `backend/`:

```env
PROJECT_NAME="CodeCrew AI"
API_V1_STR="/api"
SECRET_KEY="dev_secret_key_codecrew_ai"
CORS_ORIGINS=["http://localhost:5173", "http://127.0.0.1:5173"]

# PostgreSQL Database URL
DATABASE_URL=postgresql://codecrew:codecrew_secret_password@localhost:5432/codecrew_db

# Or SQLite for frictionless zero-config local testing:
# DATABASE_URL=sqlite:///./codecrew.db

# Reserved for Future Phases
LLM_API_KEY=your_llm_api_key_here
LLM_MODEL=gpt-4o

# Debugger self-correction limit (0-8; default 3)
DEBUG_MAX_ITERATIONS=3
```

---

## Phase 5: Debugger and Self-Correction

The Debugger Agent accepts a persisted failed test run through
`POST /api/projects/{project_id}/agents/debug`. It deterministically classifies
failures, sends only the failing test, traceback, and relevant generated source
to the configured LLM provider, and validates exact source patches before
writing them. Python patches must remain syntactically valid.

Debugging is bounded by `DEBUG_MAX_ITERATIONS` (default three, maximum eight).
Absolute paths, traversal, symlink
targets, missing files, stale `original_code`, invalid syntax, test edits, and
shell execution are rejected. Each iteration is recorded in `debug_sessions`
with its root cause, affected files, patch status, and retest result.

---

## 6. How to Run the Application

### Option A: Standard Local Execution

#### 1. Backend Setup (FastAPI)

```bash
# Navigate to backend
cd backend

# Create and activate virtual environment
python -m venv venv

# On Windows:
venv\Scripts\activate
# On macOS/Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Start FastAPI dev server
python run_dev.py
```
`python run_dev.py` enables Uvicorn reload for backend source changes while excluding
`backend/generated_projects/`, generated virtual environments, caches, databases, and test reports.
Backend server will run at: `http://localhost:8001`
Swagger API Docs: `http://localhost:8001/docs`

#### 2. Frontend Setup (React + Vite)

```bash
# Open a new terminal and navigate to frontend
cd frontend

# Install node packages
npm install

# Start Vite development server
npm run dev
```
Frontend app will run at: `http://localhost:5173`

---

### Option B: Optional PostgreSQL Database (via Docker)

To run a dedicated PostgreSQL instance using Docker:

```bash
# From project root
docker-compose up -d
```

Update `backend/.env` with `DATABASE_URL=postgresql://codecrew:codecrew_secret_password@localhost:5432/codecrew_db`.

---

## 7. Current Implemented Features (Phase 1)

- [x] **FastAPI REST API**: Configured with CORS, environment settings via Pydantic, and modular routing.
- [x] **Health Check Endpoint**: `GET /api/health` returning service status.
- [x] **Database & ORM**: SQLAlchemy `Project` model with full schema validation (`id`, `name`, `description`, `requirement`, `technology_stack`, `status`, `created_at`, `updated_at`).
- [x] **Project CRUD APIs**:
  - `POST /api/projects`
  - `GET /api/projects`
  - `GET /api/projects/{id}`
  - `PUT /api/projects/{id}`
  - `DELETE /api/projects/{id}`
- [x] **React Developer Portal**:
  - **Landing Page**: Platform hero section with feature highlights.
  - **Dashboard**: Real-time project overview metrics, search, filtering, status badges, and project cards.
  - **Create Project Form**: Interactive requirement input form with example quick-fill ("Student Management System"), saving to backend via Axios.
  - **Project Workspace**: Developer tool IDE placeholder featuring expandable requirement prompt, File Explorer, tabbed Code Editor viewer, and Agent Activity crew status.
- [x] **Unit Testing**: Automated backend pytest test suite verifying API health and CRUD lifecycles.

---

## 8. Future Phases Roadmap

- **Phase 2 — Multi-Agent Crew & Workflows**: Implement Architect, Developer, Tester, Debugger, and Security agents using LangGraph.
- **Phase 3 — Code Indexing & RAG**: Implement vector storage and codebase context retrieval.
- **Phase 4 — Execution & Security Sandbox**: Automated container execution, test runner, and security vulnerability scanning.
