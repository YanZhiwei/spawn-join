# spawn-join-llm-provider-langchain

[简体中文](README.md) | [English](README.en.md)

把**显式协议配置**转换成配置好的 LangChain `BaseChatModel`。

应用直接使用 LangChain 的消息、工具、流式输出和回调；这个包只负责：

- 根据 protocol / endpoint / model 创建 `ChatOpenAI` 或 `ChatAnthropic`；
- 从显式 `model.yaml` 加载一组模型，按 `default` 或名字创建；
- 把三种协议的类型化选项映射成 LangChain 构造参数；
- 在创建模型前校验配置和选项；
- 用 `SecretStr` 包装 API key。

它不重新定义消息、内容块、工具、请求/响应、流式事件或 `LLMProvider`。

**目录**

- [为什么用这个包](#为什么用这个包)
- [状态](#状态)
- [安装](#安装)
- [快速开始](#快速开始)
- [模型文件与凭据](#模型文件与凭据)
- [协议与选项](#协议与选项)
- [思考与思考强度](#思考与思考强度)
- [工具调用](#工具调用)
- [流式输出](#流式输出)
- [调用详情（增强返回）](#调用详情增强返回)
- [配置与错误](#配置与错误)
- [渠道桥接与目录检视](#渠道桥接与目录检视)
- [安全](#安全)
- [设计边界](#设计边界)
- [开发与验证](#开发与验证)
  - [真实 Key live 测试](#真实-key-live-测试)
  - [Zed 快捷运行](#zed-快捷运行)
  - [GitHub 手动 live 作业](#github-手动-live-作业)
- [相关包](#相关包)
- [维护与发布](#维护与发布)

## 为什么用这个包

如果应用已经以 LangChain 为运行时，直接用 `ChatOpenAI` / `ChatAnthropic` 也可以。这个包
解决的是**配置边界**：

- 协议由显式 `ProtocolKind` 决定，不根据模型名称猜测；
- `ChatModelConfig` 只包含推理需要的字段，不存储 `ChannelConfig`；`from_channel()` 只是可选转换；
- 选项有类型和范围校验，不通过任意 `**kwargs` 静默传递；
- 渠道/模型配置和 LangChain 构造细节集中在一个工厂里。

## 状态

`0.0.1.dev0`，早期开发，要求 Python `>=3.11`。工厂进行离线构造和校验；返回的模型可在调用时
发起真实请求：

- 构造阶段不发真实 Provider 请求；live 测试在显式启用后调用；
- 不实现 channel HTTP、`ChannelPool`、路由或健康选路；
- 默认 `max_retries=0`，不隐藏 SDK 重试。

## 安装

这些包属于 SpawnJoin monorepo，尚未发布到 PyPI。每个 Distribution 都是独立 uv project：

```powershell
uv sync --locked --directory packages/infra/llm-provider-langchain
```

运行时依赖：

- `spawn-join-llm-provider`
- `spawn-join-common[validation]`
- `langchain-core`
- `langchain-openai`
- `langchain-anthropic`
- `pydantic`
- `PyYAML`
- `python-dotenv`

## 快速开始

### 离线构造：无需密钥或服务

将下面代码保存为仓库根目录的 `construct_demo.py`，执行
`uv run --locked --project packages/infra/llm-provider-langchain python construct_demo.py`。
它只构造并校验模型，不发请求；假密钥不能用于真实调用。预期输出为 `ChatOpenAI demo-model`。

```python
from spawn_join_llm_provider import ChatCompletionsOptions, ProtocolKind
from spawn_join_llm_provider_langchain import ChatModelConfig, create_chat_model

model = create_chat_model(
    ChatModelConfig(
        protocol=ProtocolKind.CHAT_COMPLETIONS,
        endpoint="https://api.example.com/v1",
        model="demo-model",
    ),
    api_key="offline-demo-not-a-real-key",
    options=ChatCompletionsOptions(temperature=0.2, max_output_tokens=1024),
)
print(type(model).__name__, model.model_name)
```

### 完整异步调用：连接自己的服务

将示例保存为仓库根目录的 `quickstart.py`，按实际服务设置 `LLM_API_KEY`、`LLM_BASE_URL`
和 `LLM_MODEL`，再执行
`uv run --locked --project packages/infra/llm-provider-langchain python quickstart.py`。
调用会向该服务发送请求；仅构造模型不会发送请求。

```python
import asyncio
import os

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from spawn_join_llm_provider import ChatCompletionsOptions, ProtocolKind
from spawn_join_llm_provider_langchain import ChatModelConfig, create_chat_model

def build_model() -> BaseChatModel:
    config = ChatModelConfig(
        protocol=ProtocolKind.CHAT_COMPLETIONS,
        endpoint=os.environ["LLM_BASE_URL"],
        model=os.environ["LLM_MODEL"],
        timeout_seconds=60.0,
    )
    return create_chat_model(
        config,
        api_key=os.environ["LLM_API_KEY"],
        options=ChatCompletionsOptions(temperature=0.2),
    )


async def main() -> None:
    model = build_model()
    response = await model.ainvoke([HumanMessage(content="Hello")])
    print(response.content)


if __name__ == "__main__":
    asyncio.run(main())
```

预期打印服务返回的回复正文；具体文字不固定。后续工具与流式示例复用此文件的
`build_model()`，导入时不会触发 `main()` 或发送请求。

`api_key` 只在调用时传入，并立即包装为 `pydantic.SecretStr`；不会进入配置对象、repr 或日志。

## 模型文件与凭据

除了代码构造配置，也可以从显式路径的 `model.yaml` 加载一组模型：

```yaml
schema_version: 1
default: fast

models:
  fast:
    display_name: GPT Test Mini
    protocol: chat_completions
    endpoint: https://api.example.com/v1
    model: gpt-test-mini
    timeout_seconds: 30
    max_retries: 1
    api_key_env: OPENAI_API_KEY
    options:
      temperature: 0.2
      max_output_tokens: 1024

  claude:
    protocol: anthropic_messages
    endpoint: https://api.anthropic.com
    model: claude-test
    api_key_env: ANTHROPIC_API_KEY
    options:
      max_output_tokens: 4096
      thinking:
        mode: budget
        budget_tokens: 2048
```

将上述 YAML 保存为仓库根目录的 `model.yaml`，并设置 `OPENAI_API_KEY` 与
`ANTHROPIC_API_KEY`（或使用下方 `.env`）。将下面代码保存为 `catalog_demo.py`，执行
`uv run --locked --project packages/infra/llm-provider-langchain python catalog_demo.py`。
这里只构造模型，预期列出 `fast` 和 `claude` 两个条目；示例模型名是占位值，真实调用前需替换。

```python
from spawn_join_llm_provider_langchain import ModelCatalog

catalog = ModelCatalog.from_file()  # CWD/model.yaml + CWD/.env (if present)
model = catalog.create_chat_model()  # default: fast
claude = catalog.create_chat_model("claude")

for item in catalog.models:
    print(item.name, item.model, item.display_name)
```

`load_model_catalog("model.yaml", env_file=".env")` 是等价的函数入口，保留用于兼容。省略 `path` 时默认读取当前工作目录的 `model.yaml`；`env_file` 默认 `"auto"`，读取当前工作目录的 `.env`（存在时），`None` 关闭。

`.env` 只保存 key，模型文件只保存变量名：

```dotenv
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
```

规则：

- `.env` 默认读取当前工作目录的 `.env`（存在时，缺失跳过）；`env_file=None` 关闭；不搜索其他路径。
- 进程环境（或调用方传入的 `environ=`）优先于 `.env`。
- 进程环境存在但为空/空白时报错，不回退到 `.env`。
- `.env` 使用 `interpolate=False`，`${VAR}` 不会被展开，也不会读取进程环境。
- 加载时只快照 `api_key_env` 引用到的变量；不修改 `os.environ`。
- 不实现变量插值、内联 `api_key`、多文件合并或热重载。
- 所有校验失败抛 `ConfigurationError`，带 YAML 路径；错误和 `repr` 不含密钥或文件行内容。
- `display_name` 缺省回退为选择名；它不参与查找、`default` 或协议选择。

### 模型元数据快照

`schema_version: 2` 的条目可以选择性声明元数据：

```yaml
schema_version: 2
default: fast
models:
  fast:
    protocol: chat_completions
    endpoint: https://api.example.com/v1
    model: gpt-5
    api_key_env: OPENAI_API_KEY
    metadata_ref: openai/gpt-5
    metadata_source:
      models.dev:
        provider: openai
        model: gpt-5
    metadata:
      pricing:
        currency: USD
        rates:
          - modality: text
            direction: input
            unit: per_million_tokens
            amount: 1.25
```

上面的 v2 YAML 是独立的模型文件示例。先按[同步工具说明](../llm-model-sync/README.md#使用者安装与日常操作)
生成 `model-metadata.json`，再保存下面代码为 `metadata_catalog_demo.py`，使用同一个适配包环境
运行；两个数据文件都位于当前目录，且 `OPENAI_API_KEY` 已配置。

```python
from spawn_join_llm_provider_langchain import ModelCatalog

catalog = ModelCatalog.from_file(
    "model.yaml",
    metadata_file="model-metadata.json",
)
summary = catalog.models[0]
print(summary.metadata_ref, summary.metadata)
```

规则：

- `metadata_ref` 使用 `<lab>/<model>` 显式匹配，不做名称模糊猜测。
- `metadata_source` 必须和 `metadata_ref` 同时存在；它只用于同步工具解析渠道覆盖，
  不参与协议选择或模型创建。
- 合并优先级：共享模型事实 → `channels.<条目名>` → 条目的 `metadata` 人工覆盖。
- `metadata_file=None` 时不读取快照，行为与 v1 完全一致；提供路径但文件缺失、JSON
  非法或 `base_model` 不匹配时抛 `ConfigurationError`。
- 加载快照不发起网络请求，也不搜索 AppData；路径必须显式传入。
- 元数据是只读描述，不驱动路由、降级或能力协商。
- `metadata_source` 的坐标校验失败会转换为带字段路径的 `ConfigurationError`，公开消息
  不回显非法值；原始异常保存在 `__cause__` 中，完整 traceback 可能包含原始输入。

## 协议与选项

| 协议 | 返回类型 | 选项映射 |
|---|---|---|
| `chat_completions` | `ChatOpenAI`（`use_responses_api=False`） | `temperature`、`max_completion_tokens`、`top_p`、`stop_sequences`、`seed`、`reasoning_effort` |
| `responses` | `ChatOpenAI`（`use_responses_api=True`） | `temperature`、`max_completion_tokens`、`top_p`、`store`、`reasoning_effort`、`truncation` |
| `anthropic_messages` | `ChatAnthropic` | `temperature`、`max_tokens_to_sample`、`top_p`、`top_k`、`stop`、`thinking`、`reasoning_effort` |

三种协议都显式设置 `max_retries`（默认 `0`）、endpoint 和 timeout。

Anthropic 未配置 `max_output_tokens` 时沿用 LangChain 的模型默认输出预算；具体值由
模型与已安装的 LangChain 版本决定。显式配置和原生调用时的 `max_tokens` 覆盖仍然有效。

### Chat Completions

```python
from spawn_join_llm_provider import ChatCompletionsOptions

options = ChatCompletionsOptions(
    temperature=0.2,
    max_output_tokens=1024,
    top_p=0.9,
    stop=("\n\n", "END"),
    seed=42,
    reasoning_effort="medium",
)
```

### Responses

```python
from spawn_join_llm_provider import ResponsesOptions

options = ResponsesOptions(
    temperature=0.1,
    max_output_tokens=2048,
    store=False,
    reasoning_effort="medium",
    truncation="disabled",
)
```

### Anthropic Messages

如果网关要求特定 API 版本，在该模型条目的 `options` 中设置
`anthropic_version: "2023-06-01"`，或在 Python 中设置
`AnthropicMessagesOptions(anthropic_version="2023-06-01")`。版本值使用
`YYYY-MM-DD` 字符串，通过 `anthropic-version` 请求头发送。省略时由 SDK 选择默认版本。

```python
from spawn_join_llm_provider import (
    AnthropicMessagesOptions,
    AnthropicThinkingBudget,
)

options = AnthropicMessagesOptions(
    temperature=0.5,
    max_output_tokens=4096,
    top_p=0.7,
    top_k=10,
    stop_sequences=("\n\n",),
    thinking=AnthropicThinkingBudget(budget_tokens=2048),
)
```

`AnthropicThinkingAdaptive()` 可用于自适应 thinking，`AnthropicThinkingDisabled()`
表示显式关闭。budget 模式要求 `max_output_tokens` 存在且大于 `budget_tokens`；
adaptive 与 disabled 模式都不接受 `budget_tokens`。

## 思考与思考强度

**当前就可以通过 LangChain 原生调用参数控制思考，无需修改工厂或新增 Options 字段。**
`create_chat_model()` 返回原生 `BaseChatModel`；协议选项是构造默认值，单次调用参数直接
交给 LangChain，并按其规则覆盖默认值。

### 单次调用设置强度

以下是完整异步调用示例。`protocol` 必须与服务端接口匹配，可选择
`CHAT_COMPLETIONS`、`RESPONSES` 或 `ANTHROPIC_MESSAGES`：

```python
import asyncio
import os

from langchain_core.messages import HumanMessage
from spawn_join_llm_provider import ProtocolKind
from spawn_join_llm_provider_langchain import ChatModelConfig, create_chat_model


async def main() -> None:
    model = create_chat_model(
        ChatModelConfig(
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            endpoint=os.environ["LLM_BASE_URL"],
            model=os.environ["LLM_MODEL"],
            timeout_seconds=60.0,
        ),
        api_key=os.environ["LLM_API_KEY"],
    )

    response = await model.ainvoke(
        [HumanMessage(content="分析这个方案的优缺点")],
        reasoning_effort="high",
        max_tokens=8192,
    )
    print(response.content)


asyncio.run(main())
```

运行前设置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。地址应使用对应服务的 API
base URL，模型必须支持所选协议和参数；实际执行 `ainvoke()` 会向该服务发送请求。
示例显式设置 `max_tokens`，以满足 Anthropic 的必填输出预算；LangChain 会为 OpenAI
协议转换为相应的 token 上限参数。预算值仍需符合目标模型限制。

同一个 `reasoning_effort` 名称由 LangChain 按协议处理：

| 协议 | 调用参数 | LangChain 负责的请求映射 |
|---|---|---|
| `chat_completions` | `reasoning_effort="high"` | `reasoning_effort` |
| `responses` | `reasoning_effort="high"` | `reasoning.effort` |
| `anthropic_messages` | `reasoning_effort="high"` | `output_config.effort` |

不需要在应用中手工组装 `reasoning` / `output_config`，也不需要把强度换算成 token
预算。Anthropic 的 `effort` 是 LangChain `reasoning_effort` 的别名；通常只传一个即可。

### Anthropic 显式思考模式

以下片段放在异步函数内，`model` 必须由 `ANTHROPIC_MESSAGES` 协议创建，并使用支持
相应模式的模型：

```python
# 自适应思考，并指定投入强度。
response = await model.ainvoke(
    [HumanMessage(content="分析这个方案的优缺点")],
    thinking={"type": "adaptive"},
    reasoning_effort="high",
    max_tokens=8192,
)
```

对于支持固定预算或关闭思考的模型，也可以分别使用：

```python
# 固定预算：budget_tokens 至少为 1024，且小于 max_tokens。
response = await model.ainvoke(
    [HumanMessage(content="分析这个方案的优缺点")],
    thinking={"type": "enabled", "budget_tokens": 2048},
    max_tokens=4096,
)

# 显式关闭：仅适用于支持 disabled 的模型。
response = await model.ainvoke(
    [HumanMessage(content="你好")],
    thinking={"type": "disabled"},
    max_tokens=4096,
)
```

### 默认值、兼容性与边界

- 三种 Options 都已支持 `reasoning_effort` 的 `low` / `medium` / `high`；
  `AnthropicMessagesOptions` 另外支持固定预算和自适应 `thinking`。这不限制原生调用参数入口。
- `None` 在 `Options` 中表示不指定该默认值，不等于显式关闭思考。YAML 中省略
  `reasoning_effort`（或整个 `options`）同样表示不指定；显式 `reasoning_effort: null`
  会在创建模型前以带字段路径的 `ConfigurationError` 拒绝。Python `None` 不等同于 YAML null。
- 字段同名不代表各模型支持相同等级，也不保证所有模型都允许关闭思考。思考强度不等于
  固定 token 预算；不指定 `thinking` 时的行为由 LangChain 和目标模型决定。
- 上述调用形状对照了仓库 `uv.lock` 中的 `langchain-openai==1.7.3` 和
  `langchain-anthropic==1.7.7`。`langchain-core` 与 `langchain-anthropic` 的声明下限为
  `>=1.5.0,<2.0`，`langchain-openai` 保持 `>=1.0,<2.0`；下限本身不等于所有中间版本均已验证。
  在仓库内请使用 `uv sync --locked`，其他环境应核对实际安装版本。
- 兼容 OpenAI 的服务未必支持相同的思考扩展。本包不猜测模型能力、不自动切换协议或
  降级参数；不支持参数时的异常由 LangChain / 服务端产生，应用负责处理。
- 这些示例说明现有调用入口，不代表本项目已执行真实 Provider 集成验证。

参考：[LangChain OpenAI 集成](https://docs.langchain.com/oss/python/integrations/chat/openai)、
[LangChain Anthropic reasoning_effort](https://reference.langchain.com/python/langchain-anthropic/chat_models/ChatAnthropic/reasoning_effort)。

## 工具调用

先保存完整的 `quickstart.py` 并配置同样的三个环境变量；将下面代码保存为同目录的
`tools_demo.py`，执行 `uv run --locked --project packages/infra/llm-provider-langchain python tools_demo.py`。
模型必须支持工具调用；示例完成一轮工具请求、应用执行、结果回传与最终回复。

```python
import asyncio

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from quickstart import build_model


@tool
def lookup(order_id: str) -> str:
    """Look up the shipping status of a demo order."""
    return "shipped" if order_id == "A-100" else "unknown order"


async def main() -> None:
    model = build_model()
    messages: list[BaseMessage] = [HumanMessage(content="Where is order A-100?")]
    response = await model.bind_tools([lookup]).ainvoke(messages)
    messages.append(response)
    if not response.tool_calls:
        print(response.content)
        return
    for call in response.tool_calls:
        if call["name"] != lookup.name:
            raise ValueError("Unexpected tool requested")
        output = lookup.invoke(call["args"])
        messages.append(ToolMessage(content=str(output), tool_call_id=call["id"]))
    final = await model.ainvoke(messages)
    print(final.content)


if __name__ == "__main__":
    asyncio.run(main())
```

`response.tool_calls` 是 LangChain 的 `AIMessage` 字段；应用把结果作为 `ToolMessage`
传回模型，不需要项目转换层。

## 流式输出

同样复用 `quickstart.py` 和环境变量。将下面代码保存为 `stream_demo.py`，执行
`uv run --locked --project packages/infra/llm-provider-langchain python stream_demo.py`。
预期随着服务返回逐块输出文本；确切文本和分块由服务决定。

```python
import asyncio

from langchain_core.messages import HumanMessage
from quickstart import build_model


async def main() -> None:
    model = build_model()
    async for chunk in model.astream([HumanMessage(content="Say hello.")]):
        if chunk.text:
            print(chunk.text, end="", flush=True)
    print()


if __name__ == "__main__":
    asyncio.run(main())
```

`astream` 产生 LangChain `AIMessageChunk`；文本、工具参数和 usage 元数据都直接来自
LangChain。

## 调用详情（增强返回）

需要把回答和本次调用的观测信息一起返回时，使用显式的 `ainvoke_with_details()`。
它接受 `create_chat_model()` 返回的 `BaseChatModel`，返回原生 `AIMessage` 和不可变的
`InvocationDetails`，不改变工厂签名、消息类型或原有调用方式。`protocol` 必须与模型的
配置一致。`config` 和其余参数透传给 LangChain。

```python
from spawn_join_llm_provider import ProtocolKind
from spawn_join_llm_provider_langchain import ainvoke_with_details

result = await ainvoke_with_details(
    model,
    "分析这个方案",
    protocol=ProtocolKind.RESPONSES,
    session_id=app_session_id,
)
print(result.message.text)
print(result.details.cache_hit_rate, result.details.duration_ms)
```

### 调用模式

- `stream=True` 会消费完整流并聚合为 `AIMessage`，保留工具调用和协议适用的最终用量。首个非空
  可见正文到达时记录 `ttft_ms`；纯推理和空白片段不计入。没有观察到可见正文时，`ttft_ms`
  为 `None`。
- `stream=False`（默认）调用 LangChain 的 `ainvoke`，保留原生缓存和流式行为，包括回调触发的
  流式调用。
- 模型禁用流式时，`stream=True` 回退为普通请求，`ttft_ms` 为 `None`；普通请求不会携带调用
  参数或模型默认值中的流式专用选项。

### 流式选项

对于本入口消费的 Chat Completions 流：

- `stream_usage` 控制 `include_usage`，并保留 `stream_options` 中的其他字段。
- `stream_options=None` 清除继承的流式选项，同时保留 `extra_body` 的其他字段和调用方明确传入的配置。
- 用量选项由 LangChain、模型配置或调用方提供；本入口不额外注入。原生模型异常和取消继续传播，
  本入口会关闭它消费的流。
- 本入口不修改模型配置，也不额外发起请求。

### 用量与缓存

| 协议 / 模式 | 用量规则 |
|---|---|
| Chat Completions 普通调用 | 从响应元数据的原始 `token_usage` 读取；缺失值为 `None`，显式零保留为 `0`。 |
| Chat Completions 流式调用、Responses | 使用 LangChain 归一化值；Provider 未报告的计数可能显示为 `0`。 |
| Anthropic 普通调用 | 使用返回消息中的用量；缺失的缓存字段保持 `None`。 |
| Anthropic 流式调用 | 使用 usage delta 报告的累计值；逐字段取最新值，后续 delta 省略的字段沿用之前的值。锁定版 LangChain 的公开 chunk 不暴露 `message_start` usage。 |

Anthropic 流式调用只有在实际 usage delta 提供相应数据时才记录输入和缓存字段，缺失的 cache 组件
不会被当作零。只有 uncached input、cache read 和 cache creation 的总输入口径都能建立时，才提供
`input_tokens` 与 `cache_hit_rate`。可观测但不完整的输出、reasoning、cache read 或 cache creation
仍会保留在 `InvocationDetails`；原生 `AIMessage.usage_metadata` 可能为 `None`，因为 LangChain
要求完整的 total/input 字段。完整消息回退沿用原生用量，包括显式零值。

`cache_hit_rate` 的计算方式是 `cache_read_tokens / input_tokens`；仅当分子和分母已知、分母为正且
分子不超过分母时提供。

### 标识与结束状态

| 字段 | 规则 |
|---|---|
| `duration_ms` | 使用单调时钟，测量从调用开始到完整响应到达的耗时。 |
| `session_id` | 由调用方传入，不从其他 ID 推断。 |
| `request_id` | 仅在响应元数据暴露响应头时读取，例如 OpenAI 协议模型设置 `include_response_headers=True`。Anthropic 适配器没有对应的公开开关，因此保持 `None`。 |
| `response_id` / `model` | 分别取上游响应 ID 和响应报告的模型名；缺失时保持 `None`。 |
| `finish_reason` | 使用协议原生结束原因：Chat Completions 的 `finish_reason`、Anthropic 的 `stop_reason`；Responses 使用存在时的 `incomplete_details.reason`。 |
| `response_status` | 保留 Responses 的原始 `status`，例如 `completed` 或 `incomplete`。收到 HTTP 响应不代表生成完整。 |
| 费用、路由、字节数、HTTP 状态码 | 本入口不计算或推断，仍由元数据或调用方处理。 |

## 配置与错误

`ChatModelConfig` 继承共享 `EndpointConfig`，字段是扁平的：

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class ChatModelConfig(EndpointConfig):
    model: str
    max_retries: int = 0
```

它**不存储 `ChannelConfig`**。只想调用模型时，不需要渠道名称或凭据引用；需要桥接时用
`ChatModelConfig.from_channel()` 做一次性转换。

以下情况在构造模型前抛 `ConfigurationError`：

| 情况 | 结果 |
|---|---|
| `api_key` 为空或只有空白 | `ConfigurationError` |
| `model` 为空或只有空白 | `ConfigurationError` |
| `max_retries < 0` | `ConfigurationError` |
| protocol / endpoint / timeout 非法 | `ConfigurationError`（继承自 `EndpointConfig`） |
| 选项类型与协议不匹配 | `ConfigurationError` |
| 选项值非法 | `ConfigurationError` |
| 未知 protocol 值 | `ConfigurationError` |
| 模型文件缺失、不可读或非 UTF-8 | `ConfigurationError`（含路径） |
| YAML 语法错误、重复键 | `ConfigurationError`（含行列，不含文件内容） |
| 递归 YAML 别名 | `ConfigurationError`（recursive alias，不含位置） |
| `schema_version` / 字段 / 选项非法 | `ConfigurationError`（含 YAML 路径） |
| 密钥变量缺失或为空 | `ConfigurationError`（含模型名与变量名） |
| 显式 `env_file` 路径不存在 | `ConfigurationError`（默认 `.env` 缺失时跳过） |

LangChain 调用阶段的异常由 LangChain/应用处理；本包不复制一套推理异常层次。

## 安全

- API key 只在工厂调用时传入，并包装为 `SecretStr`。
- `ChatModelConfig` 不保存 API key；`ModelCatalog` 只保留被 `api_key_env` 引用的
  `.env` 快照用于创建，不提供公开读取，`repr` 不显示。
- `.env` 默认读取当前工作目录的 `.env`（存在时）；`env_file=None` 关闭；`interpolate=False`，不会展开 `${VAR}`。
- 进程环境优先；进程环境存在但为空时报错，不回退到 `.env`。
- 加载时只快照被 `api_key_env` 引用的变量；不修改 `os.environ`。
- endpoint 拒绝内嵌用户名/密码、空白/控制字符、非法 host/port。
- 错误信息不拼接 YAML 行内容，不回显密钥值。
- 默认 `max_retries=0`，不隐藏 SDK 的自动重试。

## 渠道桥接与目录检视

`spawn-join-llm-provider` 的 `ChannelConfig` 和 `ModelInfo` 可以直接接入本包；它们通常由
`spawn-join-llm-channel` 发现，不需要网络或新的 YAML 字段：

```python
from spawn_join_llm_provider import ChannelConfig, ModelInfo, ProtocolKind
from spawn_join_llm_provider_langchain import (
    ChatModelConfig,
    ModelSummary,
    create_chat_model,
)

channel = ChannelConfig(
    name="primary",
    protocol=ProtocolKind.CHAT_COMPLETIONS,
    endpoint="https://api.example.com/v1",
    credential_ref="OPENAI_API_KEY",
)
info = ModelInfo(id="gpt-test", display_name="GPT Test")

summary = ModelSummary.from_model_info(info, name="fast")
config = ChatModelConfig.from_channel(channel, model=summary.model)
model = create_chat_model(config, api_key="sk-...")
```

- `ChatModelConfig.from_channel()` 只复制 protocol/endpoint/timeout，并设置 model 与
  `max_retries`；不发起请求。
- `ModelSummary.from_model_info()` 只填 name/model/display_name；不伪造元数据。
- `ModelCatalog.get(name)`、`names`、`len(catalog)`、`name in catalog` 提供只读检视；
  `ModelSummary` 还包含 protocol/endpoint/timeout/max_retries/options。
- `create_chat_model()` 的签名、返回类型和行为保持不变，仍返回原生 `BaseChatModel`。

`spawn-join-llm-channel` 不属于本包的运行时依赖；桥接只使用协议包中的类型。

## 设计边界

- 不定义 `Message`、内容块、工具、`ChatRequest`、`ChatResponse`、`StreamEvent` 或
  `LLMProvider`。
- 不提供 `map_options()` / `bind_options()` 之类的公共字典通道；选项在构造时映射。
- 不实现真实 channel HTTP、pool、路由、健康选路或 HTTP 连接池。
- 不根据模型名称推断协议；协议必须显式配置。
- 模型文件加载与环境变量解析归本适配包；协议包保持框架无关且不新增依赖。
- 公共 API 为 `ChatModelConfig`、`InvocationDetails`、`InvocationResult`、`ModelCatalog`、
  `ModelSummary`、`ainvoke_with_details`、`create_chat_model`、`load_model_catalog`，由
  [`test_public_api.py`](tests/test_public_api.py) 固定。

模型文件的内部字段结构集中声明在 `model_file/_input.py`，由 `_validation.py` 的有类型
helper 统一检查结构和严格值类型，再由 `_schema.py` 组装现有配置对象。严格读取和 Pydantic
异常转换复用 `spawn-join-common`，错误类型、null 规则和首个错误顺序仍由本适配包定义。
它们都是适配包的私有实现，不增加公共 API；YAML 重复键检查、缺省与显式 `null` 的区别、领域校验顺序及
安全错误路径保持不变。新增字段时同步维护对应输入模型、领域映射和回归测试，不再重复
维护允许字段集合与协议选项的逐字段读取代码。条目级字段仍按原领域构造顺序读取，以保持
多处输入同时非法时的首个错误。

## 开发与验证

```powershell
uv lock --check --directory packages/infra/llm-provider-langchain
uv sync --locked --directory packages/infra/llm-provider-langchain
```

开发工具（Black/isort、Ruff、Pyright、pytest、Coverage.py）位于包内 dev group。
默认测试覆盖模型构造、配置解析，以及真实 SDK 对测试自有本机 HTTP/SSE 服务的请求转换；
不访问外部 Provider，不使用真实凭据。`tests/live/` 的十条真实调用场景默认跳过。

从仓库根复跑 CI 的单元覆盖率检查（仅本包源码，含语句和分支，排除集成、live 和运行入口检查；
总覆盖率低于 97% 时 `coverage report` 失败）：

```powershell
$provider = 'packages/infra/llm-provider-langchain'
uv run --locked --no-sync --directory $provider coverage run -m pytest -q --ignore=tests/integration --ignore=tests/live --ignore=tests/test_live_entrypoints.py
uv run --locked --no-sync --directory $provider coverage report
```

### 真实 Key live 测试

从仓库根准备环境，并将[模型模板](tests/live/model.example.yaml)复制为同目录的
`model.local.yaml`（已加入 Git 忽略）。替换所需条目的 `endpoint`、`model`，模型文件
只保留 `api_key_env` 变量名。推荐的本地 Key 位置是包根目录
`packages/infra/llm-provider-langchain/.env`（已加入 Git 忽略），也可放在仓库根 `.env`
或由进程环境注入；文件路径由命令显式指定，不自动搜索。每个函数默认选择与协议值同名的条目：
`chat_completions`、`responses`、`anthropic_messages`。

```powershell
uv sync --locked --directory packages/infra/llm-provider-langchain
Copy-Item packages/infra/llm-provider-langchain/tests/live/model.example.yaml packages/infra/llm-provider-langchain/tests/live/model.local.yaml
```

显式运行一条 Chat Completions 文本检查（一次推理请求）：

```powershell
uv run --locked --no-sync --no-env-file --project packages/infra/llm-provider-langchain pytest -q --live-env-file packages/infra/llm-provider-langchain/.env packages/infra/llm-provider-langchain/tests/live/test_live_invoke.py::test_chat_completions --run-live --live-model-file packages/infra/llm-provider-langchain/tests/live/model.local.yaml
```

`--live-env-file` 给 pytest 指定可选凭据文件，进程环境中的同名变量优先。使用仓库根 `.env` 时把路径改为 `.env` 即可。
将文件名改为 `test_live_streaming.py` 可检查完整流；函数名可改为 `test_responses`
或 `test_anthropic_messages`。目录条目使用其他名字时，追加 `--live-model NAME`，
其协议仍须匹配所选函数。只运行一条时，不要求其他条目的 Key。

准备好三个条目及所需凭据后，可运行六条基础用例：

```powershell
$provider = 'packages/infra/llm-provider-langchain'
uv run --locked --no-sync --no-env-file --project $provider pytest -q --live-env-file "$provider/.env" "$provider/tests/live/test_live_invoke.py" "$provider/tests/live/test_live_streaming.py" --run-live --live-model-file "$provider/tests/live/model.local.yaml"
```

**可选能力测试。** 在本地模型目录的 `models` 下复制对应协议条目，使用下表中的别名，
并填写明确支持对应能力的模型 ID。未配置的能力会跳过；也可用 `--live-model NAME`
为单条用例指定同协议的现有条目。

| 协议 | 默认别名 | `test_live_capabilities.py` 中的函数 |
| --- | --- | --- |
| `chat_completions` | `tool_calling` | `test_tool_calling` |
| `responses` | `responses_tool_calling` | `test_responses_tool_calling` |
| `anthropic_messages` | `anthropic_messages_tool_calling` | `test_anthropic_messages_tool_calling` |
| `chat_completions` | `structured_output` | `test_structured_output` |

工具检查只发一次请求，验证模型返回的工具名和参数，不执行工具。结构化输出检查显式发送
原生 `response_format: json_schema`，并用严格 schema 校验响应。Anthropic 工具检查需选用
允许强制指定工具的模型配置，不要同时启用与此冲突的思考模式。

在 Zed 中把光标放在对应函数里，就能用下方的 Run 或 Debug 入口。命令行运行时可将上述两个文件参数替换为
`"$provider/tests/live/test_live_capabilities.py::test_tool_calling"` 或对应的结构化输出目标，并加 `-rs` 查看跳过原因。

运行规则：

- `-m live` 仅选择类别；`--run-live` 才启用调用。默认运行即使有 Key 也跳过；
  `--collect-only` 只列出场景，不读取 live 文件、不创建客户端。
- 启用后缺文件、未知条目、缺 Key、空白 Key、协议不匹配或预算不合规则失败；
  专用显式运行没有任何 live 用例实际通过时，退出码非零。
- `max_retries` 必须为 `0`，`timeout_seconds` 必须在 `(0, 120]`，
  `options.max_output_tokens` 必须显式在 `1..4096`。模板使用 30 秒/256 tokens，
  Responses 设置 `store: false`。思考模型可能需要在范围内提高预算才能产生可见正文。
- 文本检查要求有效 `AIMessage` 和非空正文。流式检查通过 LangChain `astream` 消费至结束并要求可见文本。
  网关原始 SSE 终止帧需用 HTTP 工具单独检查。调用有整体截止，AnyIO 会话结束时清理 SDK 客户端。
- 认证、限流、超时、空流或 SDK 报告的流中断都按失败处理。测试禁用重试、重定向、tracing 和调用期 SDK 日志。
  失败输出可用的异常类型、HTTP 状态、已知供应商错误码和格式受限的请求 ID。Key、端点和原始响应不输出。
- 使用合成提示与专用测试账户；token 上限不等于金额上限，账户额度由供应商侧管理。
  `skipped` 和本机协议回归通过均不代表真实 Provider 已验证。

### Zed 快捷运行

仓库根的 [`.zed/tasks.json`](../../../.zed/tasks.json) 提供 `LLM live: current test`。
先准备包内 `tests/live/model.local.yaml`，并通过包根 `.env` 或 Zed 继承的进程环境提供 Key。
Zed 任务显式读取 `packages/infra/llm-provider-langchain/.env`；`.env` 可省略，进程环境优先。
把光标放在一个 live 测试函数上，
执行 `task: spawn` → 选择该任务；修改后用 `task: rerun` 重跑相同目标。
任务使用本包 locked uv 环境、仓库根 CWD、独立路径参数并关闭同任务并发。
普通 Python 测试按钮继续使用默认离线入口。

要单步调试，先在 Zed 的 Python 工具链中选本包 `.venv`，在用例里的 `model.ainvoke(...)` 或
`model.astream(...)` 调用行设断点，再按 **F4** 或执行 `debugger: start`，选择
**`Debug Live: current test`**。该[调试配置](../../../.zed/debug.json)通过 Debugpy 启动同一条 pytest，
允许进入 SDK 源码。运行和调试都要求恰好选中一个函数；如果光标在函数外导致选中整份文件，
pytest 会在请求前失败。断点暂停时间会计入已启动的超时预算；需要长时间检查时，先在 `async with live_model(...)` 行停住。
Zed Agent 面板和本包的进程环境/凭据文件分别提供各自的 Key。

### GitHub 手动 live 作业

[LLM Provider Live](../../../.github/workflows/llm-provider-live.yml) 由维护者手动触发，
选择一个 `protocol` 和有权限的 `model`，执行该协议文本与流式两条检查。
先在仓库创建 `llm-live` environment，将部署分支策略限制为默认分支，并配置对应
`OPENAI_API_KEY` 或 `ANTHROPIC_API_KEY` secret。自有兼容端点可设置同一 environment
的 `OPENAI_BASE_URL` 或 `ANTHROPIC_BASE_URL` secret；省略时沿用模板的官方端点。

工作流在 checkout 前检查默认分支，只向调用步骤注入选中 Key；临时 YAML 只引用
`LIVE_API_KEY`，不上传响应或录制文件。该作业独立于日常 required `Quality Gate`。
合并本地配置不等于 environment 已设置或远端已运行，真实结果以对应运行记录为准。

维护者新增协议或选项时：

1. 在协议包增加类型化选项和校验；
2. 在 [`factory.py`](src/spawn_join_llm_provider_langchain/factory.py) 增加显式映射分支；
3. 在 [`test_factory.py`](tests/test_factory.py) 和
   [`test_public_api.py`](tests/test_public_api.py) 增加回归；
4. 检查
   包边界
   是否仍与[当前架构边界](../../../docs/architecture/boundaries.md)一致。

## 相关包

- [`spawn-join-llm-provider`](../../core/llm-provider/README.md)：endpoint、channel、
  协议选项和错误契约。
- [`spawn-join-llm-channel`](../llm-channel/README.md)：真实 Provider 连接、认证检查和
  模型发现；通过 `ChatModelConfig.from_channel` 接入本包。
- [`spawn-join-common`](../../core/common/README.md)：共享严格读取与 Pydantic 异常转换；
  本包保留自己的输入 schema、错误类型、null 规则和首个错误顺序。
- [`spawn-join-core`](../../core/spawn-join-core/README.md)：共享配置、异常和类型。

许可证见 [LICENSE](LICENSE)。

## 维护与发布

本包由 SpawnJoin 仓库维护者拥有，作者为 Yan Zhiwei。源码位于
`src/spawn_join_llm_provider_langchain/`，`tests/` 保存离线契约、本机集成回归和显式启用的 live 场景。
开发需要 uv 0.7.13+ 和 Python 3.11+。报告问题时提供不含凭据的最小配置。本包独立版本化，尚未
发布，也未配置自动发布。公共 API 变更需同步测试、两种语言 README、兼容性说明，并取得
单独的发布授权。
