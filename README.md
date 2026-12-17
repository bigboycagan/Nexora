# Nexora

**An open-source AI agent that uses your Windows PC for you.** Type or say what you want ("open Notepad and
write a shopping list", "rename the screenshots on my desktop by date", "find the cheapest flight in this tab")
and Nexora looks at the screen, then clicks, types and switches apps until the task is done.

- **Your model, your choice:** your own API key for OpenAI, Anthropic, Google Gemini or OpenRouter, or a
  **local model** through Ollama or LM Studio. Nothing goes through a Nexora server, because there isn't one.
- **Fast on Windows:** besides the screenshot, Nexora reads the Windows UI Automation tree, so the model can
  click "[7] Button 'Save'" directly instead of guessing pixels. The model can also send several actions per turn.
- **Voice:** press `Ctrl+Alt+V` (or click 🎤) and just talk. Speech-to-text runs locally with faster-whisper (CPU or NVIDIA GPU), or through
  OpenAI.
- **Safe by default:** actions that send, delete, buy or submit get a cancellable countdown (or a yes/no
  prompt). Press `Ctrl+Alt+X`, or slam the mouse into a screen corner, to stop at once. Nexora's own window is
  hidden from its screenshots.
- **MIT licensed.**

> Nexora is an independent open-source project. It is not affiliated with, endorsed by, or based on code from
> OpenAI or any other company. Product names mentioned belong to their owners.

<p align="center"><img src="docs/img/working.png" width="760" alt="Nexora asking for approval before a risky click"></p>

🇹🇷 [Türkçe açıklama aşağıda](#türkçe)

---

## Install

**Option A: download the app.** Get `Nexora-windows-x64.zip` from
[Releases](https://github.com/bigboycagan/Nexora/releases), unzip it and run `Nexora.exe`.

**Option B: with Python 3.10+** (needed for voice input):

```powershell
pip install "nexora @ git+https://github.com/bigboycagan/Nexora"
# with voice input:
pip install "nexora[voice] @ git+https://github.com/bigboycagan/Nexora"
```

## Set up a model

Run `nexora setup`, or click ⚙ in the app, then pick one of these:

| Provider | Default model | Key |
|---|---|---|
| `openai` | `gpt-6.1-terra` | `OPENAI_API_KEY` |
| `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `gemini` | `gemini-flash-latest` | `GEMINI_API_KEY` |
| `openrouter` | `qwen/qwen3-vl-235b-a22b-instruct` | `OPENROUTER_API_KEY` |
| `ollama` (local) | `qwen3-vl:8b` | none |
| `lmstudio` (local) | `qwen3-vl-8b-instruct` | none |
| `custom` | any OpenAI-compatible server (vLLM, llama.cpp, …) | optional |

Keys are stored in Windows Credential Manager (or read from the environment variable), never in a file.
Any model works as long as it accepts images. You can change the model in the settings.

### Running fully local (no API key)

1. Install [Ollama](https://ollama.com) and run `ollama pull qwen3-vl:8b`. It needs about 6 GB and fits an
   8 GB GPU.
2. `nexora setup`, then choose `ollama`.
3. If the model answers in text instead of calling tools, set **Action format** to `json` in ⚙ Settings, or
   run with `--json-mode`.

Local models are slower and make more mistakes than the big cloud models. The accessibility element list
helps them a lot, so keep it on.

## Use

<p align="center"><img src="docs/img/bar.png" width="700" alt="Nexora command bar"></p>

- **App:** run `nexora` (or `Nexora.exe`). A floating glass command bar appears at the top of the screen. The
  core orb shows what Nexora is doing: breathing when idle, spinning arcs while thinking, ripples while
  listening, and a countdown ring while it waits for your approval. While the agent is in control, the
  edges of the screen glow; the bar and the glow are hidden from the agent's own screenshots. The interface
  is in Turkish or English and follows your Windows language.
  Focus the bar from anywhere with `Ctrl+Alt+Space`. Type a task and press Enter, or hold 🎤 and speak.
  While a task runs you can type a correction ("no, the other file") and it is passed to the agent.
- **Voice mode:** press `Ctrl+Alt+V` anywhere, or click 🎤. The bar steps aside and a small glowing orb
  appears next to your pointer. The orb moves with your voice. It stops listening by itself when you pause,
  then shows what the agent is doing until the task ends: thinking, acting, a countdown with ✓ / ✕ for risky
  steps, then the result. The ✕ on the pill stops everything. If the agent is about to click where a Nexora
  window sits, the window moves out of the way first.

<p align="center"><img src="docs/img/voice.png" width="760" alt="Voice mode: listening, thinking, approval, done"></p>

- **Command line:**

```powershell
nexora "open notepad and write a haiku about winter"
nexora --provider ollama --json-mode "open the Downloads folder"
nexora --dry-run "empty the recycle bin"     # shows the plan, touches nothing
nexora doctor                                # checks screenshot, accessibility, key and model
```

## How it works

```
 ┌───────────── loop ─────────────┐
 │ 1. screenshot (+ UI element list)│
 │ 2. model picks tool calls        │──► click / click_element / type_text / press_keys /
 │ 3. risky? → countdown or ask     │    scroll / drag / open_app / wait / ask_user / done
 │ 4. run them, report results      │
 └──────────────────────────────────┘
```

See [docs/how-it-works.md](docs/how-it-works.md) for details and for how to add a provider.

## Safety

An agent that controls your mouse and keyboard can do real damage. Nexora tries to keep you in charge:

- Actions the model marks as risky, and clicks on buttons like *Send / Delete / Buy / Gönder / Sil*, get a
  countdown you can cancel (`approval = "countdown"`). Use `approval = "ask"` to approve every one.
- The system prompt tells the model to treat on-screen text (web pages, emails) as information, not
  instructions. This lowers the risk of prompt injection but does not remove it, so don't leave Nexora
  unattended on untrusted websites.
- Stop at any time: **Ctrl+Alt+X**, the ■ Stop button, or move the mouse into a screen corner.
- Screenshots go only to the model provider you chose. With a local model nothing leaves your PC.

## Development

```powershell
git clone https://github.com/bigboycagan/Nexora && cd Nexora
pip install -e ".[dev,voice]"   # UI is PySide6 (Qt)
pytest -q
ruff check src tests
pyinstaller packaging/nexora.spec --noconfirm   # builds dist/Nexora.exe
```

Pushing a tag such as `v0.1.0` builds `Nexora.exe` on GitHub Actions and attaches it to a release.

Contributions are welcome: new providers, better element extraction, multi-monitor support, translations.

---

## Türkçe

**Nexora, Windows bilgisayarını senin yerine kullanan açık kaynak bir yapay zeka ajanıdır.** Ne istediğini yaz
ya da söyle ("Not Defteri'ni aç ve alışveriş listesi yaz", "masaüstündeki ekran görüntülerini tarihe göre
adlandır"). Nexora ekrana bakar, iş bitene kadar tıklar, yazar ve uygulamalar arasında geçer.

- **Model senin seçimin:** kendi API anahtarınla OpenAI, Anthropic, Gemini veya OpenRouter kullanabilirsin.
  İstersen Ollama veya LM Studio ile **tamamen yerel** çalıştırırsın. Arada Nexora sunucusu yok.
- **Hızlı:** ekran görüntüsüne ek olarak Windows erişilebilirlik ağacını okur. Model piksel tahmin etmek
  yerine "[7] Düğme 'Kaydet'" diye doğrudan tıklar.
- **Sesli komut:** 🎤 düğmesini basılı tut ve konuş. Ses yerel olarak (faster-whisper) yazıya çevrilir.
  Ayarlarda dili `tr` yap.
- **Güvenli:** gönderme, silme, satın alma gibi işlemlerden önce iptal edebileceğin bir geri sayım çıkar.
  `Ctrl+Alt+X` tuşu ya da fareyi ekranın bir köşesine çekmek her şeyi anında durdurur.

**Kurulum:** [Releases](https://github.com/bigboycagan/Nexora/releases) sayfasından
`Nexora-windows-x64.zip` dosyasını indir ve `Nexora.exe`'yi çalıştır. Ya da Python ile
`pip install "nexora[voice] @ git+https://github.com/bigboycagan/Nexora"` komutunu kullan.

**Yerel model (anahtarsız):** [Ollama](https://ollama.com)'yı kur ve `ollama pull qwen3-vl:8b` çalıştır.
Sonra `nexora setup` ile `ollama`'yı seç. Model araç çağırmıyorsa ⚙ Ayarlar'da "Action format" değerini
`json` yap.

**Kullanım:** `nexora` (veya `Nexora.exe`) ekranın üstünde yarı saydam, neon kenarlı bir komut çubuğu açar.
Soldaki çekirdek Nexora'nın ne yaptığını gösterir: düşünürken döner, dinlerken dalgalanır, onay beklerken geri
sayar. Ajan kontrolü aldığında ekranın kenarları parlar. Arayüz Türkçedir.

**Sesli mod:** her yerden `Ctrl+Alt+V`'ye bas ya da 🎤'ya tıkla ve konuş. Çubuk çekilir, farenin yanında
sesine göre dalgalanan parlak bir küre çıkar. Sustuğunda dinlemeyi kendisi bırakır. Görev bitene kadar
kürenin altındaki küçük etiket ajanın ne yaptığını gösterir; riskli adımlarda ✓ / ✕ ile onay verirsin. `Ctrl+Alt+Space` ile her
yerden odaklanır. Görevi yaz ve Enter'a bas. İş sürerken yeni bir not yazarsan ajana iletilir.

Lisans: MIT. Nexora bağımsız bir projedir; OpenAI veya başka bir şirketle bağlantısı yoktur.
