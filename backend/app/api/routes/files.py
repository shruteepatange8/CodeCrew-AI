from typing import Dict, Iterable, List, Optional
import io
import re
import zipfile
from pathlib import PurePosixPath
from fastapi.responses import StreamingResponse

from fastapi import APIRouter, Depends, HTTPException, status
from app.dependencies.auth import get_current_user
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.developer import ProjectFileResponse, ProjectFileSummary
from app.services.project_file_service import (
    ensure_project_owner,
    get_project_file,
    list_project_files,
    persist_generated_files,
)
from app.models.agent_run import AgentRun

router = APIRouter(prefix="/projects", tags=["Project Files"], dependencies=[Depends(get_current_user)])


SENSITIVE_FILE_PATTERNS = (
    re.compile(r"(^|/)\.env(?:\.[^/]+)?$", re.I),
    re.compile(r"(^|/)(credentials?|secrets?|api[_-]?keys?|\.git)(/|$)", re.I),
    re.compile(r"\.(pem|key|p12|pfx|keystore)$", re.I),
)


def _safe_archive_path(path: str) -> str:
    if not isinstance(path, str):
        raise ValueError("Invalid archive path.")
    normalized = path.replace("\\", "/")
    candidate = PurePosixPath(normalized)
    if (
        not normalized
        or candidate.is_absolute()
        or candidate.as_posix() in {"", "."}
        or ".." in candidate.parts
        or "\x00" in normalized
        or re.match(r"^[A-Za-z]:", normalized)
    ):
        raise ValueError(f"Unsafe archive path: {path}")
    return candidate.as_posix()


def _is_sensitive(path: str) -> bool:
    normalized = _safe_archive_path(path).lower()
    return any(pattern.search(normalized) for pattern in SENSITIVE_FILE_PATTERNS)


def _zip_response(project_id: str, entries: Dict[str, str], filename: str) -> StreamingResponse:
    buffer = io.BytesIO()
    seen = set()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative_path, content in sorted(entries.items()):
            archive_path = _safe_archive_path(relative_path)
            if _is_sensitive(archive_path):
                continue
            if archive_path in seen:
                raise ValueError(f"Duplicate archive entry: {archive_path}")
            if not isinstance(content, str) or (
                not content.strip()
                and PurePosixPath(archive_path).name != "__init__.py"
            ):
                raise ValueError(f"Generated file content is blank or invalid: {archive_path}")
            seen.add(archive_path)
            archive.writestr(archive_path, content)
    buffer.seek(0)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", filename).strip("-") or "project.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def _validate_project_files(files, technology_stack: Optional[str]) -> None:
    from app.services.code_validator import CodeValidator

    CodeValidator.validate(
        [
            {
                "path": file.path,
                "language": file.language,
                "content": file.content,
            }
            for file in files
            if not _is_sensitive(file.path)
        ],
        technology_stack=technology_stack,
    )


def _integrity_error(exc: ValueError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"Generated project archive failed integrity validation: {exc}",
    )


def _documentation_entries(db: Session, project_id: str) -> Dict[str, str]:
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.project_id == project_id, AgentRun.agent_name == "phase_documentation")
        .order_by(AgentRun.started_at.desc())
        .all()
    )
    entries: Dict[str, str] = {}
    for run in runs:
        output = run.output if isinstance(run.output, dict) else {}
        for item in output.get("documentation_files") or []:
            if not isinstance(item, dict):
                continue
            path = item.get("path")
            content = item.get("content")
            if isinstance(path, str) and isinstance(content, str):
                entries[path] = content
        if entries:
            break
    if entries:
        return entries

    for file in list_project_files(db, project_id):
        path = file.path
        lower = path.lower()
        if (
            lower.endswith(".md")
            or "/docs/" in f"/{lower}/"
            or lower.startswith("docs/")
        ):
            entries[path] = file.content
    return entries


