# CodeCrew AI 🚀
### A Generative AI-Powered Multi-Agent Software Engineering Platform

CodeCrew AI is an AI-powered software engineering platform that uses specialized AI agents to automate and streamline the software development lifecycle. Users can describe their software requirements in natural language, and the platform coordinates multiple agents to plan, design, develop, test, debug, review, and document software projects.

> **Project Status:** Phase 5 — Debugger & Self-Correction

---

## 📌 Table of Contents

1. [Overview](#-overview)
2. [Project Objectives](#-project-objectives)
3. [Key Features](#-key-features)
4. [Technology Stack](#-technology-stack)
5. [Multi-Agent Architecture](#-multi-agent-architecture)
6. [Project Structure](#-project-structure)
7. [Getting Started](#-getting-started)
8. [Environment Configuration](#-environment-configuration)
9. [Running the Application](#-running-the-application)
10. [Testing](#-testing)
11. [Current Development Status](#-current-development-status)
12. [Future Enhancements](#-future-enhancements)

---

## 💡 Overview

Traditional AI coding assistants often rely on a single prompt-response workflow. CodeCrew AI takes a different approach by dividing software engineering responsibilities among specialized AI agents.

Each agent handles a specific stage of development and collaborates with other agents through a coordinated workflow powered by **LangGraph**.

The platform aims to provide an autonomous AI engineering environment capable of understanding requirements, generating code, executing tests, identifying errors, applying corrections, and producing development documentation.

## 🎯 Project Objectives

- Automate repetitive software development tasks using Generative AI.
- Convert natural-language requirements into structured development plans.
- Coordinate specialized AI agents through multi-agent workflows.
- Generate and validate code using automated testing.
- Retrieve relevant project context using Retrieval-Augmented Generation (RAG).
- Detect and correct code errors through iterative debugging.
- Improve software development productivity through an integrated AI workspace.

## ✨ Key Features

- **Multi-Agent Orchestration:** Coordinates specialized agents using LangGraph.
- **Requirement Analysis:** Converts user requirements into structured development tasks.
- **AI Code Generation:** Generates project code based on the planned architecture.
- **Retrieval-Augmented Generation:** Retrieves relevant context from indexed project information.
- **Automated Testing:** Executes generated tests and evaluates their results.
- **Self-Correction:** Uses debugging feedback to generate and validate source-code patches.
- **Code Review:** Supports review of generated code.
- **Project Workspace:** Provides a centralized environment for managing development projects.
- **Docker-Based Execution:** Supports isolated execution environments for generated code.

## 🛠 Technology Stack

### Frontend
- React.js
- JavaScript
- Vite
- Tailwind CSS
- Axios

### Backend
- Python
- FastAPI
- Pydantic
- SQLAlchemy

### AI & Agent Development
- Generative AI
- Google Gemini API
- LangGraph
- Retrieval-Augmented Generation (RAG)
- Embeddings
- Vector Search

### Database & Infrastructure
- SQLite
- Docker
- Git & GitHub

### Testing
- pytest
- FastAPI TestClient

## 🤖 Multi-Agent Architecture

CodeCrew AI follows a modular multi-agent architecture in which each agent is responsible for a specialized software engineering task.

| Agent | Responsibility |
|---|---|
| Planner Agent | Analyzes requirements and creates development tasks |
| Architect Agent | Defines system architecture and technical design |
| Developer Agent | Generates application source code |
| Testing Agent | Creates and executes tests |
| Reviewer Agent | Reviews generated code and identifies potential issues |
| Debugger Agent | Analyzes failures and applies validated code corrections |
| Documentation Agent | Generates project documentation |
| Deployment Agent | Assists with deployment-related workflows |

The agents collaborate through LangGraph-based workflows, allowing the development process to be organized into structured and coordinated steps.

## 📁 Project Structure

```text
CodeCrew-AI/
│
├── backend/
│   ├── app/
│   │   ├── agents/          # Specialized AI agents and workflows
│   │   ├── api/             # FastAPI routes and endpoints
│   │   ├── core/            # Application configuration
│   │   ├── database/        # Database connection and session
│   │   ├── models/          # SQLAlchemy models
│   │   ├── schemas/         # Pydantic schemas
│   │   ├── services/        # Business logic
│   │   └── main.py          # FastAPI application entry point
│   │
│   ├── tests/               # Backend test suite
│   ├── requirements.txt
│   └── .env.example
│
├── frontend/
│   ├── src/
│   │   ├── components/      # Reusable UI components
│   │   ├── pages/           # Application pages
│   │   ├── layouts/         # Page layouts
│   │   ├── services/        # API integration
│   │   ├── hooks/           # Custom React hooks
│   │   ├── context/         # Application state
│   │   └── utils/           # Utility functions
│   │
│   ├── package.json
│   └── vite.config.js
│
├── docs/                    # Technical documentation
├── rag_data/                # RAG-related data
├── docker-compose.yml
├── .gitignore
└── README.md
```

## 🚀 Getting Started

### Prerequisites

Make sure the following tools are installed:

- Python 3.10 or later
- Node.js and npm
- Git
- Docker (optional, depending on the execution workflow)

### 1. Clone the Repository

```bash
git clone https://github.com/prathamesh0416/CodeCrew-AI.git
cd CodeCrew-AI
```

### 2. Backend Setup

```bash
cd backend

# Create a virtual environment
python -m venv venv

# Activate on Windows
venv\Scripts\activate

# Activate on macOS/Linux
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Create a `.env` file inside the `backend/` directory using `.env.example` as a reference.

Add your required API credentials and application configuration.

### 4. Start the Backend

```bash
python run_dev.py
```

Backend API:

```text
http://127.0.0.1:8001
```

API documentation:

```text
http://127.0.0.1:8001/docs
```

### 5. Frontend Setup

Open a separate terminal:

```bash
cd frontend

# Install dependencies
npm install

# Start development server
npm run dev
```

Frontend application:

```text
http://localhost:5173
```

## ⚙️ Environment Configuration

Use `backend/.env.example` as the template for your local environment configuration.

Typical configuration variables include:

```env
PROJECT_NAME="CodeCrew AI"
API_V1_STR="/api"

# Application security
SECRET_KEY=your_secret_key

# Frontend origins
CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]

# Database
DATABASE_URL=sqlite:///./codecrew.db

# AI provider configuration
GEMINI_API_KEY=your_gemini_api_key

# Debugger configuration
DEBUG_MAX_ITERATIONS=3
```

**Important:** Use your actual environment variable names from `backend/.env.example`. Never commit real API keys, passwords, or secret credentials to GitHub.

## ▶️ Running with Docker

Docker can be used for isolated execution workflows and supporting infrastructure.

From the project root:

```bash
docker compose up -d
```

Use the Docker configuration provided in the repository for the services required by your setup.

## 🧪 Testing

CodeCrew AI includes automated backend tests using pytest and FastAPI TestClient.

Run the test suite from the backend directory:

```bash
pytest
```

To run tests with detailed output:

```bash
pytest -v
```

## 📊 Current Development Status

The project has progressed through the core multi-agent development workflow and is currently focused on **Phase 5 — Debugger and Self-Correction**.

The current debugging workflow:

1. Receives a persisted failed test run.
2. Classifies the failure and identifies relevant source files.
3. Sends the failing test, traceback, and relevant source context to the configured LLM provider.
4. Validates the proposed source-code patch.
5. Checks Python syntax before applying the patch.
6. Runs tests again to evaluate whether the correction worked.
7. Records debugging iterations and their results.

### Debugger Safety Mechanisms

The debugger implements safeguards to prevent unsafe modifications:

- Rejects absolute paths and directory traversal.
- Rejects symlink targets and missing files.
- Checks original source content to prevent stale patches.
- Validates Python syntax before applying changes.
- Prevents modifications to test files.
- Does not permit shell-command execution through the patch workflow.
- Limits correction attempts using `DEBUG_MAX_ITERATIONS` (default: 3, maximum: 8).

Each debugging iteration is recorded in the `debug_sessions` database records, including its root cause, affected files, patch status, and retest result.

## 🔮 Future Enhancements

Potential areas for further development include:

- Enhanced multi-agent collaboration and task planning.
- Improved codebase indexing and retrieval accuracy.
- More comprehensive security analysis.
- Support for additional LLM providers.
- Advanced code execution and deployment workflows.
- Improved monitoring and observability.
- More extensive integration and end-to-end testing.

---

## 👨‍💻 Author

**Shrutee Subhash Patange**

B.Tech — Computer Science and Engineering


---

*CodeCrew AI — Building software development workflows with collaborative AI agents.*
