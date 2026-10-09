# CodeCrew AI — Architecture Overview

CodeCrew AI is a Generative AI-powered multi-agent software engineering platform. The platform is designed to take a natural language requirement and orchestrate specialized AI agents to plan, architect, generate, test, debug, secure, and document a software codebase.

---

## High-Level System Architecture

```text
               +----------------------------------+
               |     React + Vite Frontend        |
               | (Dashboard, Workspace, Form)    |
               +----------------------------------+
                                |
                                | HTTP REST API (Axios)
                                v
               +----------------------------------+
               |        FastAPI Backend           |
               | (Core, Routes, Services, ORM)    |
               +----------------------------------+
                                |
                    +-----------+-----------+
                    |                       |
                    v                       v
         +--------------------+  +--------------------+
         |   PostgreSQL /     |  | Multi-Agent Engine |
         |   SQLAlchemy ORM   |  | (Future Phases:    |
         | (Projects Metadata)|  | LangGraph, RAG)    |
         +--------------------+  +--------------------+
```

---

## Phase Status Roadmap

### Phase 1: Foundation Setup (Current)
- Clean modular repository structure.
- FastAPI backend with CORS middleware, configuration via `.env`.
- SQLAlchemy database ORM model & CRUD for `Project`.
- React + Vite + Tailwind CSS frontend with Landing, Dashboard, Create Project, and Workspace placeholder views.
- Modular `backend/app/agents/` placeholder reserved for phase 2.

### Phase 2: Agent Architecture & Orchestration (Future)
- Integration of LangGraph / LangChain agent orchestration workflows.
- Roles: Architect Agent, Developer Agent, Test Agent, Security Agent, Debugger Agent.

### Phase 3: RAG & Workspace Generation (Future)
- Code indexer & vector database for codebase context retrieval.
- Automated code generation & multi-file workspace output.

### Phase 4: Verification, Security & Debugging Loop (Future)
- Static code analysis & vulnerability scanners.
- Automated test generation & execution loop.
