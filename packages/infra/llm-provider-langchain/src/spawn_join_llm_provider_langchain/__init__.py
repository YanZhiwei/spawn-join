"""LangChain-first model factory for SpawnJoin LLM channels."""

from .config import ChatModelConfig
from .factory import create_chat_model
from .invocation import InvocationDetails, InvocationResult, ainvoke_with_details
from .model_file import ModelCatalog, ModelSummary, load_model_catalog

__all__ = [
    "ChatModelConfig",
    "InvocationDetails",
    "InvocationResult",
    "ModelCatalog",
    "ModelSummary",
    "ainvoke_with_details",
    "create_chat_model",
    "load_model_catalog",
]
