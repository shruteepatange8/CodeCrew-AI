import pytest

from app.services.code_validator import CodeValidator


def test_valid_python_files_pass():
    CodeValidator.validate([
        {"path": "app/schemas/task.py", "content": "class TaskStatusUpdate:\n    pass\n"},
        {"path": "app/routes/tasks.py", "content": "from app.schemas.task import TaskStatusUpdate\n"},
    ])


def test_invalid_python_syntax_is_rejected():
    with pytest.raises(ValueError, match="syntax error"):
        CodeValidator.validate([
            {"path": "main.py", "content": "def broken(\n"}
        ])


def test_missing_imported_symbol_is_rejected():
    with pytest.raises(ValueError, match="Missing generated symbol"):
        CodeValidator.validate([
            {"path": "app/schemas/task.py", "content": "class TaskCreate:\n    pass\n"},
            {"path": "app/routes/tasks.py", "content": "from app.schemas.task import TaskStatusUpdate\n"},
        ])


@pytest.mark.parametrize(
    ("files", "missing_name", "module"),
    [
        (
            [
                {"path": "backend/app/api/v1/__init__.py", "content": ""},
                {
                    "path": "backend/app/api/v1/router.py",
                    "content": "from app.api.v1 import auth\n",
                },
            ],
            "auth",
            "app.api.v1",
        ),
        (
            [
                {"path": "backend/app/core/__init__.py", "content": ""},
                {
                    "path": "backend/app/api/v1/auth.py",
                    "content": "from app.core import security\n",
                },
            ],
            "security",
            "app.core",
        ),
    ],
)
def test_missing_symbols_in_generated_packages_are_rejected(files, missing_name, module):
    with pytest.raises(ValueError, match=f"Missing generated symbol '{missing_name}'.*'{module}'"):
        CodeValidator.validate(files)


def test_missing_imported_module_is_rejected():
    with pytest.raises(ValueError, match="Missing generated module 'app.services.missing'"):
        CodeValidator.validate([
            {
                "path": "app/main.py",
                "content": "from app.services.missing import run\n",
            },
            {"path": "app/services/__init__.py", "content": ""},
        ])


def test_child_module_can_be_imported_from_namespace_package():
    CodeValidator.validate([
        {
            "path": "app/api/v1/router.py",
            "content": "from app.api.v1 import auth\n",
        },
        {"path": "app/api/v1/auth.py", "content": "def login():\n    pass\n"},
    ])


def test_package_can_import_its_child_without_creating_a_self_cycle():
    CodeValidator.validate([
        {
            "path": "app/__init__.py",
            "content": "from . import models\n",
        },
        {"path": "app/models.py", "content": "class User:\n    pass\n"},
    ])


def test_missing_name_in_package_all_is_rejected():
    with pytest.raises(ValueError, match="Missing generated package export 'public_api'"):
        CodeValidator.validate([
            {
                "path": "app/__init__.py",
                "content": "__all__ = ['public_api']\n",
            }
        ])


def test_module_level_circular_import_is_rejected():
    with pytest.raises(ValueError, match="Circular import detected"):
        CodeValidator.validate([
            {"path": "app/first.py", "content": "from app.second import Second\n"},
            {"path": "app/second.py", "content": "from app.first import First\n"},
        ])


def test_imports_inside_functions_are_checked_but_not_treated_as_cycles():
    CodeValidator.validate([
        {
            "path": "app/first.py",
            "content": "class First:\n    pass\n\ndef load_second():\n    from app.second import Second\n",
        },
        {
            "path": "app/second.py",
            "content": "class Second:\n    pass\n\ndef load_first():\n    from app.first import First\n",
        },
    ])


def test_invalid_sqlalchemy_primary_keyword_is_rejected():
    source = """
from sqlalchemy import Column, Integer

class Task:
    __tablename__ = "tasks"
    id = Column(Integer, primary_primary=True)
"""
    with pytest.raises(ValueError, match="primary_primary"):
        CodeValidator.validate([
            {"path": "app/models/task.py", "content": source}
        ])


def test_missing_javascript_import_is_rejected():
    with pytest.raises(ValueError, match="Generated asset './missing.js'.*does not exist"):
        CodeValidator.validate([
            {
                "path": "frontend/src/main.js",
                "content": "import './missing.js';\n",
            },
            {
                "path": "frontend/package.json",
                "content": '{"name":"demo"}',
            },
        ])


def test_html_module_script_and_css_assets_must_resolve():
    with pytest.raises(ValueError, match="Generated asset '/src/main.jsx'.*does not exist"):
        CodeValidator.validate([
            {
                "path": "frontend/index.html",
                "content": (
                    '<div id="root"></div>'
                    '<script type="module" src="/src/main.jsx"></script>'
                ),
            },
            {
                "path": "frontend/package.json",
                "content": '{"name":"demo"}',
            },
        ])


def test_react_vite_project_requires_complete_buildable_structure():
    files = [
        {
            "path": "frontend/package.json",
            "content": (
                '{"name":"demo","scripts":{"build":"vite build"},'
                '"dependencies":{"react":"^18.2.0","react-dom":"^18.2.0"},'
                '"devDependencies":{"vite":"^5.1.0"}}'
            ),
        },
        {
            "path": "frontend/index.html",
            "content": '<div id="root"></div><script type="module" src="/src/main.jsx"></script>',
        },
        {
            "path": "frontend/src/main.jsx",
            "content": (
                'import React from "react";\n'
                'import { createRoot } from "react-dom/client";\n'
                'import App from "./App.jsx";\n'
                'import "./styles.css";\n'
                'createRoot(document.getElementById("root")).render(<App />);\n'
            ),
        },
        {
            "path": "frontend/src/App.jsx",
            "content": 'import React from "react";\nexport default function App() { return <main>Ready</main>; }\n',
        },
        {
            "path": "frontend/src/styles.css",
            "content": "main { display: block; }\n",
        },
    ]

    CodeValidator.validate(files, technology_stack="React, Vite, FastAPI")

    files[1]["content"] = '<div id="root"></div><script type="module" src="/src/absent.jsx"></script>'
    with pytest.raises(ValueError, match="Generated asset '/src/absent.jsx'.*does not exist"):
        CodeValidator.validate(files, technology_stack="React, Vite, FastAPI")


def test_blank_generated_file_is_rejected_even_when_other_files_have_content():
    with pytest.raises(ValueError, match="content is blank"):
        CodeValidator.validate([
            {"path": "src/main.js", "content": "console.log('ready');"},
            {"path": "index.html", "content": " "},
        ])