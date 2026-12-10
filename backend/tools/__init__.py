"""LLM-callable tool wrappers around Core V1 and the active application's lab (lab/apps/registry.py)."""
from backend.tools.registry import TOOL_REGISTRY, dispatch, openai_tools

__all__ = ['TOOL_REGISTRY', 'dispatch', 'openai_tools']
