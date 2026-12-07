"""离线 MVP 演示：审批拒绝、记忆写入、同 thread 重启与回滚。

运行：
    uv run --locked --directory packages/apps/personal-agent python examples/offline_mvp.py

脚本使用确定性 fake model，不需要 Provider 凭据或网络。
"""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from spawn_join_agent_deepagents import ModelBinding, ModelBindings, ModelPurpose
from spawn_join_personal_agent import WorkStatus, WorkStore, main
from spawn_join_personal_agent.memory import MemoryStore


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")


class ScriptedModel(BaseChatModel):
    """按顺序返回固定 AIMessage 的离线模型。"""

    responses: list[AIMessage]
    index: int = 0
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "offline-mvp-scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        del stop, run_manager, kwargs
        self.seen.append(list(messages))
        response = self.responses[min(self.index, len(self.responses) - 1)]
        self.index += 1
        return ChatResult(generations=[ChatGeneration(message=response)])

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: Any | None = None,
        **kwargs: Any,
    ) -> BaseChatModel:
        del tools, tool_choice, kwargs
        return self


def _bindings(model: BaseChatModel) -> ModelBindings:
    return ModelBindings(
        catalog=None,
        bindings=(
            ModelBinding(ModelPurpose.SUPERVISOR, model=model),
            ModelBinding(ModelPurpose.WORKER, model=model),
            ModelBinding(
                ModelPurpose.SUMMARIZATION,
                inherit_from=ModelPurpose.SUPERVISOR,
            ),
        ),
    )


def _models(responses: list[AIMessage]) -> ModelBindings:
    return _bindings(ScriptedModel(responses=responses))


def _write_file_call() -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"file_path": "/notes.txt", "content": "demo"},
                "id": "call-write",
                "type": "tool_call",
            }
        ],
    )


def _memory_read_call(note_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "memory_read",
                "args": {"id": note_id},
                "id": "call-memory-read",
                "type": "tool_call",
            }
        ],
    )


def _memory_write_call() -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "memory_write",
                "args": {
                    "type": "user",
                    "title": "Prefer concise bullets",
                    "content": "Prefer concise bullet points in release notes.",
                },
                "id": "call-memory",
                "type": "tool_call",
            }
        ],
    )


def _chat(
    root: Path,
    thread_id: str,
    inputs: list[str],
    bindings: ModelBindings,
) -> int:
    with patch("builtins.input", side_effect=inputs):
        return main(
            ["--root", str(root), "chat", "--thread", thread_id],
            bindings=bindings,
        )


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="spawn-join-mvp-") as temporary:
        root = Path(temporary) / "host"
        root.mkdir(parents=True)
        (root / "model.yaml").write_text("schema_version: 1\n", encoding="utf-8")

        first = _chat(
            root,
            "demo",
            ["write a note", "r", "/exit"],
            _models([_write_file_call(), AIMessage(content="unused")]),
        )
        assert first == 0
        assert not (root / "workspace" / "notes.txt").exists()
        _say("waiting_approval")
        _say("rejected")

        second = _chat(
            root,
            "demo",
            ["remember: prefer concise bullets", "/exit"],
            _models([_memory_write_call(), AIMessage(content="noted")]),
        )
        assert second == 0
        store = MemoryStore(root / "workspace" / "memory")
        notes = store.list_notes()
        assert len(notes) == 1
        note = notes[0]
        versions = store.history(note.id)
        assert versions
        _say(f"saved {note.id} v{versions[0].version}")
        _say("memory list: 1 note")

        third_model = ScriptedModel(
            responses=[
                _memory_read_call(note.id),
                AIMessage(content="memory context loaded"),
            ]
        )
        third = _chat(
            root,
            "demo",
            ["what do you remember?", "/exit"],
            _bindings(third_model),
        )
        assert third == 0
        assert any(
            note.body in str(message.content) for message in third_model.seen[-1]
        )
        _say("restart thread=demo: memory_read body verified")

        updated = store.write(
            "user",
            note.title,
            "Prefer concise bullet points and British spelling.",
        )
        rolled = store.rollback(note.id, 1)
        assert store.read(note.id).body == note.body
        _say(f"rolled back {note.id} to v1 as v{rolled.version}")
        assert updated.version == 2

        fourth_model = ScriptedModel(
            responses=[
                _memory_read_call(note.id),
                AIMessage(content="rolled back memory loaded"),
            ]
        )
        fourth = _chat(
            root,
            "demo",
            ["check memory after rollback", "/exit"],
            _bindings(fourth_model),
        )
        assert fourth == 0
        assert any(
            note.body in str(message.content) for message in fourth_model.seen[-1]
        )
        _say("post-rollback session: memory_read body verified")

        with WorkStore(root / "data" / "work.db") as work:
            items = [item for item in work.list_all() if item.thread_id == "demo"]
            assert len(items) == 4
            assert items[0].status is WorkStatus.FAILED
            assert items[1].status is WorkStatus.COMPLETED
            assert items[2].status is WorkStatus.COMPLETED
            assert items[3].status is WorkStatus.COMPLETED
        _say("restart thread=demo: history preserved")
        return 0


if __name__ == "__main__":
    raise SystemExit(run_demo())
