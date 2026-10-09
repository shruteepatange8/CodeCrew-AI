import re
from typing import Any, Dict, Mapping, Optional, Tuple, get_args, get_origin


ROUTE_PARAMETER_PATTERN = re.compile(r"\{([^{}]+)\}")


def extract_route_parameters(route_template: str) -> Tuple[str, ...]:
    """Return each path parameter placeholder in declaration order."""
    return tuple(dict.fromkeys(ROUTE_PARAMETER_PATTERN.findall(route_template)))


def deterministic_parameter_value(
    name: str,
    type_hint: Optional[Any] = None,
) -> Any:
    """Return a stable example value, preferring a source-derived type hint."""
    hint_type = type_hint
    if get_origin(hint_type) is not None:
        hint_type = next(
            (arg for arg in get_args(hint_type) if arg is not type(None)),
            hint_type,
        )
    if hint_type in (bool, float, int, str):
        hint = hint_type.__name__
    else:
        hint = str(hint_type).lower() if hint_type is not None else ""
    if hint in {"bool", "boolean"}:
        return True
    if hint in {"float", "double"}:
        return 1.0
    if hint in {"int", "integer"}:
        return 1
    if hint in {"str", "string"}:
        return "test"

    lowered = name.lower()
    if "uuid" in lowered:
        return "00000000-0000-0000-0000-000000000001"
    if lowered == "id" or lowered.endswith("_id") or lowered.endswith("id"):
        return 1
    if lowered in {"int", "integer"}:
        return 1
    if lowered in {"float", "double"}:
        return 1.0
    if lowered in {"bool", "boolean"}:
        return True
    if lowered in {"str", "string"}:
        return "test"
    return "test"


def materialize_route_template(
    route_template: str,
    path_params: Mapping[str, Any],
) -> str:
    """Replace every required placeholder, rejecting missing values explicitly."""
    placeholders = extract_route_parameters(route_template)
    missing = [
        name
        for name in placeholders
        if name not in path_params or path_params[name] is None
    ]
    if missing:
        raise ValueError(
            "Missing materialization value for route parameter(s): "
            + ", ".join(missing)
        )
    return ROUTE_PARAMETER_PATTERN.sub(
        lambda match: str(path_params[match.group(1)]),
        route_template,
    )


def materialize_route_example(
    route_template: str,
    parameter_types: Optional[Mapping[str, Any]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Build deterministic values and materialize a route template."""
    parameter_types = parameter_types or {}
    path_params = {
        name: deterministic_parameter_value(name, parameter_types.get(name))
        for name in extract_route_parameters(route_template)
    }
    return materialize_route_template(route_template, path_params), path_params
