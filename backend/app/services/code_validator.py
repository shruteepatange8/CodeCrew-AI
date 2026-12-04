import ast
import json
import posixpath
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import unquote, urlsplit


@dataclass(frozen=True)
class ValidationIssue:
    message: str
    path: Optional[str] = None
    module: Optional[str] = None
    related_paths: Tuple[str, ...] = ()


class CodeValidationError(ValueError):
    """Validation failure with file metadata for targeted generated-code repair."""

    def __init__(self, issues: Iterable[ValidationIssue]):
        self.issues = tuple(issues)
        super().__init__("\n".join(issue.message for issue in self.issues))

    @property
    def affected_paths(self) -> Set[str]:
        paths = set()
        for issue in self.issues:
            if issue.path:
                paths.add(issue.path)
            paths.update(issue.related_paths)
        return paths


class _HTMLAssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.references: List[str] = []
        self.module_scripts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attributes = {name.lower(): value or "" for name, value in attrs}
        source = attributes.get("src")
        if source and tag in {"script", "img", "source", "audio", "video", "iframe", "embed"}:
            self.references.append(source)
            if tag == "script" and attributes.get("type", "").lower() == "module":
                self.module_scripts.append(source)

        if tag == "video" and attributes.get("poster"):
            self.references.append(attributes["poster"])

        if tag == "link":
            rel = set(attributes.get("rel", "").lower().split())
            href = attributes.get("href")
            if href and rel.intersection({"stylesheet", "icon", "preload", "modulepreload"}):
                self.references.append(href)

        for item in attributes.get("srcset", "").split(","):
            candidate = item.strip().split()
            if candidate:
                self.references.append(candidate[0])


