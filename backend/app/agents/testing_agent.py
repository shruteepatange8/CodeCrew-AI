import ast
import json
import logging
import re
from pathlib import PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlsplit

from app.agents.state import AgentState
from app.schemas.agent_testing import TestingOutput, GeneratedTestFile
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService
from app.services.project_generator import ProjectGenerator
from app.services.route_materialization import (
    ROUTE_PARAMETER_PATTERN,
    materialize_route_example,
    materialize_route_template,
)

logger = logging.getLogger(__name__)


def _compact_json(data: Dict[str, Any]) -> str:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True)


def _trim_context(text: str, max_chars: int, label: str) -> str:
    if len(text) <= max_chars:
        return text
    logger.warning("Testing Agent %s context trimmed from %s to %s characters.", label, len(text), max_chars)
    return text[:max_chars]


def _format_file_manifest(files: List[Dict[str, Any]], max_chars: int = 15000) -> str:
    """Summarize generated project files for the testing prompt."""
    lines = []
    for f in files:
        path = f.get("path", "")
        purpose = f.get("purpose", "")
        # Include snippet of content for key API and route files
        content = f.get("content", "")
        is_key_file = any(k in path.lower() for k in ["main.py", "auth", "student", "attendance", "grade", "report", "api", "model", "schema"])
        if content and (is_key_file or path.endswith(".py")):
            lines.append(f"--- File: {path} ({purpose}) ---\n{content}\n")
        else:
            lines.append(f"- {path}: {purpose}")
    manifest = "\n".join(lines)
    if len(manifest) > max_chars:
        return manifest[:max_chars] + "\n...[truncated]"
    return manifest


def _project_language(generated_files: List[Dict[str, Any]]) -> str:
    paths = {str(file.get("path", "")).replace("\\", "/").lower() for file in generated_files}
    if "package.json" in paths and any(path.endswith((".js", ".cjs", ".mjs")) for path in paths):
        return "node"
    return "python"


_PYTEST_BUILTIN_FIXTURES = {
    "capfd", "capfdbinary", "caplog", "capsys", "capsysbinary", "cache",
    "doctest_namespace", "monkeypatch", "pytestconfig", "record_property",
    "record_testsuite_property", "recwarn", "tmp_path", "tmp_path_factory",
    "tmpdir", "tmpdir_factory", "request",
}


def _parse_python_files(files: Iterable[GeneratedTestFile]) -> Dict[str, ast.Module]:
    parsed: Dict[str, ast.Module] = {}
    for test_file in files:
        if test_file.language.lower() not in {"python", "py"}:
            continue
        try:
            parsed[test_file.path] = ast.parse(test_file.content, filename=test_file.path)
        except SyntaxError as exc:
            raise ValueError(f"Generated test syntax error in {test_file.path}: {exc}") from exc
    return parsed


def _validate_test_paths(files: Iterable[GeneratedTestFile], project_language: str = "python") -> None:
    allowed_suffixes = {".js", ".cjs", ".mjs"} if project_language == "node" else {".py"}
    for test_file in files:
        path = PurePosixPath(test_file.path)
        if (
            path.is_absolute()
            or ".." in path.parts
            or "\\" in test_file.path
            or path.suffix.lower() not in allowed_suffixes
            or not (test_file.path.startswith("tests/") or test_file.path.startswith("backend/tests/"))
        ):
            raise ValueError(f"Unsafe generated test path detected: {test_file.path}")


def _available_python_modules(generated_files: List[Dict[str, Any]]) -> Set[str]:
    modules: Set[str] = set()
    for file_entry in generated_files:
        path = PurePosixPath(str(file_entry.get("path", "")).replace("\\", "/"))
        if path.suffix != ".py":
            continue
        parts = list(path.with_suffix("").parts)
        if parts and parts[0] == "backend":
            parts = parts[1:]
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            modules.add(".".join(parts))

        # Generated projects may place the Python application below a
        # project-specific directory (for example, ims-backend/app). Resolve
        # imports from the application package rather than that container.
        if "app" in parts:
            app_index = parts.index("app")
            modules.add(".".join(parts[app_index:]))
    return modules


def _validate_generated_imports(parsed: Dict[str, ast.Module], generated_files: List[Dict[str, Any]]) -> None:
    available_modules = _available_python_modules(generated_files)
    module_name_pattern = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$")
    for path, tree in parsed.items():
        for node in ast.walk(tree):
            module = None
            if isinstance(node, ast.ImportFrom):
                module = node.module
            elif isinstance(node, ast.Import):
                for imported in node.names:
                    module = imported.name
                    if module.startswith("app") and not any(
                        candidate == module or candidate.startswith(f"{module}.")
                        for candidate in available_modules
                    ):
                        raise ValueError(f"Generated test imports unavailable module '{module}' in {path}")
                continue
            if (
                module
                and module.startswith("app")
                and (
                    not module_name_pattern.fullmatch(module)
                    or not any(
                        candidate == module or candidate.startswith(f"{module}.")
                        for candidate in available_modules
                    )
                )
            ):
                raise ValueError(f"Generated test imports unavailable module '{module}' in {path}")