def _is_report_path(path: str) -> bool:
    lower = path.lower()
    return (
        lower.startswith("reports/")
        or "/reports/" in f"/{lower}/"
        or "test_report" in lower
        or "junit" in lower
        or "/coverage/" in f"/{lower}/"
        or lower.endswith(".coverage")
    )


@router.get("/{project_id}/download/project", summary="Download complete project ZIP")
def download_project_zip(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    try:
        project = ensure_project_owner(db, project_id, current_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    files = list_project_files(db, project_id)
    try:
        _validate_project_files(files, project.technology_stack)
        entries = {file.path: file.content for file in files if not _is_sensitive(file.path)}
    except ValueError as exc:
        raise _integrity_error(exc) from exc
    if not entries:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No safe generated project files are available.")
    try:
        return _zip_response(project_id, entries, f"{project_id}-complete-project.zip")
    except ValueError as exc:
        raise _integrity_error(exc) from exc


@router.get("/{project_id}/download/documentation", summary="Download documentation ZIP")
def download_documentation_zip(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    try:
        ensure_project_owner(db, project_id, current_user)
        entries = _documentation_entries(db, project_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if not entries:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Documentation is not yet available for this project.",
        )
    try:
        return _zip_response(
            project_id,
            {f"documentation/{path}" if not path.lower().startswith("documentation/") else path: content
             for path, content in entries.items()},
            f"{project_id}-documentation.zip",
        )
    except ValueError as exc:
        raise _integrity_error(exc) from exc


@router.get("/{project_id}/download/everything", summary="Download everything ZIP")
def download_everything_zip(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    try:
        project = ensure_project_owner(db, project_id, current_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    files = list_project_files(db, project_id)
    try:
        _validate_project_files(files, project.technology_stack)
    except ValueError as exc:
        raise _integrity_error(exc) from exc

    entries: Dict[str, str] = {}
    documentation_paths = set(_documentation_entries(db, project_id).keys())
    for file in files:
        if not isinstance(file.content, str) or _is_sensitive(file.path):
            continue
        if file.path in documentation_paths:
            entries[f"documentation/{file.path}"] = file.content
        elif _is_report_path(file.path):
            entries[f"project_reports/{file.path}"] = file.content
        else:
            entries[f"project/{file.path}"] = file.content

    if not entries:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No downloadable project deliverables are available.")
    try:
        return _zip_response(project_id, entries, f"{project_id}-everything.zip")
    except ValueError as exc:
        raise _integrity_error(exc) from exc


@router.get("/{project_id}/files", response_model=List[ProjectFileSummary], summary="List generated project files")
def list_files(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    try:
        ensure_project_owner(db, project_id, current_user)
        files = list_project_files(db, project_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [
        ProjectFileSummary(
            id=file.id,
            project_id=file.project_id,
            path=file.path,
            file_type=file.file_type,
            language=file.language,
            purpose=file.purpose,
        )
        for file in files
    ]


@router.get("/{project_id}/files/{file_id}", response_model=ProjectFileResponse, summary="Get a generated project file")
def get_file(project_id: str, file_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    try:
        ensure_project_owner(db, project_id, current_user)
        file = get_project_file(db, project_id, file_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if not file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"File '{file_id}' not found for project '{project_id}'.")

    return ProjectFileResponse(
        id=file.id,
        project_id=file.project_id,
        path=file.path,
        file_type=file.file_type,
        language=file.language,
        purpose=file.purpose,
        content=file.content,
    )


@router.post("/{project_id}/files", response_model=List[ProjectFileResponse], status_code=status.HTTP_201_CREATED, summary="Store generated project files")
def save_files(project_id: str, files: List[dict], db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    try:
        ensure_project_owner(db, project_id, current_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        saved = persist_generated_files(db, project_id, files)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    return [
        ProjectFileResponse(
            id=file.id,
            project_id=file.project_id,
            path=file.path,
            file_type=file.file_type,
            language=file.language,
            purpose=file.purpose,
            content=file.content,
        )
        for file in saved
    ]