class CodeValidator:
    """Static validation of generated source syntax and cross-file references."""

    _JS_IMPORT_PATTERNS = (
        re.compile(
            r"""\b(?:import|export)\s+(?:[\w\s{},*$]+\s+from\s*)?['"]([^'"]+)['"]""",
            re.MULTILINE,
        ),
        re.compile(r"""\bimport\s*\(\s*['"]([^'"]+)['"]\s*\)"""),
        re.compile(r"""\brequire\s*\(\s*['"]([^'"]+)['"]\s*\)"""),
    )
    _CSS_IMPORT_PATTERN = re.compile(r"""@import\s+(?:url\()?['"]?([^'")\s;]+)""", re.IGNORECASE)
    _CSS_URL_PATTERN = re.compile(r"""url\(\s*['"]?([^'")]+)['"]?\s*\)""", re.IGNORECASE)
    _HTML_SOURCE_EXTENSIONS = (
        ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".css",
        ".html", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff",
        ".woff2", ".ttf", ".ico",
    )
    _NODE_BUILTINS = {
        "assert", "buffer", "child_process", "crypto", "events", "fs", "http",
        "https", "module", "os", "path", "process", "stream", "url", "util",
        "worker_threads", "zlib",
    }

    @classmethod
    def _package_root(cls, path: str, package_roots: Set[str]) -> str:
        parent = PurePosixPath(path).parent
        candidates = [parent, *parent.parents]
        for candidate in candidates:
            root = "" if candidate == PurePosixPath(".") else candidate.as_posix()
            if root in package_roots:
                return root
        return ""

    @classmethod
    def _resolve_local_reference(
        cls,
        files: Dict[str, Dict[str, Any]],
        importer: str,
        reference: str,
        root: str,
    ) -> Optional[str]:
        value = unquote(reference.strip())
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or value.startswith("//"):
            return None
        value = parsed.path
        if not value:
            return None

        if value.startswith("@/"):
            value = f"{root}/src/{value[2:]}" if root else f"src/{value[2:]}"
            candidate = posixpath.normpath(value)
        elif value.startswith("/"):
            candidate = posixpath.normpath(posixpath.join(root, value.lstrip("/")))
        else:
            candidate = posixpath.normpath(
                posixpath.join(posixpath.dirname(importer), value)
            )
        if candidate == ".." or candidate.startswith("../") or candidate.startswith("/"):
            return ""

        candidates = [candidate]
        if not PurePosixPath(candidate).suffix:
            candidates.extend(candidate + suffix for suffix in cls._HTML_SOURCE_EXTENSIONS)
            candidates.extend(
                posixpath.join(candidate, "index" + suffix)
                for suffix in cls._HTML_SOURCE_EXTENSIONS
            )
        for path in candidates:
            if path in files:
                return path
        return ""

    @classmethod
    def _validate_web_references(
        cls,
        files: Dict[str, Dict[str, Any]],
        package_manifests: Dict[str, Dict[str, Any]],
        issues: List[ValidationIssue],
        technology_stack: Optional[str],
    ) -> None:
        package_roots = set(package_manifests)
        css_references: Set[str] = set()
        html_parsers: Dict[str, _HTMLAssetParser] = {}

        def add_reference(source_path: str, reference: str, root: str) -> Optional[str]:
            resolved = cls._resolve_local_reference(files, source_path, reference, root)
            if resolved is None:
                return None
            if not resolved:
                issues.append(ValidationIssue(
                    f"Generated asset '{reference}' referenced by {source_path} does not exist "
                    "or escapes the project root.",
                    path=source_path,
                ))
                return ""
            if resolved.lower().endswith(".css"):
                css_references.add(resolved)
            return resolved

        for path, entry in files.items():
            content = entry["content"]
            suffix = PurePosixPath(path).suffix.lower()
            root = cls._package_root(path, package_roots)
            if suffix in {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}:
                for pattern in cls._JS_IMPORT_PATTERNS:
                    for reference in pattern.findall(content):
                        if reference.startswith((".", "/", "@/")):
                            add_reference(path, reference, root)
                for match in cls._JS_IMPORT_PATTERNS[0].finditer(content):
                    reference = match.group(1)
                    if reference.endswith(".css"):
                        resolved = cls._resolve_local_reference(files, path, reference, root)
                        if resolved:
                            css_references.add(resolved)
            elif suffix == ".css":
                for pattern in (cls._CSS_IMPORT_PATTERN, cls._CSS_URL_PATTERN):
                    for reference in pattern.findall(content):
                        add_reference(path, reference, root)
            elif suffix in {".html", ".htm"}:
                parser = _HTMLAssetParser()
                try:
                    parser.feed(content)
                    parser.close()
                except ValueError as exc:
                    issues.append(ValidationIssue(
                        f"Invalid HTML in {path}: {exc}",
                        path=path,
                    ))
                    continue
                html_parsers[path] = parser
                for reference in parser.references:
                    add_reference(path, reference, root)

        for root, manifest in package_manifests.items():
            dependencies = {}
            for field in (
                "dependencies",
                "devDependencies",
                "optionalDependencies",
                "peerDependencies",
            ):
                value = manifest.get(field)
                if isinstance(value, dict):
                    dependencies.update(value)

            for path, entry in files.items():
                if cls._package_root(path, package_roots) != root:
                    continue
                if PurePosixPath(path).suffix.lower() not in {
                    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx",
                }:
                    continue
                for pattern in cls._JS_IMPORT_PATTERNS:
                    for reference in pattern.findall(entry["content"]):
                        if reference.startswith((".", "/", "@/")) or reference.startswith("node:"):
                            continue
                        package = reference.split("/", 1)[0]
                        if package.startswith("@"):
                            package = "/".join(reference.split("/")[:2])
                        if package not in cls._NODE_BUILTINS and package not in dependencies:
                            issues.append(ValidationIssue(
                                f"Imported package '{package}' in {path} is not declared "
                                f"in {root or '.'}/package.json.",
                                path=path,
                            ))

            has_react_packages = "react" in dependencies or "react-dom" in dependencies
            has_react = "react" in dependencies and "react-dom" in dependencies
            has_vite = "vite" in dependencies
            stack = (technology_stack or "").lower()
            if "react native" in stack or "next" in stack:
                continue
            expects_react_vite = (
                "react" in stack
            )
            if not has_react_packages and not expects_react_vite:
                continue
            if not (has_react and has_vite):
                issues.append(ValidationIssue(
                    f"React/Vite project in {root or '.'} must declare both react, react-dom, "
                    "and vite in its package dependencies."
                ))
                continue

            scripts = manifest.get("scripts")
            build_script = scripts.get("build", "") if isinstance(scripts, dict) else ""
            if not isinstance(build_script, str) or not re.search(r"\bvite\s+build\b", build_script):
                issues.append(ValidationIssue(
                    f"React/Vite project in {root or '.'} must define a 'vite build' script."
                ))

            index_path = posixpath.join(root, "index.html") if root else "index.html"
            parser = html_parsers.get(index_path)
            if parser is None:
                issues.append(ValidationIssue(
                    f"React/Vite project is missing {index_path}.",
                    path=index_path,
                ))
                continue
            local_module_scripts = [
                reference
                for reference in parser.module_scripts
                if reference.startswith((".", "/", "@/"))
                and cls._resolve_local_reference(files, index_path, reference, root)
            ]
            if not local_module_scripts:
                issues.append(ValidationIssue(
                    f"{index_path} must reference a local JavaScript module entry point.",
                    path=index_path,
                ))
            jsx_paths = {
                path for path in files
                if cls._package_root(path, package_roots) == root
                and PurePosixPath(path).suffix.lower() in {".jsx", ".tsx"}
            }
            if len(jsx_paths) < 2:
                issues.append(ValidationIssue(
                    f"React/Vite project in {root or '.'} must include an application component "
                    "in addition to its entry point."
                ))
            css_paths = {
                path for path in files
                if cls._package_root(path, package_roots) == root
                and PurePosixPath(path).suffix.lower() == ".css"
            }
            if not css_paths:
                issues.append(ValidationIssue(
                    f"React/Vite project in {root or '.'} must include a stylesheet."
                ))
            elif not css_paths.intersection(css_references):
                issues.append(ValidationIssue(
                    f"React/Vite project in {root or '.'} has no stylesheet imported or linked "
                    "from its generated files."
                ))

    @classmethod
    def _parse_package_manifests(
        cls,
        files: Dict[str, Dict[str, Any]],
        issues: List[ValidationIssue],
    ) -> Dict[str, Dict[str, Any]]:
        manifests: Dict[str, Dict[str, Any]] = {}
        for path, entry in files.items():
            if PurePosixPath(path).name != "package.json":
                continue
            try:
                manifest = json.loads(entry["content"])
            except json.JSONDecodeError as exc:
                issues.append(ValidationIssue(
                    f"Invalid JSON in {path}, line {exc.lineno}: {exc.msg}",
                    path=path,
                ))
                continue
            if not isinstance(manifest, dict):
                issues.append(ValidationIssue(
                    f"Generated package manifest must be a JSON object: {path}",
                    path=path,
                ))
                continue
            root = "" if PurePosixPath(path).parent == PurePosixPath(".") else PurePosixPath(path).parent.as_posix()
            manifests[root] = manifest
        return manifests

    @staticmethod
    def _module_name(path: str) -> str:
        parts = list(PurePosixPath(path).with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts.pop()
        while parts and parts[0] in {"backend", "src"}:
            parts.pop(0)
        return ".".join(parts)

    @staticmethod
    def _module_symbols(tree: ast.Module) -> Set[str]:
        names: Set[str] = set()

        def add_target(target: ast.AST) -> None:
            for child in ast.walk(target):
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    names.add(child.id)

        def visit_statements(statements: Iterable[ast.stmt]) -> None:
            for node in statements:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    names.add(node.name)
                    continue
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names:
                        names.add(alias.asname or alias.name.split(".")[0])
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        add_target(target)
                elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                    add_target(node.target)
                elif isinstance(node, (ast.For, ast.AsyncFor)):
                    add_target(node.target)
                    visit_statements(node.body)
                    visit_statements(node.orelse)
                elif isinstance(node, (ast.With, ast.AsyncWith)):
                    for item in node.items:
                        if item.optional_vars:
                            add_target(item.optional_vars)
                    visit_statements(node.body)
                elif isinstance(node, ast.If):
                    visit_statements(node.body)
                    visit_statements(node.orelse)
                elif isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                    visit_statements(node.body)
                    visit_statements(node.orelse)
                    visit_statements(node.finalbody)
                    for handler in node.handlers:
                        if handler.name:
                            names.add(handler.name)
                        visit_statements(handler.body)

        visit_statements(tree.body)
        return names

    @staticmethod
    def _static_all(tree: ast.Module) -> Optional[Set[str]]:
        for node in tree.body:
            targets = []
            value = None
            if isinstance(node, ast.Assign):
                targets = node.targets
                value = node.value
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
                value = node.value
            if any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets):
                if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
                    if all(isinstance(item, ast.Constant) and isinstance(item.value, str) for item in value.elts):
                        return {item.value for item in value.elts}
                return None
        return None

    @staticmethod
    def _relative_module(current_module: str, is_package: bool, level: int, module: Optional[str]) -> Optional[str]:
        package_parts = current_module.split(".") if is_package else current_module.split(".")[:-1]
        keep = len(package_parts) - level + 1
        if level < 1 or keep < 0:
            return None
        parts = package_parts[:keep]
        if module:
            parts.extend(module.split("."))
        return ".".join(parts)

    @staticmethod
    def _module_level_import_ids(tree: ast.Module) -> Set[int]:
        imports: Set[int] = set()
        pending = list(tree.body)
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.add(id(node))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            for _, value in ast.iter_fields(node):
                if isinstance(value, list):
                    pending.extend(item for item in value if isinstance(item, ast.AST))
                elif isinstance(value, ast.AST):
                    pending.append(value)
        return imports

    @classmethod
    def validate(
        cls,
        files: List[Dict[str, Any]],
        technology_stack: Optional[str] = None,
    ) -> None:
        modules: Dict[str, ast.Module] = {}
        module_paths: Dict[str, str] = {}
        trees: Dict[str, Tuple[str, ast.Module, bool]] = {}
        packages: Set[str] = set()
        issues: List[ValidationIssue] = []
        files_by_path: Dict[str, Dict[str, Any]] = {}

        for entry in files:
            if not isinstance(entry, dict):
                issues.append(ValidationIssue("Each generated file must be an object."))
                continue
            path = PurePosixPath(
                str(entry.get("path", "")).replace("\\", "/")
            ).as_posix()
            if (
                not path
                or path == "."
                or path.startswith("/")
                or "\x00" in path
                or ".." in PurePosixPath(path).parts
            ):
                issues.append(ValidationIssue(
                    f"Unsafe or missing generated file path: {path or '(empty)'}.",
                    path=path or None,
                ))
                continue
            if path in files_by_path:
                issues.append(ValidationIssue(
                    f"Duplicate generated file path: {path}.",
                    path=path,
                ))
                continue
            source = entry.get("content")
            if not isinstance(source, str):
                issues.append(ValidationIssue(
                    f"Generated file content is missing or invalid: {path}.",
                    path=path,
                ))
                continue
            if not source.strip() and not (
                PurePosixPath(path).name == "__init__.py"
                and PurePosixPath(path).suffix.lower() == ".py"
            ):
                issues.append(ValidationIssue(
                    f"Generated file content is blank: {path}.",
                    path=path,
                ))
                continue
            normalized_entry = dict(entry)
            normalized_entry["content"] = source
            files_by_path[path] = normalized_entry
            if not path.endswith(".py"):
                continue

            try:
                tree = ast.parse(source, filename=path)
            except SyntaxError as exc:
                issues.append(ValidationIssue(
                    f"Python syntax error in {path}, line {exc.lineno}: {exc.msg}",
                    path=path,
                ))
                continue

            module = cls._module_name(path)
            if not module:
                continue
            is_package = PurePosixPath(path).name == "__init__.py"
            if module in modules:
                issues.append(ValidationIssue(
                    f"Duplicate generated Python module '{module}' in {module_paths[module]} and {path}.",
                    path=path,
                    module=module,
                    related_paths=(module_paths[module],),
                ))
                continue

            modules[module] = tree
            module_paths[module] = path
            trees[path] = (module, tree, is_package)

            parts = module.split(".")
            for index in range(1, len(parts)):
                packages.add(".".join(parts[:index]))
            if is_package:
                packages.add(module)

            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for keyword in node.keywords:
                        if keyword.arg and keyword.arg.startswith("primary_") and keyword.arg != "primary_key":
                            issues.append(ValidationIssue(
                                f"Invalid SQLAlchemy keyword '{keyword.arg}' in {path}, "
                                f"line {node.lineno}. Use primary_key=True.",
                                path=path,
                            ))

        symbols = {module: cls._module_symbols(tree) for module, tree in modules.items()}
        all_exports = {module: cls._static_all(tree) for module, tree in modules.items()}
        internal_roots = {
            module.split(".", 1)[0]
            for module in set(modules) | packages
            if module
        }
        edges: Dict[str, Set[str]] = {module: set() for module in modules}
        edge_lines: Dict[Tuple[str, str], int] = {}

        def exists(module: str) -> bool:
            return module in modules or module in packages

        def is_package(module: str) -> bool:
            return module in packages

        def resolve_import(
            module: str,
            node: ast.AST,
            path: str,
            current: str,
            current_is_package: bool,
            module_level: bool,
        ) -> None:
            def add_edge(dependency: str) -> None:
                if module_level and dependency != module and dependency in modules:
                    edges[module].add(dependency)
                    edge_lines[(module, dependency)] = node.lineno

            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported = alias.name
                    if imported.split(".", 1)[0] not in internal_roots:
                        continue
                    if not exists(imported):
                        parent_path = module_paths.get(imported.rpartition(".")[0])
                        issues.append(ValidationIssue(
                            f"Missing generated module '{imported}' imported in {path}, line {node.lineno}.",
                            path=path,
                            module=imported,
                            related_paths=(parent_path,) if parent_path else (),
                        ))
                        continue
                    add_edge(imported)
                return

            imported_module = node.module or ""
            if node.level:
                resolved = cls._relative_module(current, current_is_package, node.level, node.module)
                if resolved is None:
                    issues.append(ValidationIssue(
                        f"Invalid relative import in {path}, line {node.lineno}.",
                        path=path,
                    ))
                    return
                imported_module = resolved
            if not imported_module:
                if node.level:
                    issues.append(ValidationIssue(
                        f"Invalid relative import in {path}, line {node.lineno}.",
                        path=path,
                    ))
                return
            if imported_module.split(".", 1)[0] not in internal_roots:
                return
            if not exists(imported_module):
                parent_path = module_paths.get(imported_module.rpartition(".")[0])
                issues.append(ValidationIssue(
                    f"Missing generated module '{imported_module}' imported in {path}, line {node.lineno}.",
                    path=path,
                    module=imported_module,
                    related_paths=(parent_path,) if parent_path else (),
                ))
                return

            add_edge(imported_module)

            for alias in node.names:
                if alias.name == "*":
                    exported = all_exports.get(imported_module)
                    if exported is not None:
                        for name in exported:
                            if (
                                name not in symbols.get(imported_module, set())
                                and not (is_package(imported_module) and exists(f"{imported_module}.{name}"))
                            ):
                                issues.append(ValidationIssue(
                                    f"Missing generated package export '{name}' listed in __all__ "
                                    f"for '{imported_module}' in {module_paths.get(imported_module, path)}.",
                                    path=module_paths.get(imported_module, path),
                                    module=imported_module,
                                    related_paths=(path,),
                                ))
                    continue

                child_module = f"{imported_module}.{alias.name}"
                available = alias.name in symbols.get(imported_module, set())
                child_available = is_package(imported_module) and exists(child_module)
                dynamic_exports = "__getattr__" in symbols.get(imported_module, set())
                if not available and not child_available and not dynamic_exports:
                    issues.append(ValidationIssue(
                        f"Missing generated symbol '{alias.name}' imported from '{imported_module}' "
                        f"in {path}, line {node.lineno}.",
                        path=path,
                        module=imported_module,
                        related_paths=(module_paths.get(imported_module, ""),),
                    ))
                if child_available:
                    add_edge(child_module)

        for path, (module, tree, package) in trees.items():
            module_level_imports = cls._module_level_import_ids(tree)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    resolve_import(
                        module,
                        node,
                        path,
                        module,
                        package,
                        id(node) in module_level_imports,
                    )

            exports = all_exports.get(module)
            if exports is not None:
                for name in exports:
                    if (
                        name not in symbols.get(module, set())
                        and not (package and exists(f"{module}.{name}"))
                    ):
                        issues.append(ValidationIssue(
                            f"Missing generated package export '{name}' listed in __all__ "
                            f"for '{module}' in {path}.",
                            path=path,
                            module=module,
                        ))

        visited: Set[str] = set()
        active: List[str] = []
        reported_cycles: Set[frozenset] = set()

        def visit(module: str) -> None:
            if module in active:
                cycle = active[active.index(module):] + [module]
                identity = frozenset(cycle)
                if identity not in reported_cycles:
                    reported_cycles.add(identity)
                    path = module_paths.get(cycle[0])
                    line = edge_lines.get((cycle[0], cycle[1]))
                    location = f" in {path}, line {line}" if path and line else ""
                    issues.append(ValidationIssue(
                        f"Circular import detected: {' -> '.join(cycle)}{location}.",
                        path=path,
                        module=cycle[0],
                        related_paths=tuple(module_paths[item] for item in cycle[1:-1] if item in module_paths),
                    ))
                return
            if module in visited:
                return
            active.append(module)
            for dependency in sorted(edges.get(module, set())):
                visit(dependency)
            active.pop()
            visited.add(module)

        for module in sorted(modules):
            visit(module)

        package_manifests = cls._parse_package_manifests(files_by_path, issues)
        cls._validate_web_references(
            files_by_path,
            package_manifests,
            issues,
            technology_stack,
        )

        if issues:
            raise CodeValidationError(issues)
