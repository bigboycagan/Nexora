# How Nexora works

## The loop (`src/nexora/agent.py`)

1. **Observe.** `ScreenCapturer` grabs the monitor with `mss`, scales it so the long side is at most
   `screenshot_max_side` px, draws the mouse pointer and encodes it as JPEG. On Windows, `uia.py` walks the
   foreground window and the taskbar with UI Automation (with a time budget of about 0.8 s). It lists visible
   buttons, edits, links, list items and so on as `[id] Role 'Name' @(x,y)`, in screenshot coordinates.
2. **Think.** The provider sends the task, the screenshot and the element list to the model, together with the
   tool definitions from `actions.py`. Only the last `keep_screenshots` images stay in the conversation, so
   long tasks don't overflow the context or the bill.
3. **Approve.** Before an action runs, `Action.is_risky()` checks the model's own `risky` flag, the label of
   the element being clicked (send, delete, buy, gönder, sil…) and a few dangerous key combinations. Risky
   actions go through the `confirm` callback, which shows a countdown or a yes/no prompt.
4. **Act.** `Executor` maps screenshot coordinates back to physical screen pixels (the process is DPI-aware)
   and uses `pyautogui` for the mouse. Typing uses Win32 `SendInput` with `KEYEVENTF_UNICODE`, so Turkish
   and any other characters work. If an action fails or is declined, the rest of that batch is skipped and
   the model is told why.
5. Repeat until the model calls `done`, the user stops it, or `max_steps` is reached.

## Providers (`src/nexora/providers/`)

| Kind | Used for | API |
|---|---|---|
| `openai_responses` | OpenAI | Responses API, `store=False`, reasoning items replayed via `reasoning.encrypted_content` |
| `anthropic` | Anthropic | Messages API, `tool_use` / `tool_result` blocks |
| `openai_chat` | Gemini, OpenRouter, Ollama, LM Studio, vLLM, llama.cpp… | Chat Completions with `tools` |

Each provider supports two **tool modes**:

- `tools`: native function calling, the default.
- `json`: the action list is appended to the system prompt and the model answers with a JSON block. Use it
  for local models without tool calling. A text reply that contains JSON is also parsed in `tools` mode as a
  fallback.

### Adding a provider

Subclass `Provider` (`providers/base.py`), implement `first_step` and `next_step`, return `Turn` objects,
then add a preset to `config.PRESETS` and a branch to `make_provider`. Tests in `tests/test_core.py` show
how to fake an SDK client.

## Why not each vendor's built-in "computer use" tool?

Vendor computer-use tools differ in action names, coordinate systems and availability, and local models
don't have them. Nexora's own small tool set behaves the same with every model, and it adds
`click_element`, which the built-in tools lack and which matters most for speed on Windows.
