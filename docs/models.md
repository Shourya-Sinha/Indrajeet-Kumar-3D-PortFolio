# Models

JARVIS works with several models at once and picks one for each request. Everything here is done on the page **AI Models**; nothing needs a change in the code.

## The local model

[Ollama](https://ollama.com) runs models on your own computer: free, private, without a limit. JARVIS starts with `qwen3.5:4b`, which can chat, use tools and see pictures, and fits a computer with 16 GB of memory.

Set it up in the installer, or by hand:

1. Install Ollama from ollama.com. Its icon appears next to the clock.
2. **AI Models > On this computer**: enter `qwen3.5:4b` and press **Get**. In a terminal it is `ollama pull qwen3.5:4b`.
3. **AI Models > Models**: press **Test**. It sends one real request and shows how long the first word took.

| Model | Download | For |
|---|---|---|
| `qwen3.5:2b` | 2.7 GB | Weak computers |
| `qwen3.5:4b` | 3.3 to 4 GB | The starting point for 16 GB of memory |
| `qwen3.5:9b` | 6.6 to 7.6 GB | Better answers. With 16 GB it leaves little for other programs. |
| `embeddinggemma` | 0.6 GB | Finds memories by meaning, not only by words. Needs Ollama 0.11.10 or newer. |

Without a graphics card a local model answers slowly, because all of its work is done by the processor. JARVIS loads one local model at a time and unloads it after 10 minutes without use. It does not load one when too little memory would stay free.

Ollama also offers models that run on **its own servers**; their names end in `-cloud` or `:cloud`. JARVIS asks Ollama about that and treats them as cloud models, with the same rules for private data. To switch them off in Ollama itself, set the environment variable `OLLAMA_NO_CLOUD` to `1` and restart it.

## Changing the model

| You want | Do this |
|---|---|
| A new version of the local model | **On this computer > Update** |
| Another local model | Download it there, then press **Use in JARVIS**. Under **Models** you choose its tasks and turn the old one off or delete it. |
| Another cloud model | **Providers > Add a model** at the provider. JARVIS lists what it offers. |
| Another provider | **Providers > Add a provider**: choose it, paste the key |
| A server of your own | Choose "Other OpenAI-compatible API", "Other Anthropic-compatible API" or LM Studio and enter its address |
| One model for everything | **Always one model** at the top. Nothing else is tried then. |
| Another order for one task | **Order per task**. There are seven: conversation, fast routing (which agent fits), coding, security, reasoning, vision and memory search. |

Speech recognition and voices have their own models, in **Settings > Voice**.

For each model you can set how much text it gets, how long an answer may be, its temperature, its time limit, whether it can use tools and see pictures, and your own daily limit.

## Free allowances of cloud providers

Looked up on 22 December 2026. **These numbers change often and nobody guarantees them.** The page of the provider counts.

| Provider | What was free | Key |
|---|---|---|
| Google Gemini | No official numbers. Developers measured about 20 requests a day for Flash and 500 for Flash-Lite. Google may use what you send in the free tier to improve its products. | aistudio.google.com |
| Groq | 100 requests and 200,000 tokens a day per model, no card needed | console.groq.com |
| OpenRouter | Models ending in `:free`: 20 requests a minute, 50 a day (1,000 a day after buying 10 credits once) | openrouter.ai |
| SambaNova | 20 requests a day per model without a payment method | cloud.sambanova.ai |
| Cohere | Trial keys for evaluation only, about 1,000 calls a month | dashboard.cohere.com |
| Cerebras | Trial credit only. It needs a payment method and ends after 30 days. | cloud.cerebras.ai |
| Mistral | Sources disagree. JARVIS treats it as paid. | console.mistral.ai |
| OpenAI, Anthropic | Nothing free. JARVIS uses them only if you add them. | |

These numbers were checked on **22 December 2026**; `jarvis/data/providers.json` carries the same figures with a link to each source. Providers change their allowances often, so treat them as a starting point, not a promise.

JARVIS counts every request itself (**Usage**). Where a provider reports what is left, it shows that number and says that it is official.

## What happens when a model cannot answer

JARVIS tries the models for a task in this order: cloud before local, each group by priority, unless you set an order yourself. The reason decides what happens next:

| Reason | What JARVIS does |
|---|---|
| Allowance used up | Skips the model until the reset the provider names, or until the provider's midnight |
| No credit | Skips it for 6 hours |
| Too many requests at once | Waits if it is short, otherwise takes the next model |
| No network, timeout, error of the server | Tries again up to two times with growing pauses, then takes the next model. After three failures in a row it leaves the model alone for a minute. |
| Wrong key, unknown model | Takes the next model and shows you what to correct. It does not try again before you changed something. |
| Everything failed | Says so, with the reason for each model |

A single failed request is never taken for an empty allowance. If a model stops in the middle of a task, the next one continues with everything that was already done; no action runs twice. Under each answer you see which model gave it.

## What leaves your computer

- **Local models:** nothing.
- **Cloud models** get your request, the conversation and what tools returned for it.
- **Private content** (your files and their names, your code, the screen, the clipboard, output of the terminal, memories marked as private) goes to a cloud provider only after you agreed. JARVIS asks once per task for each new thing. If you decline, a local model does the work. Change this under **Your files and private memories in cloud models**.
- **Only models on this computer** at the top of the page stops all cloud models at once.
- API keys are kept in the Windows Credential Manager. The panel never shows them again, and they are masked in logs and diagnostics.

Some tools ask services on the internet, whichever model is used: weather (Open-Meteo), speed test (Cloudflare), web search, YouTube, and OSV for known flaws in the packages of your projects. Each of them gets only what it needs, for example a town or the name of a package. You can turn every tool off in **Settings > Permissions**.
