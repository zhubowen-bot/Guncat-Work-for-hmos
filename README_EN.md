# Guncat Work

> [中文](README.md) | English

**A native AI workbench on your HarmonyOS phone** — built from scratch in ArkTS / ArkUI, not a client that forwards requests to a cloud runner. **A native `shell`** (mksh + toybox/libarchive/git/ssh/node as HarmonyOS `.so`, no VM, no JIT permission needed) and **native CPython 3.12** (compiled as a HarmonyOS `.so` and run in-process — numpy / pandas / scipy / matplotlib all offline) really run on the device; a Codex-style Agent Loop with **48 tools + 32 skills** closes the loop on-device; both headline forms — **Intelligent UI** (one sentence in, an operable interface out) and **Harness** (multi-turn tool loop + sandboxed workspace) — run on real hardware, producing PPT / Word / Excel / drawings on-device. **Available on HarmonyOS phones, not just HarmonyOS PCs.**

<!-- Demo slot (optional upgrade): a 30–60s real-device screen recording — enter work mode → generate a PPT from one sentence → expand the artifact card → switch to interactive mode and drag a slider to recompute. A moving GIF beats static screenshots. -->

![HarmonyOS](https://img.shields.io/badge/HarmonyOS-API%2026%20(26.0.0)-blue)
![version](https://img.shields.io/badge/version-7.3.0-blue)
![forms](https://img.shields.io/badge/Agent%20Forms-Intelligent%20UI%20%2B%20Harness-blueviolet)
![shell](https://img.shields.io/badge/shell-IEC%20native%20%C2%B7%20no%20VM-orange)
![python](https://img.shields.io/badge/CPython-3.12%20native-3776AB)
![tools](https://img.shields.io/badge/built--in%20tools-48-informational)
![skills](https://img.shields.io/badge/skills-32-informational)
[![license](https://img.shields.io/badge/license-Apache--2.0--NC-red)](LICENSE)
[![CI](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/actions/workflows/ci.yml/badge.svg)](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/actions/workflows/ci.yml)

<p align="center">
  <a href="docs/images/interactive-home.jpg"><img src="docs/images/interactive-home.jpg" width="23%" alt="Interactive Mode home screen" /></a>
  <a href="docs/images/interactive-ui.jpg"><img src="docs/images/interactive-ui.jpg" width="23%" alt="Interactive Mode delivering an operable interface" /></a>
  <a href="docs/images/work-delivery.jpg"><img src="docs/images/work-delivery.jpg" width="23%" alt="Work Mode delivering a long-horizon task" /></a>
  <a href="docs/images/run-js.jpg"><img src="docs/images/run-js.jpg" width="23%" alt="run_js on-device JavaScript sandbox" /></a>
</p>

<p align="center"><sub>Interactive Mode home · an interface delivered by Interactive Mode · a long-horizon task delivered by Work Mode · the <code>run_js</code> on-device JS sandbox　(click any image to enlarge)</sub></p>

## What actually runs on the phone

- ⚡ **A native shell, not a simulated one**: every command is a HarmonyOS native `.so` (mksh, toybox, libarchive, git, dropbear, node) forked and executed directly by the IEC runtime — **no VM, no instruction translation, no JIT permission required**. Pipes, redirections, globbing, `sed`, `awk`, `find`, `tar`, `git` and `ssh` are genuine; a command takes 0.2–1.5 s. The working directory is the **same file system** as the conversation workspace: `cat data/a.csv` and `read_file("data/a.csv")` see the same bytes, not a copy.
- 🐍 **Native CPython 3.12, not emulation**: the interpreter is compiled as a HarmonyOS `.so` and runs inside the app process (no instruction translation — 2–3 orders of magnitude faster than the earlier VM-based execution). numpy / pandas / **scipy** / matplotlib / python-docx / python-pptx / reportlab / sympy ship offline, and CJK charts work out of the box.
- 🧠 **On-device Agent Loop**: 48 built-in tools + 32 skills, multi-turn tool loop, parallel subagents, schedules / goals / session-log search, automatic project instructions and compaction that retains the user's original requirements — long-horizon tasks finish on the phone and land in the sandboxed workspace.
- 📊 **On-device deliverables**: PPT / Word / Excel / SVG come from local generators on a JSON intermediate layer (losslessly readable, operator-style editable); PDFs and Office files are parsed entirely locally, **consuming no multimodal quota**.
- ✦ **Intelligent UI**: one sentence in, a draggable / clickable / instantly recomputing native interface out — charts, tables, metric cards, tab sets and form controls all rendered natively.

## Two headline agent forms, both running on-device

| Form | Modelled on | What it looks like in Guncat Work |
| --- | --- | --- |
| ✦ **Interactive Mode** | GPT's **Intelligent UI** | One sentence in, a **draggable, clickable, instantly re-computing** native interface out: charts / tables / metric cards / tab sets / form controls all rendered natively; zero tool calls by default, the whole interface delivered in a single turn |
| 🛠 **Work Mode** | **DeepSeek Harness** (dsh, a Codex-style Agent Loop) | Multi-turn tool loop + a per-conversation sandboxed workspace + 48 built-in tools; long-horizon tasks run autonomously and produce PPT / Word / Excel / SVG on-device, with the model selecting final deliverables for artifact cards that carry line-level diffs |

The two forms **share the same Agent Loop and sandboxed workspace**, but expose different tool surfaces: Work Mode gets all **48** tools, while Interactive Mode gets a **27-tool subset** by default (read assets / compute real numbers / verify external facts / export files) and defaults to **zero tool calls and a single-turn interface**. Interactive Mode also ships **Capability Scheduling** — nine prompt tiers (Lite / Efficiency / Expert / Classic / Paper Rewrite / Legal Research / Deep Research / Information Filtering / LLM Evaluation). Lite is the original Interactive Mode prompt; the other eight transplant the mature prompt bodies of the former chat-engine agents verbatim and only adapt the delivery form (text in UI components, mermaid replaced by interface layering, parameter confirmation via in-interface forms, platform tools mapped to real ones), with per-tier extra tools (`record_search` / `todo_write`) and recommended reasoning effort. Output richness in the eight tiers treats long text and interactive cards as parallel requirements: long text paragraphs do not count toward the component total, and every 1–2 major sections must include card blocks, charts, metric cards or interactive controls (8–12+ such components per interface), preferring form / slider / switch / option-card controls wherever a parameter or filter is naturally adjustable. The app starts in Interactive Mode by default; the "Interactive Mode / Work Mode" pill in the empty state switches between them.

Underneath both sits **one on-device execution environment**: a complete Linux `shell` when a real terminal is needed, native CPython when data has to be computed, local Office generators when files have to be delivered — all on the phone, with no remote execution service involved.

Interactive Mode reproduces how GPT's Intelligent UI delivers an answer: the reply is no longer plain text but an **interface program** that the app renders into a native, operable interface — bar / line / area / horizontal bar / donut / radial / radar / stacked bar charts, tables, metric cards, image walls, tab sets / accordions / step bars / card blocks, plus a full set of form controls (slider / toggle / radio / multi-select / dropdown / tag picker / tab picker / text input / text area). Control values can even be sent back to the model to trigger a recomputation. Work Mode ports the core Agent Loop of DeepSeek Harness (dsh) to the device.

Every interactive answer ends with a fixed white "one-sentence summary" card that wraps up the key takeaway; card blocks are now white with a 1vp border and a soft shadow, a tab block (strip plus active tab body) wears the same frame so the end of the switchable area is obvious, switch between two-column and full-width single-column layouts, keep metric units on the same line as the value, and bar charts cap bar width and keep gaps between groups so bars never merge into a blob.

The research material on the upstream specs is in the repo too: [open-intelligent-ui spec](docs/reference/open-intelligent-ui-spec.md) · [openui-lang spec](docs/reference/openui-lang-spec.md).

## What this is

Guncat Work is **a native AI workbench on your HarmonyOS phone**: it does not stop at conversation — it moves what "getting work done" needs onto the device, namely a real Linux, a native Python, a tool layer that can read and write the workspace, and a pipeline that delivers the result straight as a file.

Chat mode bundles general-purpose, paper-conversion, legal / research / sift-retrieval and LLM-evaluation agents; it supports the three mainstream protocols (Chat / Responses / Anthropic), native Markdown (including LaTeX formulas and Mermaid diagrams), direct image and document attachment upload, CoreSpeechKit read-aloud and native voice input.

Work Mode brings a sandboxed workspace and tool-calling capability with 48 built-in tools, covering file create/read/update/delete plus pattern-matched search, task lists, image viewing, web downloads, PDF parsing, Office generation and read/write editing (PPT / Word / Excel each built on a JSON intermediate layer, losslessly readable and operator-style editable), data-pipeline cleaning, transformation and format conversion, a JS execution sandbox `run_js` built on JSVM-API, and a **native in-device `shell`** — every command is a HarmonyOS native `.so` (mksh, toybox, libarchive, git, dropbear, node) forked and run by the IEC runtime, with no VM, no instruction translation and no restricted JIT permission; its working directory is the very same conversation workspace. It also ships **native CPython `run_python`** — the interpreter is compiled as a HarmonyOS `.so` and runs in-process, and `python3` inside the shell points at the same interpreter. 32 built-in skills (5 top-level Skill routes + 7 format branches) load domain knowledge on demand — PPT design rules, Doc JSON syntax, data-cleaning recipes. Office documents and PDFs are parsed entirely locally, consuming no multimodal quota.

The UI adapts between phone and desktop: wide screens (≥700vp) expand into a three-column layout (sidebar / conversation column / workspace detail column), narrow screens fall back to a single column plus a drawer. Workspace files can be previewed in place and shared in one tap; generations and edits carry line-level diffs; conversation history, configuration and read-aloud preferences all persist locally. The sidebar's "文件管理" (File Manager) entry gathers the existing workspaces by conversation history, letting you browse directory levels, preview text and images in-app, rename, export, delete or upload files; every change lands directly in that conversation's workspace. Architecturally the project is layered MVVM, all three protocols' SSE streams converge into one protocol-adapter layer, and every document generator has a dedicated offline verification environment (Node build + Python structural validation + tsc type checking).

Current app version: `7.3.0` · full change history in the [changelog](CHANGELOG.md)

## Capabilities

- **Two headline agent forms**: **Interactive Mode** is modelled on GPT's Intelligent UI — one sentence in, an operable interface out, zero tool calls by default, delivered in one turn, with sliders, toggles and dropdowns recomputing instantly; **Work Mode** is a device-side port of DeepSeek Harness — multi-turn tool loop + sandboxed workspace + long-horizon delivery (artifact cards with line-level diffs).
- **A native shell on the phone**: every `shell` command is a HarmonyOS native `.so` (mksh, toybox, libarchive, git, dropbear, node) forked and executed directly by the IEC runtime — **no VM, no JIT permission required** — so pipes, redirections, globbing, `sed`, `awk`, `find`, `tar`, `git` and `ssh` are genuine; a command takes 0.2–1.5 s with no cold boot. The working directory is the conversation workspace itself (`cat data/a.csv` and `read_file("data/a.csv")` are the same file).
- **Native CPython, no emulation**: `run_python` runs a real CPython 3.12 compiled as a HarmonyOS `.so` inside the app process (2–3 orders of magnitude faster than the earlier VM-based execution); numpy / pandas / scipy / matplotlib / Pillow / lxml / sympy / python-docx / python-pptx / reportlab all ship offline, and CJK charts work out of the box; `python3` in the shell is a separate process on the same bundled interpreter.
- **On-device Office output**: PPT / Word / Excel / SVG are produced by local generators on a JSON intermediate layer, and documents can be read back losslessly and edited operator-style; PDFs and Office files are parsed entirely locally, consuming no multimodal quota.
- **48 built-in tools**: file create/read/update/delete plus pattern-matched search, task lists, image viewing, web downloads, PDF parsing, Office read/write, data-pipeline cleaning / transformation / format conversion, the JSVM-API `run_js` code sandbox (no network, no filesystem access, runs on a background thread with a timeout guard), plus the `shell` / `run_python` execution layer described above.
- **Usage and cost**: a local per-request ledger aggregated by day into a 53-week heatmap; built-in DeepSeek peak/off-peak pricing and OpenCode allowance tracking, monthly budget, CSV export and clear. Aggregation is O(1) at response end and never runs on the streaming hot path.
- **AI-generated content marking**: chat/work answers, interactive UI cards, copied text, and exported Word / PowerPoint / Excel / SVG files carry an explicit "AI生成" (AI-generated) label. Office files store an AIGC custom property in `docProps/custom.xml` and SVG stores an `<metadata>` entry following the GB 45438-2025 Appendix E format. The app does not bundle or proxy an LLM; users configure their own model service.
- **Standalone settings pages**: grouped into Model / Capability / Sound / System — model config / advanced parameters / usage & cost; personal instructions / capability scheduling / local web search / multimodal parsing; read-aloud; terminal / tool catalogue / check for updates. Edits auto-save with debounce and are flushed before leaving the page or switching profiles.
- **Personal instructions**: Settings → "Capability" → "Personal instructions" keeps your long-term preferences (tone, formatting, terminology, working habits, and so on) in one place, so they do not have to be restated in every conversation. Each instruction takes an optional name (40 characters max) and a body (8000 characters max, Markdown supported); the "Render Markdown" button only switches the editor between raw text and a rendered preview, off by default, and what is saved is always your original text. Scope is multi-select — Interactive Mode, Work Mode and every chat engine; a new instruction defaults to Interactive Mode + Work Mode, at least one scope is required to save, and an existing instruction can be deleted after a confirmation. Once saved, the system prompts of the selected scopes get a section appended at the end titled "# 个性化指令（用户在设置中添加）"; each body is wrapped in a `<personal-instruction>` tag (with a `name` attribute when a name is set) and described as long-term user preferences rather than a new task, so the original prompt prefix stays byte-for-byte unchanged and only the tail grows — adjacent turns still hit the KV cache as long as the instructions stay unchanged. Instructions are stored locally only, never uploaded or cloud-synced; one instruction is capped at 8000 characters and the whole appended section at 16000 characters, beyond which entries are truncated in order and marked; instructions are not injected into internal requests such as subagents, title generation or context summarisation, and they never change the tool surface or permissions.
- **Three protocols**: OpenAI Completions (`/chat/completions`), OpenAI Responses (`/responses`) and Anthropic Messages (`/messages`), all supporting direct image upload; extended thinking and web search are controlled explicitly per protocol.
- **Built-in local web search**: shipped inside the app with no manual toggle; available in both Work Mode and chat mode, so search is not at the mercy of a server-side switch.
- **32 skills**: 5 top-level Skill routes + 7 format branches, loaded on demand when triggered; the PPT / Word / Excel skills use a "gate" discipline and generate a checkable self-report before delivery.
- **Native Markdown**: CommonMark and common GFM syntax, code highlighting, tables, task lists, inline and block LaTeX formulas, Mermaid diagrams, with automatic light/dark theming.
- **Attachments and sharing**: direct or pre-parsed image / document upload, 256px thumbnails, quick camera capture, export a Markdown answer to Word (including LaTeX → native OMML formulas), and receiving HarmonyOS system shares.
- **Voice**: CoreSpeechKit read-aloud (switchable system voices and speed, continues on the lock screen and in the background, draggable control bar) plus native voice input.
- **File Manager ("文件管理")**: open it from the sidebar to browse every conversation workspace's files by conversation; preview text (first 128 KB) and common images in-app with system preview / open-with fallbacks, rename, delete (with confirmation), export a file / folder / the whole workspace as ZIP, share, upload and create folders. Changes apply directly to the same workspace directory the historical conversation uses.
- **Adaptive UI**: three columns on wide screens, single column plus drawer on narrow screens; follows the system light/dark theme and keeps the status bar, navigation bar and Markdown styles in sync.

The complete feature inventory and implementation details are in [Features](docs/features.md).

## Quick start

### Requirements

- DevEco Studio 26.0.0 or a compatible version
- HarmonyOS SDK API 26 (`26.0.0`); the app runs on API 24 (`6.1.1`) and later
- A physical HarmonyOS phone (tablets and 2-in-1 devices work too — wide screens expand into the three-column layout)

### Build

Open the project in DevEco Studio, configure signing and run the `entry` module. Command-line equivalent:

```bash
hvigorw --mode module -p product=default -p module=entry@default -p buildMode=debug assembleHap
```

Build steps:

1. Clone or download the project.
2. Restore the large bundled library: `bash scripts/prepare-big-libs.sh` (the repo stores
   `libnode.so` as `libnode.so.xz`, ~23 MB, because GitHub rejects files over 100 MB;
   skip it if you already ran `build_node.sh`, an existing `.so` is never overwritten).
3. Open the **repository root** in DevEco Studio.
4. Install and select HarmonyOS SDK API 26.
5. Configure debug or release signing.
6. Connect a physical HarmonyOS device.
7. Run the `entry` module, or build the HAP with the command above.

### Shell tool (IEC native runtime) artifacts

The `shell` tool depends on bundled HarmonyOS native `.so` files (checked into the repo and shipped inside the HAP under `libs/arm64-v8a/`). The execution core itself is `libiec_server.so` (exec/tty service, loader, shim); the command → `.so` → entry table matches `IecRuntime.ets`'s `add(...)` calls one-for-one:

| Command | Bundled `.so` | Entry |
| --- | --- | --- |
| `sh` / `mksh` | `libmksh.so` | `main` |
| `toybox` and 70+ applets (`ls/cat/grep/sed/awk/find/xargs/…`) | `libtoybox.so` | `bsh_toybox_main` |
| `tar` / `bsdtar` | `libbsdtar.so` | `iec_bsdtar_main` |
| `unzip` | `libbsdunzip.so` | `iec_bsdunzip_main` |
| `cpio` / `bsdcpio` | `libbsdcpio.so` | `iec_bsdcpio_main` |
| `zip` | `libzipcmd.so` | `iec_zip_main` |
| `git` / `git-upload-pack` / `git-receive-pack` / `git-upload-archive` | `libgit.so` | `iec_git_main` |
| `git-remote-http` / `git-remote-https` | `libgit-remote-http.so` | `iec_git_remote_http_main` |
| `ssh` / `scp` / `ssh-keygen` / `dbclient` / `dropbearkey` / `dropbearconvert` / `dropbear` | `libdropbear.so` | `iec_dropbear_main` |
| `sftp` | `libsftpcmd.so` | `iec_sftp_main` |
| `jq` | `libjqcmd.so` | `iec_jq_main` |
| `curl` | `libcurlcmd.so` | `iec_curl_main` |
| `bc` | `libbccmd.so` | `iec_bc_main` |
| `nc` | `libnc.so` | `iec_nc_main` |
| `hexdump` / `hd` | `libhexdump.so` | `iec_hexdump_main` |
| `diff` (backend is the bundled git) | `libdiff.so` | `iec_diff_main` |
| `node` / `nodejs` | `libnode.so` | `iec_node_main` |
| `npm` | `libnode.so` | `iec_npm_main` |
| `npx` | `libnode.so` | `iec_npx_main` |
| `python3` / `python` | `libpycmd.so` + `libpython3.12.so` | `iec_python_main` |

`libnode.so` is node 22.19; npm's pure-JS tree lives in `rawfile/tools/npm.tar.gz` and is unpacked into the resource root on first launch. `python3` / `python` share `libpython3.12.so` with `run_python`, but run in a dedicated python-runner process (`libpycmd.so` is only a UDS client).

### First-time configuration

The settings page supports multiple API configurations; edits save automatically (no manual save button):

1. Protocol (`openai-completions` / `openai-responses` / `anthropic-messages`)
2. Base URL
3. API Key
4. Model
5. Optional parameters such as Temperature, Top P and max output tokens
6. Extra request parameters

Common compatible endpoints:

- DeepSeek Responses: `https://api.deepseek.com`
- DeepSeek Anthropic: `https://api.deepseek.com/anthropic`, or just `https://api.deepseek.com` (the app appends `/anthropic/v1/messages` automatically)
- Volcengine Ark Responses: `https://ark.cn-beijing.volces.com/api/v3`
- Anthropic Messages: `https://api.anthropic.com/v1`

Multimodal pre-parsing can be configured separately with its own model, endpoint and API Key.

### Verification

- **One-command local check (recommended)**: `bash scripts/check-all.sh` (`--fast` skips the slow/environment-dependent items, `--list` prints the 18-item list)
- **IEC hexdump property tests**: `bash third_party/bettersh/iec/tests/hexdump_fuzz/run.sh` (200 random inputs × `-C/-b/-c/-x/-d/-o` × `-n/-s/-v`, compared byte-for-byte with the system `hexdump`; wired into `check-all.sh`, SKIPs when no system `hexdump` is available)
- **IEC nc property tests**: `bash third_party/bettersh/iec/tests/nc_fuzz/run.sh` (10 MB round trip / half-close both ways / concurrency / port reuse / SIGTERM)
- **IEC diff property tests**: `bash third_party/bettersh/iec/tests/diff_fuzz/run.sh` (100 random file pairs compared byte-for-byte with `git diff --no-index`, plus options/paths/permissions/8 MB)
- **mksh 64-bit arithmetic regression**: `bash third_party/bettersh/iec/tests/mksh_arith/run.sh` (same source built as 64-bit vs 32-bit, cross-checked against Python big integers)
- **toybox parsing cross-check**: `bash third_party/bettersh/iec/tests/toybox_parse/run.sh` (host-built toybox output fed through the ArkTS parser rules; explicit commands must win)
- **CA bundle usability**: `bash third_party/bettersh/iec/tests/ca_bundle/run.sh` (121 roots, CMake/ArkTS wiring, real curl/python/git handshakes with an empty capath; SKIPs without network)
- **npm unpack host regression**: `bash third_party/bettersh/iec/tests/npm_unpack/run.sh` (2697 entries compared file-by-file with a bsdtar reference tree; truncated/read-only failure paths)
- Pure-logic regression (currently **760 tests**, all green): `cd test/guncat-harness && node setup.mjs && node test-core.mjs`
- Usage-ledger pure-logic regression: `cd test/usage-harness && npx -y -p typescript@5.5.4 tsc -p tsconfig.json && node out/test/usage-harness/usage-test.js` (wired into CI)
- Service-layer type check: `cd test/guncat-harness && node check-setup.mjs && npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json`
- PPT / Word / Excel offline verification environments: `test/pptx-harness`, `test/docx-harness`, `test/xlsx-harness`
- Real ArkTS compilation (requires DevEco locally): `powershell -ExecutionPolicy Bypass -File tools/build-check.ps1`

The last layer is not optional: ArkUI has a set of rules that **only the compiler knows** (no local variable declarations inside a `@Builder` method body, custom component property names must not collide with built-in property names, `@Prop` nulls need an explicit union type), and the Node-side harness only covers the pure TS in `common/**` and `service/**` — it never parses `.ets`.

The pure-logic / type checks, UI-copy guard, usage ledger, IEC static consistency, docs / licence checks and the three Office generator harnesses **run in CI** on every push and pull request (see the CI badge at the top); the third layer requires DevEco Studio locally, so please run it yourself before submitting.

## Documentation

| Document | Contents |
| --- | --- |
| [Features](docs/features.md) | The complete client feature set and engineering conventions |
| [Work Mode architecture & maintenance guide](docs/architecture/work-mode.md) | Agent Loop, the 48 tools, the PPT / Word generation pipelines, the skill system, the `run_js` sandbox, ArkTS constraints |
| [Shell tool: IEC native runtime](docs/architecture/iec-runtime.md) | Forking command `.so`s, the exec session API, workspace consistency, concurrency and lifecycle, build chain |
| [Interactive Mode architecture (Intelligent UI)](docs/architecture/interactive-mode.md) | The prompt fork, the `guncat-ui lang` contract, streaming into shape, the interaction loop, extension points |
| [Capability Scheduling prompt tiers](docs/prompts/interactive-tier-adaptation.md) | Layering, shared/adapted/Lite-only boundaries, per-tier adaptation notes, nine full prompt exports |
| [Project structure](docs/architecture/project-structure.md) | Directory layout, data flow, core components |
| [Usage guide](docs/guides/usage.md) | Step-by-step instructions per scenario |
| [FAQ](docs/guides/faq.md) | Troubleshooting and known behaviour |
| [Built-in agents](docs/reference/builtin-agents.md) | Agent inventory and differences |
| [Persistence and theming](docs/reference/persistence-and-theme.md) | Local storage, usage ledger and theme implementation |
| [Workspace and conversation data lifecycle](docs/architecture/workspace-lifecycle.md) | On-disk layout, cascade cleanup, launch sweep and four residue cases |
| [Device verification checklist (shell / IEC)](docs/guides/device-verification.md) | Install, self-test, per-command checks and troubleshooting |
| [Background keep-alive](docs/architecture/background-keepalive.md) | Transient / continuous task layering, flush points and system constraints |
| [Pre-release checklist](docs/architecture/release-checklist.md) | Fast gate, 24 Python runtime checks, size and version sync |
| [Changelog](CHANGELOG.md) | Every version change from 4.2.0 to 7.3.0 |
| [openui-lang spec](docs/reference/openui-lang-spec.md) | The upstream implementation-level spec `guncat-ui lang` is aligned with |
| [open-intelligent-ui spec](docs/reference/open-intelligent-ui-spec.md) | The upstream Generated-Answer UI spec Interactive Mode is aligned with |

> The deep-dive documents above and the changelog are currently written in Chinese only.

## Permissions & system capabilities

- `ohos.permission.INTERNET`: access to model APIs.
- `ohos.permission.MICROPHONE`: voice input.
- `ohos.permission.KEEP_BACKGROUND_RUNNING`: background audio for read-aloud, plus transient / continuous task keep-alive for AI replies and the Agent Loop (`audioPlayback` / `dataTransfer` / `taskKeeping`).
- Work Mode: all file reads and writes happen inside the app sandbox (`filesDir/workspaces/`), while file picking and saving go through system secure components (DocumentViewPicker) — **no new permissions were added**.
- Shell tool (IEC native runtime): every command is a bundled HarmonyOS native `.so`, forked and executed by the exec service — **no JIT / executable-memory restricted permission** is required; there is no VM and no listening port, networking uses the app's existing `INTERNET` permission, and commands can only see the current conversation workspace.
- Share Kit: receiving images and files shared from other apps.
- CoreSpeechKit: text-to-speech and speech recognition.
- AVSession Kit: background media session.
- ArkData Preferences: local configuration persistence; conversation history is stored in the sandbox file `filesDir/guncat_conversations.json` (main file + `.bak` + `.tmp`, recovered automatically on launch), and the usage ledger in `filesDir/guncat_usage.json`.

## Privacy

- API Keys and app configuration are stored in the app's local sandbox.
- Chat requests and attachments are only ever sent to the model service you configured.
- Content received through system share is never sent automatically — you have to tap send.
- Original attachments are not copied into app data as permanent files.
- Network requests use HTTPS; the actual data-handling policy is that of your configured model provider.

## FAQ

If something goes wrong, start with the [FAQ](docs/guides/faq.md): invalid API Key, file parsing failures, interrupted streaming, missing entries in the gallery share sheet, and the Interactive Mode interface not appearing / appearing only partially / numbers not changing when you adjust a parameter.

## Contributing

Issues and pull requests are welcome. For the dev environment, coding conventions (ArkTS hard constraints), how to run the three verification layers and the PR flow, see **[CONTRIBUTING.md](CONTRIBUTING.md)** (Chinese).

1. Fork the repository.
2. Create a feature branch.
3. Make your changes following ArkTS coding conventions.
4. Make sure the project passes type checking and the HAP build.
5. Open a pull request describing what changed and how you verified it.

## Notes

This version does not include the local TTS model approaches that were evaluated or trialled and ultimately withdrawn; this README only describes what is actually retained in the current code.

This project is licensed under the [Apache-2.0-NC License (Apache License 2.0 + NO CLAUDE exclusion)](LICENSE).
The license changed from Apache License 2.0 to Apache-2.0-NC in commit [`6e3b5c2`](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commit/6e3b5c28fec52a48da0926475865660111e620a3) (2026-12-21); `v7.3.0` and earlier versions remain licensed under Apache License 2.0.

**Third-party components**: the `shell` tool ships the IEC runtime (MIT, from [BetterSH](https://github.com/panedioic/iec)'s `iec`), mksh (MirOS), toybox (0BSD), libarchive (BSD-2-Clause), git (GPL-2.0), dropbear (MIT) and Node.js (MIT) as separate `.so` files. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [`LICENSES/`](LICENSES/).
