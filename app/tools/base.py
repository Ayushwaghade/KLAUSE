from typing import Callable, Dict, Any, List, Optional
import functools
import inspect
from pydantic import BaseModel, ConfigDict


class BaseTool(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    description: str
    func: Callable
    destructive: bool = False
    group: str = "core"
    input_schema: Optional[Dict[str, Any]] = None
    source: str = "native"
    untrusted_output: bool = False


# Global registry dict mapping tool name to BaseTool instance
tool_registry: Dict[str, BaseTool] = {}
_registry_version: int = 0


def get_registry_version() -> int:
    """Returns monotonic counter incremented whenever tool_registry changes."""
    return _registry_version


def register_tool(tool_instance: BaseTool) -> None:
    """Registers or replaces a BaseTool in tool_registry and bumps the version."""
    global _registry_version
    tool_registry[tool_instance.name] = tool_instance
    _registry_version += 1


def unregister_tools_by_source(source: str) -> int:
    """Removes all tools originating from a given source (e.g. 'mcp:playwright')."""
    global _registry_version
    to_remove = [name for name, t in tool_registry.items() if t.source == source]
    for name in to_remove:
        del tool_registry[name]
    if to_remove:
        _registry_version += 1
    return len(to_remove)


def tool(name: Optional[str] = None, description: Optional[str] = None, destructive: bool = False, group: str = "core"):
    """Decorator to register a function as a KLAUSE tool."""
    def decorator(func: Callable):
        tool_name = name or func.__name__
        tool_desc = description or func.__doc__ or f"Runs the {tool_name} tool."
        tool_instance = BaseTool(
            name=tool_name,
            description=tool_desc.strip(),
            func=func,
            destructive=destructive,
            group=group,
            source="native",
        )
        register_tool(tool_instance)

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            return func(*args, **kwargs)
        return wrapper
    return decorator


def _format_params_from_schema(schema: Dict[str, Any]) -> str:
    """Formats concise parameter signatures from a JSON Schema object."""
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    params_list = []
    for param_name, prop_def in props.items():
        if not isinstance(prop_def, dict):
            params_list.append(param_name)
            continue
        if "default" in prop_def:
            params_list.append(f"{param_name}={repr(prop_def['default'])}")
        elif param_name not in required:
            ptype = prop_def.get("type", "any")
            params_list.append(f"{param_name}: {ptype}=None")
        else:
            params_list.append(param_name)
    return ", ".join(params_list)


def _format_tool_line(name: str, tool_inst: BaseTool) -> str:
    """Formats a single tool entry for LLM prompt injection."""
    if tool_inst.input_schema is not None:
        params_str = _format_params_from_schema(tool_inst.input_schema)
    else:
        sig = inspect.signature(tool_inst.func)
        params_list = []
        for param_name, param in sig.parameters.items():
            if param_name in ("confirm_fn", "self", "args", "kwargs"):
                continue
            default_str = ""
            if param.default != inspect.Parameter.empty:
                default_str = f"={repr(param.default)}"
            params_list.append(f"{param_name}{default_str}")
        params_str = ", ".join(params_list)
    destructive_str = " (DESTRUCTIVE)" if tool_inst.destructive else ""
    return f"- {name}({params_str}){destructive_str}: {tool_inst.description}"


def get_tool_definitions() -> str:
    """Format registered tools for the LLM prompt with their exact signatures."""
    return "\n".join(_format_tool_line(name, inst) for name, inst in tool_registry.items())


def get_tool_definitions_for_groups(groups: list[str]) -> str:
    """Format registered tools for the LLM prompt that match the specified groups."""
    return "\n".join(
        _format_tool_line(name, inst)
        for name, inst in tool_registry.items()
        if inst.group in groups
    )