def _source_node_routes(generated_files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Discover Express routes from app mounts and router method declarations."""
    methods = ("get", "post", "put", "patch", "delete", "options", "head")
    mounts: Dict[str, str] = {}
    declarations: Dict[str, List[Tuple[str, str]]] = {}
    direct_routes: List[Tuple[str, str]] = []
    require_pattern = re.compile(
        r"(?:const|let|var)\s+(\w+)\s*=\s*require\(['\"]([^'\"]+)['\"]\)"
    )
    mount_pattern = re.compile(
        r"\bapp\.use\(\s*['\"]([^'\"]+)['\"]\s*,\s*(\w+)\s*\)"
    )
    route_pattern = re.compile(
        r"\b(router|app)\.(get|post|put|patch|delete|options|head)\s*"
        r"\(\s*['\"]([^'\"]+)['\"]"
    )

    for file_entry in generated_files:
        path = str(file_entry.get("path", "")).replace("\\", "/")
        content = str(file_entry.get("content", ""))
        if not path.endswith((".js", ".cjs", ".mjs")):
            continue
        for variable, required_path in require_pattern.findall(content):
            if "/routes/" in required_path or required_path.endswith("Routes"):
                mounts[variable] = PurePosixPath(required_path).stem
        for owner, method, route_path in route_pattern.findall(content):
            if owner == "app":
                direct_routes.append((method.upper(), route_path))
            else:
                declarations.setdefault(PurePosixPath(path).stem, []).append((method.upper(), route_path))
        for prefix, variable in mount_pattern.findall(content):
            route_module = mounts.get(variable, variable)
            mounts[f"{route_module}:prefix"] = prefix.rstrip("/") or ""

    routes: Dict[str, Set[str]] = {}
    for method, path in direct_routes:
        routes.setdefault(path.rstrip("/") or "/", set()).add(method)
    for module, route_declarations in declarations.items():
        prefix = mounts.get(f"{module}:prefix", f"/api/{module.removesuffix('Routes').lower()}")
        for method, route_path in route_declarations:
            full_path = f"{prefix}/{route_path.lstrip('/')}".rstrip("/") or "/"
            routes.setdefault(full_path, set()).add(method)
    return [{"path": path, "methods": sorted(methods)} for path, methods in sorted(routes.items())]


def _source_routes(generated_files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Discover FastAPI routes by composing AST router and mount declarations."""
    if _project_language(generated_files) == "node":
        return _source_node_routes(generated_files)

    method_names = {"get", "post", "put", "patch", "delete", "options", "head"}
    parsed_files: Dict[str, Tuple[Dict[str, Any], ast.Module]] = {}
    string_constants: Dict[str, str] = {}

    def module_name(path: str) -> str:
        parts = list(PurePosixPath(path.replace("\\", "/")).with_suffix("").parts)
        if "app" in parts:
            parts = parts[parts.index("app"):]
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    for file_entry in generated_files:
        path = str(file_entry.get("path", ""))
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(file_entry.get("content", ""), filename=path)
        except SyntaxError:
            continue
        current_module = module_name(path)
        parsed_files[current_module] = (file_entry, tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        string_constants[target.id] = node.value.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                if isinstance(node.target, ast.Name):
                    string_constants[node.target.id] = node.value.value

    def resolve_string(node: Optional[ast.AST]) -> Optional[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return string_constants.get(node.id)
        if isinstance(node, ast.Attribute):
            return string_constants.get(node.attr)
        if isinstance(node, ast.JoinedStr):
            value = ""
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    value += part.value
                elif isinstance(part, ast.FormattedValue):
                    resolved = resolve_string(part.value)
                    if resolved is None:
                        return None
                    value += resolved
            return value
        return None

    def normalise(path: str) -> str:
        return "/" + "/".join(part for part in path.split("/") if part)

    router_prefixes: Dict[Tuple[str, str], str] = {}
    imports: Dict[str, Dict[str, str]] = {}
    symbol_aliases: Dict[str, Dict[str, str]] = {}
    routes: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    nested_mounts: List[Tuple[Tuple[str, str], Tuple[str, str], str]] = []
    app_mounts: List[Tuple[Tuple[str, str], str]] = []
    app_roots: Set[Tuple[str, str]] = set()

    def imported_module(current_module: str, node: ast.ImportFrom) -> str:
        if node.level == 0:
            return node.module or ""
        module_parts = current_module.split(".")
        package_parts = (
            module_parts
            if current_module in package_modules
            else module_parts[:-1]
        )
        if node.level > 1:
            package_parts = package_parts[:-(node.level - 1)]
        if node.module:
            package_parts.extend(node.module.split("."))
        return ".".join(package_parts)

    package_modules = {
        module for module, (file_entry, _) in parsed_files.items()
        if str(file_entry.get("path", "")).replace("\\", "/").endswith("/__init__.py")
        or str(file_entry.get("path", "")).replace("\\", "/") == "__init__.py"
    }

    def expression_name(node: ast.AST) -> Optional[str]:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            parent = expression_name(node.value)
            return f"{parent}.{node.attr}" if parent else None
        return None

    routes_result: Dict[str, Set[str]] = {}
    for current_module, (_, tree) in parsed_files.items():
        imports[current_module] = {}
        symbol_aliases[current_module] = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                source_module = imported_module(current_module, node)
                for alias in node.names:
                    imports[current_module][alias.asname or alias.name] = (
                        f"{source_module}.{alias.name}" if source_module else alias.name
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    local_name = alias.asname or alias.name.split(".")[0]
                    imports[current_module][local_name] = alias.name

            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                call_name = expression_name(node.value.func)
                if call_name and call_name.rsplit(".", 1)[-1] == "FastAPI":
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            app_roots.add((current_module, target.id))
                if call_name and call_name.rsplit(".", 1)[-1] == "APIRouter":
                    prefix = next(
                        (
                            resolve_string(keyword.value)
                            for keyword in node.value.keywords
                            if keyword.arg == "prefix"
                        ),
                        "",
                    ) or ""
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            router_prefixes[(current_module, target.id)] = (
                                normalise(prefix) if prefix else ""
                            )

    for current_module, (_, tree) in parsed_files.items():
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            value_name = expression_name(node.value)
            if not value_name:
                continue
            first, separator, remainder = value_name.partition(".")
            qualified = imports[current_module].get(first)
            if qualified:
                value_name = f"{qualified}.{remainder}" if separator else qualified
            else:
                value_name = f"{current_module}.{value_name}"
            for target in node.targets:
                if isinstance(target, ast.Name):
                    symbol_aliases[current_module][target.id] = value_name

    def resolve_router(current_module: str, expression: ast.AST) -> Optional[Tuple[str, str]]:
        name = expression_name(expression)
        if not name:
            return None
        local_imports = imports.get(current_module, {})
        first, separator, remainder = name.partition(".")
        qualified = local_imports.get(first) or symbol_aliases.get(current_module, {}).get(first)
        if qualified:
            qualified = f"{qualified}.{remainder}" if separator else qualified
        elif separator:
            qualified = f"{current_module}.{name}"
        else:
            qualified = f"{current_module}.{name}"

        seen: Set[str] = set()
        while qualified and qualified not in seen:
            seen.add(qualified)
            for router_ref in router_prefixes:
                if qualified == f"{router_ref[0]}.{router_ref[1]}":
                    return router_ref

            matching_module = next(
                (
                    module
                    for module in sorted(parsed_files, key=len, reverse=True)
                    if qualified.startswith(f"{module}.")
                ),
                None,
            )
            if matching_module is None:
                return None
            remaining = qualified[len(matching_module) + 1:]
            symbol, separator, suffix = remaining.partition(".")
            reexport = (
                imports.get(matching_module, {}).get(symbol)
                or symbol_aliases.get(matching_module, {}).get(symbol)
            )
            if reexport:
                qualified = f"{reexport}.{suffix}" if separator else reexport
                continue
            child_module = f"{matching_module}.{symbol}"
            if child_module in parsed_files:
                qualified = f"{child_module}.{suffix}" if separator else child_module
                continue
            return None
        return None

    for current_module, (_, tree) in parsed_files.items():
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for decorator in node.decorator_list:
                    if (
                        not isinstance(decorator, ast.Call)
                        or not isinstance(decorator.func, ast.Attribute)
                        or decorator.func.attr.lower() not in method_names
                        or not decorator.args
                    ):
                        continue
                    route_path = resolve_string(decorator.args[0])
                    if route_path is None:
                        continue
                    owner = decorator.func.value
                    owner_name = expression_name(owner)
                    if owner_name and "." not in owner_name:
                        if (current_module, owner_name) in app_roots:
                            routes.setdefault((current_module, owner_name), []).append(
                                (decorator.func.attr.upper(), route_path)
                            )
                            continue
                    router_ref = resolve_router(current_module, owner)
                    if router_ref:
                        routes.setdefault(router_ref, []).append(
                            (decorator.func.attr.upper(), route_path)
                        )
                    elif owner_name:
                        local_prefix = router_prefixes.get(
                            (current_module, owner_name), ""
                        )
                        full_path = normalise(f"{local_prefix}/{route_path}")
                        routes_result.setdefault(full_path, set()).add(
                            decorator.func.attr.upper()
                        )
                continue

            if (
                not isinstance(node, ast.Call)
                or not isinstance(node.func, ast.Attribute)
                or node.func.attr != "include_router"
                or not node.args
            ):
                continue
            target_ref = resolve_router(current_module, node.args[0])
            if not target_ref:
                continue
            prefix_node = next(
                (keyword.value for keyword in node.keywords if keyword.arg == "prefix"),
                None,
            )
            prefix = resolve_string(prefix_node) or ""
            prefix = normalise(prefix) if prefix else ""
            parent_name = expression_name(node.func.value)
            parent_ref = (
                (current_module, parent_name)
                if parent_name and "." not in parent_name
                else None
            )
            if parent_ref in app_roots:
                app_mounts.append((target_ref, prefix))
            else:
                parent_router = resolve_router(current_module, node.func.value)
                if parent_router:
                    nested_mounts.append((parent_router, target_ref, prefix))

    def collect_router_routes(
        router_ref: Tuple[str, str],
        outer_prefix: str,
        ancestors: Set[Tuple[str, str]],
    ) -> None:
        if router_ref in ancestors:
            return
        router_prefix = router_prefixes.get(router_ref, "")
        full_prefix = normalise(f"{outer_prefix}/{router_prefix}")
        for method, route_path in routes.get(router_ref, []):
            full_path = normalise(f"{full_prefix}/{route_path}")
            routes_result.setdefault(full_path, set()).add(method)
        next_ancestors = ancestors | {router_ref}
        for parent, child, mount_prefix in nested_mounts:
            if parent == router_ref:
                collect_router_routes(
                    child,
                    normalise(f"{full_prefix}/{mount_prefix}"),
                    next_ancestors,
                )

    for (module, app_name), declarations in routes.items():
        if (module, app_name) in app_roots:
            for method, route_path in declarations:
                full_path = normalise(route_path)
                routes_result.setdefault(full_path, set()).add(method)
    for router_ref, prefix in app_mounts:
        collect_router_routes(router_ref, prefix, set())

    return [{"path": path, "methods": sorted(methods)} for path, methods in sorted(routes_result.items())]


def _source_route_paths(generated_files: List[Dict[str, Any]]) -> Set[str]:
    """Compatibility helper returning discovered route paths."""
    return {route["path"] for route in _source_routes(generated_files)}


def _responsible_source_modules(
    generated_files: List[Dict[str, Any]],
    url: str,
) -> List[str]:
    """Return likely generated modules that declare or mount the requested route."""
    normalized = normalize_endpoint_path(url)
    leaf = normalized.rstrip("/").rsplit("/", 1)[-1] if normalized != "/" else ""
    candidates: List[str] = []
    for file_entry in generated_files:
        path = str(file_entry.get("path", "")).replace("\\", "/")
        content = str(file_entry.get("content", ""))
        if not path.endswith(".py") and not path.endswith((".js", ".cjs", ".mjs")):
            continue
        if leaf and (f"/{leaf}" in content or leaf in normalized):
            candidates.append(path)
        elif leaf == "" and (".get(\"/\")" in content or ".get('/')" in content):
            candidates.append(path)
    return candidates[:10]


_ROUTE_PARAMETER_PATTERN = ROUTE_PARAMETER_PATTERN


def _concrete_route_example(route_path: str) -> Tuple[str, Dict[str, Any]]:
    """Expand every route parameter without removing any path segment."""
    return materialize_route_example(route_path)


def normalize_endpoint_path(url: str) -> str:
    """Normalize an HTTP URL or route template to a comparison-only path."""
    if not isinstance(url, str):
        return "/"
    value = url.strip()
    if not value:
        return "/"

    if "://" in value:
        path = urlsplit(value).path
    else:
        path = value.split("?", 1)[0].split("#", 1)[0]
    if not path.startswith("/"):
        path = f"/{path}"

    path_parts = [part for part in path.split("/") if part]
    normalized = "/" + "/".join(path_parts)
    if normalized == "/":
        return "/"
    return normalized


def endpoint_paths_match(url: str, route_template: str) -> bool:
    """Match concrete/query-bearing URLs against source route templates."""
    url_path = normalize_endpoint_path(url)
    route_path = normalize_endpoint_path(route_template)
    url_parts = [part for part in url_path.split("/") if part]
    route_parts = [part for part in route_path.split("/") if part]
    if len(url_parts) != len(route_parts):
        return False
    return all(
        (route_part.startswith("{") and route_part.endswith("}"))
        or route_part == url_part
        for route_part, url_part in zip(route_parts, url_parts)
    )


def normalize_endpoint_target(target: str) -> str:
    """Normalize the path portion while preserving query text in test targets."""
    if not isinstance(target, str):
        return target
    value = target.strip()
    match = re.match(r"^(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+(\S+)$", value, re.I)
    if not match:
        return value
    method, url = match.groups()
    without_fragment = url.split("#", 1)[0]
    path, separator, query = without_fragment.partition("?")
    normalized = normalize_endpoint_path(path)
    if separator:
        normalized = f"{normalized}?{query}"
    return f"{method.upper()} {normalized}"


def _authoritative_routes_for_prompt(generated_files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Include exact templates and executable examples in the generation contract."""
    routes = []
    for route in _source_routes(generated_files):
        concrete_path, path_params = _concrete_route_example(route["path"])
        routes.append({**route, "executable_example": concrete_path, "path_params": path_params})
    return routes


def _route_generation_contract(generated_files: List[Dict[str, Any]]) -> str:
    """Render a compact route contract that is harder to misread than source context."""
    lines = ["METHOD | TARGET TEMPLATE (test_cases.target) | EXECUTABLE URL (client request)"]
    for route in _authoritative_routes_for_prompt(generated_files):
        for method in route["methods"]:
            lines.append(
                f"{method} | {route['path']} | {route['executable_example']}"
            )
    return "\n".join(lines)


def _test_url_literals(parsed: Dict[str, ast.Module]) -> Set[str]:
    urls: Set[str] = set()
    for tree in parsed.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("/api/"):
                urls.add(node.value)
    return urls


def _test_endpoint_calls(parsed: Dict[str, ast.Module]) -> List[Tuple[str, str]]:
    calls: List[Tuple[str, str]] = []
    for tree in parsed.values():
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr.lower() in {"get", "post", "put", "patch", "delete", "options", "head"}
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and node.args[0].value.startswith("/")
            ):
                calls.append((node.func.attr.upper(), node.args[0].value))
    return calls


def _validate_endpoint_targets(
    parsed: Dict[str, ast.Module],
    generated_files: List[Dict[str, Any]],
    output: Optional[TestingOutput] = None,
    validate_test_case_targets: bool = True,
    validate_executable_urls: bool = True,
) -> None:
    source_routes = _source_routes(generated_files)
    # Some unit-test/mocked projects do not include route source. In that case
    # there is no authoritative route set to compare against; real generated
    # FastAPI projects provide their route declarations and are validated.
    if not source_routes:
        return

    def find_route(url: str) -> Optional[Dict[str, Any]]:
        normalized_url = normalize_endpoint_path(url)
        return next(
            (route for route in source_routes if endpoint_paths_match(normalized_url, route["path"])),
            None,
        )

    def missing_endpoint_error(url: str, method: Optional[str] = None) -> ValueError:
        normalized = normalize_endpoint_path(url)
        method_detail = f" (HTTP {method.upper()})" if method else ""
        modules = _responsible_source_modules(generated_files, normalized)
        module_detail = (
            f" Responsible generated module(s): {', '.join(modules)}."
            if modules
            else ""
        )
        return ValueError(
            f"Generated test target endpoint not found in source: {normalized}{method_detail}.{module_detail}"
        )

    if _project_language(generated_files) == "node":
        if validate_executable_urls:
            for test_file in output.test_files if output else []:
                for method, url in re.findall(
                    r"\b(?:request|client|app)\.(get|post|put|patch|delete|options|head)"
                    r"\s*\(\s*['\"]([^'\"]+)",
                    test_file.content,
                    re.IGNORECASE,
                ):
                    route = find_route(url)
                    if not route:
                        raise missing_endpoint_error(url, method)
                    if method.upper() not in route["methods"]:
                        raise ValueError(
                            f"Generated test target method {method.upper()} not found for endpoint {url}; "
                            f"available methods: {', '.join(route['methods'])}"
                        )
        if output and validate_test_case_targets:
            target_pattern = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+(\/\S*)$", re.I)
            for suite in output.test_suites:
                for test_case in suite.test_cases:
                    match = target_pattern.match(test_case.target.strip())
                    if not match:
                        continue
                    route = find_route(match.group(2))
                    if not route:
                        raise missing_endpoint_error(match.group(2), match.group(1))
                    if match.group(1).upper() not in route["methods"]:
                        raise ValueError(
                            f"Generated test target method {match.group(1).upper()} not found for endpoint "
                            f"{match.group(2)}; available methods: {', '.join(route['methods'])}"
                        )
        return

    if validate_executable_urls:
        for url in _test_url_literals(parsed):
            if not find_route(url):
                raise missing_endpoint_error(url)

        for method, url in _test_endpoint_calls(parsed):
            route = find_route(url)
            if route and method not in route["methods"]:
                raise ValueError(
                    f"Generated test target method {method} not found for endpoint {url}; "
                    f"available methods: {', '.join(route['methods'])}"
                )

    if output and validate_test_case_targets:
        target_pattern = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+(\/\S*)$", re.I)
        for suite in output.test_suites:
            for test_case in suite.test_cases:
                match = target_pattern.match(test_case.target.strip())
                if not match:
                    continue
                url = match.group(2)
                method = match.group(1).upper()
                route = find_route(url)
                if not route:
                    raise missing_endpoint_error(url, method)
                if method not in route["methods"]:
                    raise ValueError(
                        f"Generated test target method {method} not found for endpoint {url}; "
                        f"available methods: {', '.join(route['methods'])}"
                    )


def _replace_hallucinated_root_route(
    output: TestingOutput,
    generated_files: List[Dict[str, Any]],
) -> TestingOutput:
    """Redirect a model-invented root target to a real source route.

    A root route is valid only when it is declared by the generated source.
    When the model proposes ``/`` for a project without that route, use the
    first source route for the same HTTP method when possible.
    """
    if _project_language(generated_files) == "node":
        return output

    source_routes = _source_routes(generated_files)
    if any(route["path"] == "/" for route in source_routes):
        return output
    concrete_routes = [route for route in source_routes if route["path"] != "/"]
    if not concrete_routes:
        return output

    replacements: Dict[str, str] = {}
    updated_suites = []
    for suite in output.test_suites:
        updated_cases = []
        for test_case in suite.test_cases:
            match = re.match(r"^(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+/$", test_case.target.strip(), re.I)
            if not match:
                updated_cases.append(test_case)
                continue
            method = match.group(1).upper()
            route = next(
                (candidate for candidate in concrete_routes if method in candidate["methods"]),
                concrete_routes[0],
            )
            replacement = f"{method} {route['path']}"
            updated_cases.append(test_case.model_copy(update={"target": replacement}))
            replacements[f"{method} /"] = replacement
        updated_suites.append(suite.model_copy(update={"test_cases": updated_cases}))

    updated_files = []
    for test_file in output.test_files:
        content = test_file.content
        for method_target, replacement in replacements.items():
            method, root = method_target.split(" ", 1)
            route_path = replacement.split(" ", 1)[1]
            content = re.sub(
                rf"(\b(?:client|test_client|app|http_client)\.{method.lower()}\s*\(\s*)['\"]/{1}['\"]",
                rf"\1'{route_path}'",
                content,
            )
        updated_files.append(test_file.model_copy(update={"content": content}))

    return output.model_copy(update={"test_suites": updated_suites, "test_files": updated_files})


class _MaterializeGeneratedUrls(ast.NodeTransformer):
    def __init__(self, replacements: Dict[str, str]):
        self.replacements = replacements

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, str) and node.value in self.replacements:
            return ast.copy_location(
                ast.Constant(value=self.replacements[node.value]),
                node,
            )
        return node


def _materialize_generated_test_urls(
    output: TestingOutput,
    generated_files: List[Dict[str, Any]],
) -> TestingOutput:
    """Rewrite executable URL literals from route templates, never from model guesses."""
    source_paths = _source_route_paths(generated_files)
    replacements: Dict[str, str] = {}
    updated_suites = []
    for suite in output.test_suites:
        updated_cases = []
        for test_case in suite.test_cases:
            match = re.match(
                r"^(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+(\S+)$",
                test_case.target.strip(),
                re.IGNORECASE,
            )
            if not match or match.group(2) not in source_paths or "{" not in match.group(2):
                updated_cases.append(test_case)
                continue
            template = match.group(2)
            params = dict(test_case.path_params)
            if not params:
                _, params = _concrete_route_example(template)
            concrete = materialize_route_template(template, params)
            updated_cases.append(test_case.model_copy(update={"path_params": params}))
            for placeholder in _ROUTE_PARAMETER_PATTERN.findall(template):
                invalid_prefix = template.split("{" + placeholder + "}", 1)[0].rstrip("/")
                if any(
                    "{" not in source_route
                    and source_route.rstrip("/") == invalid_prefix
                    for source_route in source_paths
                ):
                    continue
                replacements[invalid_prefix] = concrete
                replacements[f"{invalid_prefix}/"] = concrete
        updated_suites.append(suite.model_copy(update={"test_cases": updated_cases}))

    if not replacements:
        return output.model_copy(update={"test_suites": updated_suites})

    corrected_files: List[GeneratedTestFile] = []
    for test_file in output.test_files:
        if test_file.language.lower() not in {"python", "py"}:
            corrected_files.append(test_file)
            continue
        try:
            tree = ast.parse(test_file.content, filename=test_file.path)
        except SyntaxError as exc:
            raise ValueError(
                f"Generated test syntax error in {test_file.path}: {exc}"
            ) from exc
        tree = _MaterializeGeneratedUrls(replacements).visit(tree)
        ast.fix_missing_locations(tree)
        corrected_files.append(
            test_file.model_copy(update={"content": ast.unparse(tree) + "\n"})
        )
    return output.model_copy(update={"test_files": corrected_files, "test_suites": updated_suites})


def _source_list_endpoints(generated_files: List[Dict[str, Any]]) -> Set[str]:
    """Infer endpoints returning lists from router declarations and response models."""
    router_prefixes: Dict[str, str] = {}
    route_pattern = re.compile(
        r"include_router\(\s*(\w+)\.router\s*,\s*prefix\s*=\s*(?:f)?['\"][^'\"]*?(/[A-Za-z0-9_/-]+)"
    )
    route_prefixes = re.compile(
        r"@router\.(?:get|post|put|patch|delete)\(\s*['\"]([^'\"]+)"
    )
    list_response = re.compile(r"response_model\s*=\s*List\[")
    for file_entry in generated_files:
        content = file_entry.get("content", "")
        for router_name, prefix in route_pattern.findall(content):
            router_prefixes[router_name] = prefix.rstrip("/")

    list_endpoints: Set[str] = set()
    for file_entry in generated_files:
        content = file_entry.get("content", "")
        if "response_model" not in content:
            continue
        module_name = PurePosixPath(str(file_entry.get("path", "")).replace("\\", "/")).stem
        prefix = router_prefixes.get(module_name, "")
        for match in re.finditer(
            r"@router\.(?:get|post|put|patch|delete)\(\s*['\"]([^'\"]+).*?(?=@router\.|\Z)",
            content,
            re.S,
        ):
            block = match.group(0)
            if list_response.search(block):
                endpoint_prefix = prefix or f"/{module_name}"
                endpoint = f"{endpoint_prefix}/{match.group(1).lstrip('/')}".rstrip("/")
                list_endpoints.add(endpoint or "/")
    return list_endpoints


class _ListResponseAssertionFixer(ast.NodeTransformer):
    def __init__(self, list_endpoints: Set[str]):
        self.list_endpoints = list_endpoints
        self.list_response_variables: Set[str] = set()

    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        self.generic_visit(node)
        value = node.value
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr in {"get", "post", "put", "patch", "delete"}
            and value.args
            and isinstance(value.args[0], ast.Constant)
            and isinstance(value.args[0].value, str)
        ):
            url = value.args[0].value.rstrip("/")
            if any(url.endswith(endpoint.rstrip("/")) for endpoint in self.list_endpoints):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.list_response_variables.add(target.id)
        return node

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        self.generic_visit(node)
        value = node.value
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "json"
            and isinstance(value.func.value, ast.Name)
            and value.func.value.id in self.list_response_variables
        ):
            return ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[value], keywords=[])
        return node


def _fixture_names(tree: ast.Module) -> Set[str]:
    names: Set[str] = set()
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            is_fixture = (
                isinstance(decorator, ast.Name) and decorator.id == "fixture"
            ) or (
                isinstance(decorator, ast.Attribute) and decorator.attr == "fixture"
            ) or (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "fixture"
            )
            if is_fixture:
                names.add(node.name)
    return names


def _test_fixture_references(tree: ast.Module) -> Set[str]:
    references: Set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith("test_"):
            continue
        references.update(arg.arg for arg in node.args.args)
        references.update(arg.arg for arg in node.args.kwonlyargs)
    return references


def _date_model_contracts(generated_files: List[Dict[str, Any]]) -> Tuple[Set[str], Set[str]]:
    """Read model source to identify classes and fields backed by sqlalchemy Date."""
    model_classes: Set[str] = set()
    date_fields: Set[str] = set()
    for file_entry in generated_files:
        content = file_entry.get("content", "")
        if "Column" not in content or "Date" not in content:
            continue
        for class_match in re.finditer(r"class\s+(\w+)\s*\([^)]*\):(?P<body>.*?)(?=\nclass\s+|\Z)", content, re.S):
            body = class_match.group("body")
            fields = re.findall(r"^\s*(\w+)\s*=\s*Column\(\s*Date\b", body, re.M)
            if fields:
                model_classes.add(class_match.group(1))
                date_fields.update(fields)
    return model_classes, date_fields


def _iso_date_call(value: ast.AST) -> Optional[ast.Call]:
    if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
        return None
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value.value)
    if not match:
        return None
    return ast.Call(
        func=ast.Name(id="date", ctx=ast.Load()),
        args=[ast.Constant(value=int(part)) for part in match.groups()],
        keywords=[],
    )


class _GeneratedTestContractFixer(ast.NodeTransformer):
    def __init__(self, model_classes: Set[str], date_fields: Set[str]):
        self.model_classes = model_classes
        self.date_fields = date_fields
        self.changed_date_literal = False

    @staticmethod
    def _user_id_expression(value: ast.AST) -> Optional[ast.Call]:
        if not isinstance(value, ast.Attribute) or value.attr != "email":
            return None
        return ast.Call(
            func=ast.Name(id="str", ctx=ast.Load()),
            args=[ast.Attribute(value=value.value, attr="id", ctx=ast.Load())],
            keywords=[],
        )

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        function_name = node.func.id if isinstance(node.func, ast.Name) else ""
        if function_name in self.model_classes:
            for keyword in node.keywords:
                if keyword.arg in self.date_fields:
                    replacement = _iso_date_call(keyword.value)
                    if replacement:
                        keyword.value = replacement
                        self.changed_date_literal = True

        if function_name == "create_access_token":
            for keyword in node.keywords:
                if keyword.arg == "subject":
                    replacement = self._user_id_expression(keyword.value)
                    if replacement:
                        keyword.value = replacement
                elif keyword.arg == "data" and isinstance(keyword.value, ast.Dict):
                    for key, value in zip(keyword.value.keys, keyword.value.values):
                        if isinstance(key, ast.Constant) and key.value == "sub":
                            replacement = self._user_id_expression(value)
                            if replacement:
                                keyword.value.values[keyword.value.values.index(value)] = replacement
        return node


class _ConftestDatabaseFixer(ast.NodeTransformer):
    def __init__(self):
        self.added_static_pool = False
        self.sqlite_memory_names: Set[str] = set()

    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            if node.value.value.startswith("sqlite://"):
                node.value = ast.Constant(value="sqlite://")
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.sqlite_memory_names.add(target.id)
        return node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "create_engine"
            and node.args
            and (
                (
                    isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                    and node.args[0].value.startswith("sqlite://")
                )
                or (isinstance(node.args[0], ast.Name) and node.args[0].id in self.sqlite_memory_names)
            )
            and not any(keyword.arg == "poolclass" for keyword in node.keywords)
        ):
            node.keywords.append(
                ast.keyword(
                    arg="poolclass",
                    value=ast.Name(id="StaticPool", ctx=ast.Load()),
                )
            )
            self.added_static_pool = True
        return node


def _add_datetime_import(content: str) -> str:
    if re.search(r"from\s+datetime\s+import\s+date\b", content):
        return content
    return "from datetime import date\n" + content


def _normalise_generated_tests(
    output: TestingOutput,
    generated_files: List[Dict[str, Any]],
) -> TestingOutput:
    """Validate and make contract-preserving corrections before test files are written."""
    project_language = _project_language(generated_files)
    if project_language == "node":
        if not output.test_suites or not any(suite.test_cases for suite in output.test_suites):
            raise ValueError("Testing Agent generated zero executable test cases.")
        normalized_suites = []
        for suite in output.test_suites:
            normalized_cases = [
                test_case.model_copy(update={"target": normalize_endpoint_target(test_case.target)})
                for test_case in suite.test_cases
            ]
            normalized_suites.append(suite.model_copy(update={"test_cases": normalized_cases}))
        output = output.model_copy(update={"test_suites": normalized_suites})
    _validate_test_paths(output.test_files, project_language)
    if project_language == "node":
        test_files = [
            file for file in output.test_files
            if PurePosixPath(file.path).name.lower().startswith("test")
            and PurePosixPath(file.path).suffix.lower() in {".js", ".cjs", ".mjs"}
        ]
        if not test_files:
            raise ValueError("Node/Express Testing Agent must generate at least one executable test file.")
        _validate_endpoint_targets({}, generated_files, output, validate_executable_urls=True)
        return output

    output = _replace_hallucinated_root_route(output, generated_files)
    normalized_suites = []
    for suite in output.test_suites:
        normalized_cases = [
            test_case.model_copy(update={"target": normalize_endpoint_target(test_case.target)})
            for test_case in suite.test_cases
        ]
        normalized_suites.append(suite.model_copy(update={"test_cases": normalized_cases}))
    output = output.model_copy(update={"test_suites": normalized_suites})
    parsed_before_materialization = _parse_python_files(output.test_files)
    _validate_endpoint_targets(
        parsed_before_materialization,
        generated_files,
        output,
        validate_test_case_targets=True,
        validate_executable_urls=False,
    )
    output = _materialize_generated_test_urls(output, generated_files)
    parsed = _parse_python_files(output.test_files)
    _validate_generated_imports(parsed, generated_files)
    _validate_endpoint_targets(parsed, generated_files, output)
    list_endpoints = _source_list_endpoints(generated_files)
    model_classes, date_fields = _date_model_contracts(generated_files)
    corrected_files: List[GeneratedTestFile] = []
    conftest_file: Optional[GeneratedTestFile] = next(
        (test_file for test_file in output.test_files if PurePosixPath(test_file.path).name == "conftest.py"),
        None,
    )
    defined_fixtures: Set[str] = set()
    conftest_content = ""
    if conftest_file is not None:
        defined_fixtures = _fixture_names(parsed[conftest_file.path])
        conftest_content = conftest_file.content
    referenced_fixtures: Set[str] = set()
    for path, tree in parsed.items():
        if PurePosixPath(path).name != "conftest.py":
            referenced_fixtures.update(_test_fixture_references(tree))

    missing_fixtures = referenced_fixtures - defined_fixtures - _PYTEST_BUILTIN_FIXTURES
    aliases: List[Tuple[str, str]] = []
    for missing in sorted(missing_fixtures):
        candidates = []
        if missing.endswith("_headers"):
            stem = missing[:-len("_headers")]
            candidates = [f"{stem}_token_headers", f"{stem}_auth_headers"]
        candidate = next((item for item in candidates if item in defined_fixtures), "")
        if candidate:
            aliases.append((missing, candidate))
        else:
            raise ValueError(f"Generated tests reference undefined fixture: {missing}")

    if aliases and conftest_file is None:
        raise ValueError(f"Generated tests reference undefined fixture: {aliases[0][0]}")

    for alias, source in aliases:
        conftest_content += f"\n@pytest.fixture\ndef {alias}({source}):\n    return {source}\n"
    if aliases and "import pytest" not in conftest_content:
        conftest_content = "import pytest\n" + conftest_content

    if conftest_file is not None:
        conftest_tree = ast.parse(conftest_content, filename=conftest_file.path)
        database_fixer = _ConftestDatabaseFixer()
        conftest_tree = database_fixer.visit(conftest_tree)
        ast.fix_missing_locations(conftest_tree)
        conftest_content = ast.unparse(conftest_tree) + "\n"
        if database_fixer.added_static_pool and "from sqlalchemy.pool import StaticPool" not in conftest_content:
            conftest_content = "from sqlalchemy.pool import StaticPool\n" + conftest_content

    for test_file in output.test_files:
        fixer = _GeneratedTestContractFixer(model_classes, date_fields)
        tree = fixer.visit(parsed[test_file.path])
        tree = _ListResponseAssertionFixer(list_endpoints).visit(tree)
        ast.fix_missing_locations(tree)
        content = ast.unparse(tree) + "\n"
        if fixer.changed_date_literal:
            content = _add_datetime_import(content)
        if conftest_file is not None and test_file.path == conftest_file.path:
            content = conftest_content
        try:
            ast.parse(content, filename=test_file.path)
        except SyntaxError as exc:
            raise ValueError(f"Generated test syntax error in {test_file.path}: {exc}") from exc
        corrected_files.append(test_file.model_copy(update={"content": content}))

    return output.model_copy(update={"test_files": corrected_files})


def _remove_stale_generated_tests(
    project_id: str,
    test_files: List[GeneratedTestFile],
    project_language: str = "python",
) -> None:
    """Remove prior generated tests so a run executes only its validated output."""
    workspace_root = ProjectGenerator.get_workspace_root(project_id)
    expected_paths = {
        ProjectGenerator.resolve_workspace_path(project_id, file.path).resolve()
        for file in test_files
    }
    for tests_root in (workspace_root / "tests", workspace_root / "backend" / "tests"):
        if not tests_root.exists():
            continue
        suffixes = {".js", ".cjs", ".mjs"} if project_language == "node" else {".py"}
        for existing_file in tests_root.rglob("*"):
            if existing_file.is_file() and existing_file.suffix.lower() in suffixes:
                resolved = existing_file.resolve()
                if resolved not in expected_paths:
                    existing_file.unlink()


def testing_node(state: AgentState, llm_service: Optional[LLMService] = None) -> Dict[str, Any]:
    """
    Testing Agent node: Analyzes the generated project, plans test cases,
    and produces executable pytest test files inside the workspace.
    """
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    project_id = state.get("project_id", "")
    project_name = state.get("project_name", "")
    requirement = state.get("requirement", "")
    technology_stack = state.get("technology_stack", "React, FastAPI, PostgreSQL")
    planning_result = state.get("planning_result") or {}
    architecture_result = state.get("architecture_result") or {}
    generated_files = state.get("generated_files") or []
    rag_context = state.get("rag_context", "")

    if not planning_result or not architecture_result:
        logger.warning("Testing Agent skipped: missing Planner or Architect output.")
        errors = list(state.get("errors", []))
        errors.append("Testing Agent Error: Missing Planner or Architect output.")
        messages = list(state.get("agent_messages", []))
        messages.append("[Testing Agent]: Missing planner/architect context; cannot generate tests.")
        return {
            "current_agent": "testing",
            "agent_status": "failed",
            "agent_messages": messages,
            "testing_status": "failed",
            "testing_errors": errors,
            "test_plan": None,
            "test_files": [],
            "errors": errors,
        }

    planner_context = _trim_context(_compact_json(planning_result), 8000, "planner")
    architect_context = _trim_context(_compact_json(architecture_result), 8000, "architect")
    files_context = _format_file_manifest(generated_files)
    discovered_routes = _compact_json(
        {"routes": _authoritative_routes_for_prompt(generated_files)}
    )
    route_generation_contract = _route_generation_contract(generated_files)

    system_instruction = (
        "You are the senior QA & Testing Agent in CodeCrew AI. "
        "Your task is to analyze the generated software project, define a structured test plan, "
        "and generate complete, working, robust pytest test files targeting the actual generated APIs, models, and business logic. "
        "SOURCE OF TRUTH - MANDATORY:\n"
        "The supplied generated project source and the authoritative discovered route list are the only source of truth. "
        "Only use endpoints present in that route list. Never invent endpoints. Never infer routes from database models, "
        "schemas, entity names, planner text, architecture text, or conventional URL naming. Use the exact HTTP method and "
        "exact path discovered from source. Path parameters must match the actual route, including every required parameter.\n"
        "Before returning the test suite, verify every test endpoint against the supplied authoritative route list, "
        "including both each test_cases.target and every executable client request URL.\n"
        "For parameterized routes, test_cases.target MUST preserve the exact route template, including every "
        "{parameter}. Put deterministic values in path_params. Only executable client URLs may replace parameters "
        "with their values; never remove a parameter segment.\n"
        "PYTHON OUTPUT CONTRACT - MANDATORY:\n"
        "Generate complete Python files, never partial fragments. Every generated Python file must be syntactically valid "
        "standalone Python. Ensure balanced parentheses, brackets, braces, and quotes; every string literal must be closed; "
        "imports must be complete; and every pytest fixture must be syntactically valid. tests/conftest.py must be valid "
        "standalone Python before you return it.\n"
        "Return raw JSON only. Do not output Markdown fences, including ```python or ``` around file contents. "
        "Each test_files item must contain a relative path and its complete raw content.\n"
        "IMPORTANT RULES:\n"
        "1. For Python/FastAPI backends, provide tests/conftest.py with an in-memory SQLite database setup using sqlite:// and StaticPool, not a file-backed test.db; create and drop current Base.metadata without deleting application databases, dependency overrides for get_db, and FastAPI TestClient fixture.\n"
        "2. Generate conftest.py and every test module as one internally consistent package. Before returning JSON, collect every fixture argument used by test functions and define each one in conftest.py. If a test has `def test_xxx(client):`, conftest.py MUST define `client` with `@pytest.fixture`, import the actual FastAPI app from its generated module, and use TestClient for synchronous tests or a compatible AsyncClient fixture for async tests. Do not rely on later code to add or repair fixtures.\n"
        "3. Do NOT use fake mocks that circumvent real logic unless mocking external network services.\n"
        "4. Ensure test files import correctly from 'app...' (e.g. `from app.main import app`, `from app.models.user import User`, `from app.core.database import get_db`).\n"
        "5. Cover authentication (valid login, invalid login, unauthorized access), CRUD endpoints, data validation, and business workflows.\n"
        "6. Generate tests ONLY for endpoints that are verified in the supplied source-derived endpoint list.\n"
        "7. The HTTP method must match a method actually implemented by the endpoint, and the endpoint path must exactly match the verified source route.\n"
        "8. Use only verified modules, functions, classes, fixtures, imports, endpoints and methods from the supplied source.\n"
        "9. Return a structured JSON adhering to the TestingOutput schema with test_summary, test_suites (each with test_cases), and test_files (each with path, purpose, content)."
    )
    project_language = _project_language(generated_files)
    if project_language == "node":
        system_instruction = (
            "You are the senior QA & Testing Agent for a Node.js/Express application. "
            "Generate executable JavaScript tests using Node.js built-in node:test and node:assert. "
            "Use only routes discovered from the supplied source-derived route list. "
            "Do not generate Python, pytest, FastAPI, or conftest.py files. "
            "Prefer tests that use only declared dependencies and do not require network access. "
            "Return structured JSON with at least one test suite, one test case, and one tests/test_*.js file."
        )

    prompt = (
        f"Project Name: {project_name}\n"
        f"Requirement: {requirement}\n"
        f"Technology Stack: {technology_stack}\n\n"
        f"Context from Planner Agent:\n{planner_context}\n\n"
        f"Context from Architect Agent:\n{architect_context}\n\n"
        f"Retrieved requirements and existing test knowledge (use only when relevant):\n{rag_context[:24000]}\n\n"
        f"Generated Project Source Files:\n{files_context}\n\n"
        "SOURCE OF TRUTH - AUTHORITATIVE DISCOVERED ROUTES:\n"
        f"{discovered_routes}\n"
        "ROUTE GENERATION CONTRACT - COPY THESE VALUES, DO NOT DERIVE THEM:\n"
        f"{route_generation_contract}\n"
        "Do not test anything outside this list. Do not infer or invent routes from models or entity names.\n\n"
        "Design a comprehensive test suite for this application and write all required pytest test files. "
        "Ensure tests include tests/conftest.py and test modules matching the domain (e.g. tests/test_auth.py, tests/test_students.py, etc.).\n"
        "Before returning the test suite, verify every test endpoint against the supplied authoritative route list. "
        "Audit every client request URL and every test_cases.target against that list. "
        "For example, /api/v1/grades/student/ is INVALID when the verified route is "
        "/api/v1/grades/student/{student_id}; use a concrete URL such as /api/v1/grades/student/1 "
        "in executable code, and declare the test target with the exact route pattern. "
        "Never output a route with a required path parameter removed.\n"
        "For every parameterized route, copy the exact template into test_cases.target and use the supplied "
        "executable_example (or equivalent path_params substitution) in Python client calls. "
        "For example, target='GET /api/v1/attendance/student/{student_id}', "
        "path_params={'student_id': 1}, executable URL='/api/v1/attendance/student/1'.\n"
        "NEVER create a collection URL by deleting a parameter from a template. "
        "Thus /api/v1/grades/student/ is forbidden when the contract contains "
        "/api/v1/grades/student/{student_id}; use the exact template as the target and "
        "/api/v1/grades/student/1 only as the executable URL.\n"
        "Before returning JSON, perform a Python syntax audit of every file. "
        "Return complete files only; do not return fragments, explanations, or Markdown fences. "
        "In particular, compile/parse tests/conftest.py mentally and ensure it has no unmatched delimiters "
        "or unterminated strings."
    )
    if project_language == "node":
        prompt = (
            f"Project Name: {project_name}\n"
            f"Requirement: {requirement}\n"
            f"Technology Stack: {technology_stack}\n\n"
            f"Generated Project Source Files:\n{files_context}\n\n"
            "SOURCE OF TRUTH - AUTHORITATIVE DISCOVERED ROUTES:\n"
            f"{discovered_routes}\n"
            f"ROUTE GENERATION CONTRACT:\n{route_generation_contract}\n"
            "Generate executable Node.js tests using node:test and node:assert. "
            "Cover actual Express route methods, route parameters, validation behavior, and safe database logic "
            "where possible using only dependencies already declared in package.json. "
            "Do not generate Python, pytest, conftest.py, fake endpoints, or a '/' test unless '/' is in the "
            "authoritative route list. Use tests/test_*.js paths and return at least one actual test case."
        )

    try:
        output: Optional[TestingOutput] = None
        validation_feedback = ""
        for attempt in range(1, 4):
            logger.info(
                "[Phase4][Step 6] Testing Agent invoking Gemini for project_id=%s (attempt=%s)",
                project_id,
                attempt,
            )
            candidate: TestingOutput = llm_service.generate_structured(
                prompt=prompt + validation_feedback,
                response_model=TestingOutput,
                system_instruction=system_instruction,
            )
            try:
                if not candidate.test_summary.strip():
                    raise ValueError("Testing Agent returned an empty test summary.")
                output = _normalise_generated_tests(candidate, generated_files)
                break
            except ValueError as validation_error:
                if attempt == 3:
                    raise
                validation_feedback = (
                    "\n\nREGENERATION CORRECTION - THIS IS MANDATORY:\n"
                    "The previous TestingOutput was rejected and must not be repeated.\n"
                    f"Exact validation error: {validation_error}\n"
                    f"Authoritative route set (the only routes permitted): {discovered_routes}\n"
                    "Remove or correct every occurrence of the rejected endpoint in both "
                    "test_cases.target and executable client request URLs. "
                    "Use only an exact route from the authoritative set. "
                    "For a route containing {student_id}, executable tests must use a concrete "
                    "value such as /student/1, while test_cases.target must retain the exact "
                    "route pattern. Do not invent, shorten, or infer routes from entity names.\n"
                    "Return the complete corrected TestingOutput, including conftest.py.\n\n"
                )
                logger.warning(
                    "[Phase4] Generated tests failed validation on attempt %s: %s",
                    attempt,
                    validation_error,
                )

        if output is None:
            raise LLMExecutionError("Testing Agent did not produce validated test files.")
        logger.info(
            "[Phase4][Step 7] Test plan generated and validated for project_id=%s (suites=%s, files=%s)",
            project_id,
            len(output.test_suites),
            len(output.test_files),
        )

        if not output.test_files:
            raise LLMExecutionError("Testing Agent returned no test files.")

        # Persist test files into generated workspace
        logger.info("[Phase4][Step 8] Test files writing started for project_id=%s", project_id)
        persisted_test_files: List[Dict[str, Any]] = []
        workspace_root = ProjectGenerator.get_workspace_root(project_id)
        workspace_root.mkdir(parents=True, exist_ok=True)
        _remove_stale_generated_tests(project_id, output.test_files, project_language)

        for tf in output.test_files:
            original_path = PurePosixPath(tf.path)
            if original_path.is_absolute() or ".." in original_path.parts or "\\" in tf.path:
                raise ValueError(f"Unsafe generated test path detected: {tf.path}")
            rel_path = tf.path
            # Normalize path: ensure under tests/
            if not rel_path.startswith("tests/") and not rel_path.startswith("backend/tests/"):
                rel_path = f"tests/{rel_path}"

            # Test generation may only create language-appropriate files below tests/.
            # This prevents an LLM response from overwriting generated application code.
            candidate = PurePosixPath(rel_path)
            allowed_suffixes = {".js", ".cjs", ".mjs"} if project_language == "node" else {".py"}
            if (
                candidate.is_absolute()
                or ".." in candidate.parts
                or "\\" in rel_path
                or candidate.suffix.lower() not in allowed_suffixes
                or not (rel_path.startswith("tests/") or rel_path.startswith("backend/tests/"))
            ):
                raise ValueError(f"Unsafe generated test path detected: {tf.path}")

            target_path = ProjectGenerator.resolve_workspace_path(project_id, rel_path)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(tf.content, encoding="utf-8")

            persisted_test_files.append({
                "path": rel_path,
                "file_type": tf.type or "test",
                "language": tf.language or "python",
                "purpose": tf.purpose,
                "content": tf.content,
                "workspace_path": str(target_path),
            })

        messages = list(state.get("agent_messages", []))
        messages.append(
            f"[Testing Agent]: Generated {len(output.test_suites)} test suites with {sum(len(s.test_cases) for s in output.test_suites)} test cases across {len(output.test_files)} files."
        )

        return {
            "test_plan": output.model_dump(),
            "test_files": persisted_test_files,
            "testing_status": "completed",
            "testing_errors": [],
            "current_agent": "testing",
            "agent_status": "completed",
            "agent_messages": messages,
            "errors": list(state.get("errors", [])),
        }

    except (LLMConfigurationError, LLMExecutionError, ValueError) as exc:
        logger.error(f"Testing Agent failed for project {project_id}: {exc}")
        errors = list(state.get("errors", []))
        errors.append(f"Testing Agent Error: {exc}")
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Testing Agent]: Execution failed - {exc}")
        return {
            "test_plan": None,
            "test_files": [],
            "testing_status": "failed",
            "testing_errors": errors,
            "current_agent": "testing",
            "agent_status": "failed",
            "agent_messages": messages,
            "errors": errors,
        }
