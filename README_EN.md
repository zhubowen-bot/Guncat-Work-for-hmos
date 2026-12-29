# Guncat Work

> [中文](README.md) | English

**A native AI workbench on your HarmonyOS phone** — built from scratch in ArkTS / ArkUI, not a client that forwards requests to a cloud runner. **A native `shell`** (mksh + toybox/libarchive/git/ssh/node as HarmonyOS `.so`, no VM, no JIT permission needed) and **native CPython 3.12** (compiled as a HarmonyOS `.so` and run in-process — numpy / pandas / scipy / matplotlib all offline) really run on the device; a Codex-style Agent Loop with **49 tools + 47 skills** closes the loop on-device; both headline forms — **Intelligent UI** (one sentence in, an operable interface out) and **Harness** (multi-turn tool loop + sandboxed workspace) — run on real hardware, producing PPT / Word / Excel / drawings on-device. **Available on HarmonyOS phones, not just HarmonyOS PCs.**

Current app version: `8.0.0` · full change history in the [changelog](CHANGELOG.md)

<!-- Demo slot (optional upgrade): a 30–60s real-device screen recording — enter work mode → generate a PPT from one sentence → expand the artifact card → switch to interactive mode and drag a slider to recompute. A moving GIF beats static screenshots. -->

![HarmonyOS](https://img.shields.io/badge/HarmonyOS-API%2026%20(26.0.0)-blue)
![version](https://img.shields.io/badge/version-8.0.0-blue)
![forms](https://img.shields.io/badge/Agent%20Forms-Intelligent%20UI%20%2B%20Harness-blueviolet)
![shell](https://img.shields.io/badge/shell-IEC%20native%20%C2%B7%20no%20VM-orange)
![python](https://img.shields.io/badge/CPython-3.12%20native-3776AB)
![tools](https://img.shields.io/badge/built--in%20tools-49-informational)
![skills](https://img.shields.io/badge/skills-47-informational)
[![license](https://img.shields.io/badge/license-Apache%202.0%20%2B%20NO%20CLAUDE-red)](LICENSE)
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
- 🧠 **On-device Agent Loop**: 49 built-in tools + 47 skills, multi-turn tool loop, parallel subagents, schedules / goals / session-log search, automatic project instructions and persistent context compaction / resume — long-horizon tasks finish on the phone and land in the sandboxed workspace.
- 📊 **On-device deliverables**: PPT / Word / Excel are produced by the bundled Office Studio — run a Python build script through `run_python` or `shell` to generate native, editable, design-grade files (PPT includes native animations, Morph and procedural motion assets) together with previews and QA reports; the legacy JSON intermediate layer remains readable/editable. PDFs and Office files are parsed entirely locally, **consuming no multimodal quota**.
- ✦ **Intelligent UI**: one sentence in, a draggable / clickable / instantly recomputing native interface out — charts, tables, metric cards, tab sets and form controls all rendered natively.

## Two headline agent forms, both running on-device

| Form | Modelled on | What it looks like in Guncat Work |
| --- | --- | --- |
| ✦ **Interactive Mode** | GPT's **Intelligent UI** | One sentence in, a **draggable, clickable, instantly re-computing** native interface out: charts / tables / metric cards / tab sets / form controls all rendered natively; zero tool calls by default, the whole interface delivered in a single turn |
| 🛠 **Work Mode** | **DeepSeek Harness** (dsh, a Codex-style Agent Loop) | Multi-turn tool loop + a per-conversation sandboxed workspace + 49 built-in tools; long-horizon tasks run autonomously and produce PPT / Word / Excel / SVG on-device, with the model selecting final deliverables for artifact cards that carry line-level diffs |

The two forms share the same Agent Loop and sandboxed workspace, and differ in the tool surface they receive: Work Mode gets all 49 built-in tools with a multi-turn tool loop and long-horizon delivery, while Interactive Mode defaults to zero tool calls and delivers an interface in a single turn. The app starts in Interactive Mode by default; the "Interactive Mode / Work Mode" pill in the empty state switches between them.

Both sit on the same on-device execution environment: `shell`, native CPython and the local Office generators, all running on the phone with no remote execution service.

Interactive Mode renders each answer as a native, operable interface — charts, tables, metric cards, tab sets and form controls — and control values can be sent back to the model to trigger a recomputation; Work Mode is a device-side port of the DeepSeek Harness (dsh) Agent Loop. Interactive Mode also offers Capability Scheduling in Settings → "Capability" → "Capability Scheduling", with nine prompt tiers (Lite, Efficiency, Expert, Classic, Paper Rewrite, Legal Research, Deep Research, Information Filtering, LLM Evaluation). See the [tier adaptation notes](docs/prompts/interactive-tier-adaptation.md) for how each tier adapts the delivery form and the [tier prompt exports](docs/prompts/interactive-tiers/README.md) for the full system prompts.

The research material on the upstream specs is in the repo too: [open-intelligent-ui spec](docs/reference/open-intelligent-ui-spec.md) · [openui-lang spec](docs/reference/openui-lang-spec.md).

## Capabilities

- **Two headline agent forms**: **Interactive Mode** is modelled on GPT's Intelligent UI — one sentence in, an operable interface out, zero tool calls by default, delivered in one turn, with sliders, toggles and dropdowns recomputing instantly; **Work Mode** is a device-side port of DeepSeek Harness — multi-turn tool loop + sandboxed workspace + long-horizon delivery (artifact cards with line-level diffs).
- **Context compaction and resume**: Work Mode and Interactive Mode compact automatically under the existing budget; while idle, typing `/` opens a Chinese-only command panel (no English command label is displayed), and selecting its compact entry fills `/compact` into the input for manual execution after the user sends it. The model window is projected from the status summary, retained original user requirements and later messages while the complete conversation history stays available for review. The checkpoint persists with the conversation and resumes after a restart or in the next task; an invalid checkpoint falls back safely to the full history.
- **A native shell on the phone**: every `shell` command is a HarmonyOS native `.so` (mksh, toybox, libarchive, git, dropbear, node) forked and executed directly by the IEC runtime — **no VM, no JIT permission required** — so pipes, redirections, globbing, `sed`, `awk`, `find`, `tar`, `git` and `ssh` are genuine; a command takes 0.2–1.5 s with no cold boot. The working directory is the conversation workspace itself (`cat data/a.csv` and `read_file("data/a.csv")` are the same file).
- **Native CPython, no emulation**: `run_python` runs a real CPython 3.12 compiled as a HarmonyOS `.so` inside the app process (2–3 orders of magnitude faster than the earlier VM-based execution); numpy / pandas / scipy / matplotlib / Pillow / lxml / sympy / python-docx / python-pptx / reportlab all ship offline, and CJK charts work out of the box; `python3` in the shell is a separate process on the same bundled interpreter.
- **On-device Office output**: Office Studio ships the `guncat_office` design engine, so the model can write a Python build script and produce high-end PPT / Word / Excel: free compositions and themes, native vector charts, covers / TOC fields / three-line tables / stat cards, KPI dashboards and auditable formulas, with per-page previews and QA reports. Word offers seven cover layouts with optional decoration, table colour and body typography controls, odd/even headers, text watermarks, and white-label output that removes engine attribution. PPT also supports native entrance / emphasis / exit animations, Morph transitions, autoplay and procedural motion GIFs; legacy JSON-layer tools remain for quick drafts and compatibility. See [Office Studio architecture](docs/architecture/office-studio.md).
- **49 built-in tools**: file create/read/update/delete plus pattern-matched search, task lists, image viewing, web downloads, PDF parsing, Office read/write, the legacy data pipeline and JSVM-API `run_js` compatibility paths, plus the native `shell` / `run_python` execution layer described above. The new `extract_skill_assets` tool releases a skill's bundled scripts/templates into `.skills/<id>/`, closing the loop of "read the guide → extract assets → run on-device" with `list_skills` / `load_skill`.
- **Usage and cost**: a local per-request ledger aggregated by day into a 53-week heatmap; built-in DeepSeek peak/off-peak pricing and OpenCode allowance tracking, monthly budget, CSV export and clear. Aggregation is O(1) at response end and never runs on the streaming hot path.
- **AI-generated content marking**: the switch on the Settings → System → "AI生成标识" subpage controls explicit and implicit marks in the UI, copied text and generated or exported files. The "AI生成标识" row itself only shows "已开启" (on) or "已关闭" (off); the switch is off by default, including after upgrades, and marks are written only after you turn it on. When on, chat/work answers, interactive UI cards, copied text and Word / PowerPoint / Excel / SVG files carry an explicit "AI生成" (AI-generated) label; Office files store an AIGC custom property in `docProps/custom.xml` and SVG stores an `<metadata>` entry following the GB 45438-2025 Appendix E format. When off, none of these are written. The app does not bundle or proxy an LLM; users configure their own model service.
- **Standalone settings pages**: grouped into Model / Capability / Sound / System. Storage under System shows the app's footprint and breakdown and lets you clear conversations, workspaces or cache by age or by selecting individual items. Automatic cleanup is off by default and retains workspace files unless explicitly enabled. Settings save automatically.
- **Personal instructions**: Settings → "Capability" → "Personal instructions" keeps your long-term preferences (tone, formatting, terminology, working habits, and so on) in one place, so they do not have to be restated in every conversation. Each instruction takes an optional name (40 characters max) and a body (8000 characters max, Markdown supported); the "Render Markdown" button only switches the editor between raw text and a rendered preview, off by default, and what is saved is always your original text. Scope is multi-select — Interactive Mode, Work Mode and every chat engine; a new instruction defaults to Interactive Mode + Work Mode, at least one scope is required to save, and an existing instruction can be deleted after a confirmation. Once saved, the system prompts of the selected scopes get a section appended at the end titled "# 个性化指令（用户在设置中添加）"; each body is wrapped in a `<personal-instruction>` tag (with a `name` attribute when a name is set) and described as long-term user preferences rather than a new task, so the original prompt prefix stays byte-for-byte unchanged and only the tail grows — adjacent turns still hit the KV cache as long as the instructions stay unchanged. Instructions are stored locally only, never uploaded or cloud-synced; one instruction is capped at 8000 characters and the whole appended section at 16000 characters, beyond which entries are truncated in order and marked; instructions are not injected into internal requests such as subagents, title generation or context summarisation, and they never change the tool surface or permissions.
- **Three protocols**: OpenAI Completions (`/chat/completions`), OpenAI Responses (`/responses`) and Anthropic Messages (`/messages`), all supporting direct image upload; on DeepSeek official endpoints images prefer the Files API (falling back to Base64) and support direct public image URLs; extended thinking and web search are controlled explicitly per protocol.
- **Built-in local web search**: shipped inside the app with no manual toggle; available in both Work Mode and chat mode, so search is not at the mercy of a server-side switch.
- **47 skills (Skills v2)**: flat Agent Skills grouped by domain and loaded on demand; each is a `SKILL.md` plus references and optional Python scripts/templates, with metadata as the single source of truth and a generated catalog. Beyond the four Office Studio skills, coverage includes data analysis / business review, self-contained HTML data reports, publication-grade scientific figures, financial analysis & valuation modeling, experimental statistics, PDF reading/operations/generation, paper quick reading with page-level provenance, review / rebuttal / reference audit, contract review, labor contracts, patent drafting, Chinese official documents, deep research, industry research, questionnaires, LLM evaluation, de-AI writing, long-form WeChat articles, multi-platform rewriting, marketing plans, social content, HTML & brand design systems, skill authoring, prompt engineering, code review, debugging, testing & performance, and security threat review. After `extract_skill_assets`, bundled scripts run via `shell` / `run_python`; scripts and checks are covered by offline regression tests.
- **Native Markdown**: CommonMark and common GFM syntax, code highlighting, tables, task lists, inline and block LaTeX formulas, Mermaid diagrams, with automatic light/dark theming.
- **Attachments and sharing**: direct or pre-parsed image / document upload, 256px thumbnails, quick camera capture, export a Markdown answer to Word (including LaTeX → native OMML formulas), and receiving PDF / Office / image / text / ordinary files through HarmonyOS system sharing or "Open with".
- **Voice**: CoreSpeechKit read-aloud (switchable system voices and speed, continues on the lock screen and in the background, draggable control bar) plus native voice input.
- **File Manager ("文件管理")**: open it from the sidebar to browse each conversation workspace's files by conversation; workspaces that are completely empty are hidden from the top-level list (empty subfolders inside a workspace remain visible); preview text (first 128 KB) and common images in-app with system preview / open-with fallbacks, rename, delete (with confirmation), export a file / folder / the whole workspace as ZIP, share, upload and create folders. Changes apply directly to the same workspace directory the historical conversation uses.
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

- **One-command local check (recommended)**: `bash scripts/check-all.sh` (`--fast` skips the slow/environment-dependent items, `--list` prints the 19-item list)
- **IEC hexdump property tests**: `bash third_party/bettersh/iec/tests/hexdump_fuzz/run.sh` (200 random inputs × `-C/-b/-c/-x/-d/-o` × `-n/-s/-v`, compared byte-for-byte with the system `hexdump`; wired into `check-all.sh`, SKIPs when no system `hexdump` is available)
- **IEC nc property tests**: `bash third_party/bettersh/iec/tests/nc_fuzz/run.sh` (10 MB round trip / half-close both ways / concurrency / port reuse / SIGTERM)
- **IEC diff property tests**: `bash third_party/bettersh/iec/tests/diff_fuzz/run.sh` (100 random file pairs compared byte-for-byte with `git diff --no-index`, plus options/paths/permissions/8 MB)
- **mksh 64-bit arithmetic regression**: `bash third_party/bettersh/iec/tests/mksh_arith/run.sh` (same source built as 64-bit vs 32-bit, cross-checked against Python big integers)
- **toybox parsing cross-check**: `bash third_party/bettersh/iec/tests/toybox_parse/run.sh` (host-built toybox output fed through the ArkTS parser rules; explicit commands must win)
- **CA bundle usability**: `bash third_party/bettersh/iec/tests/ca_bundle/run.sh` (121 roots, CMake/ArkTS wiring, real curl/python/git handshakes with an empty capath; SKIPs without network)
- **npm unpack host regression**: `bash third_party/bettersh/iec/tests/npm_unpack/run.sh` (2697 entries compared file-by-file with a bsdtar reference tree; truncated/read-only failure paths)
- Pure-logic regression (currently **974 tests**, all green): `cd test/guncat-harness && node setup.mjs && node test-core.mjs`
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
| [Work Mode architecture & maintenance guide](docs/architecture/work-mode.md) | Agent Loop, the 49 tools, the PPT / Word generation pipelines, the skill system, the `run_js` sandbox, ArkTS constraints |
| [Agent context compaction and persistence](docs/architecture/context-compaction.md) | Checkpoint model, model-window projection, automatic and manual compaction, safe fallback and the `/compact` command |
| [Office Studio architecture](docs/architecture/office-studio.md) | Bundled `guncat_office` design engine, native PPT animation / Morph / GIF, Word & Excel layout and previews, packaging and verification |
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
| [Changelog](CHANGELOG.md) | Every version change from 4.2.0 to 8.0.0 |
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

### Come One, Come All: Humans, Bots, and Automation Welcome

This repository welcomes external pull requests — from people, AI coding assistants, GitHub bots, CI bots, automation scripts, or a cron job that woke up in the middle of the night and opened a PR. All welcome.

The reason is simple: Guncat Work is itself a tool for agents to get work done on-device, and we have machines write code, run tests, and open PRs for us every day. Using automation while shutting automation out the door would be a bit schizophrenic. We believe the bar for a contribution should be "is the change right, was it verified, is it clearly explained" — not "is the contributor carbon-based or silicon-based".

So:

- You don't need to declare in the PR whether "I wrote this myself" or "my agent wrote this";
- A bot submitter is not downweighted or closed on sight;
- Automation is welcome. A good automated PR goes through the same CI and the same review as a human PR.
- The one hard requirement: run a local HAP build once before opening the PR (`powershell -ExecutionPolicy Bypass -File tools/build-check.ps1`). CI cannot replace this layer — only a local DevEco really compiles ArkTS. If you haven't run it, or your environment can't, say "not built / not verified" plainly in the PR; don't write "verified", and don't invent build results — honesty matters more than all-green.

In one line: code is judged by its results, not by where it came from.

### Why the NO CLAUDE Clause Exists

Open source is not a free buffet, and certainly not one-way charity. When we publish code and docs, we believe in the simplest social contract: knowledge comes from the commons, so it should return to the commons — to be run, audited, and improved.

**We have never opposed commercialization.** Take the code, build a business, make a profit — we don't mind, provided you respect the baseline of openness: let the technology genuinely serve the public and let more people keep building on your shoulders, rather than draining the commons' nutrients and locking the results inside a wall as exclusive private property.

That is why we attach the NO CLAUDE restriction to [LICENSE](LICENSE). It is not an emotional boycott or a judgment on whether a tool is good; it is an explicit rejection of an extraordinarily arrogant, double-standard, and hypocritical set of industry rules. Anthropic has shown with its own actions that it does not deserve the goodwill of the open-source community:

- **Wielding "compliance" as a club to enforce segregation.** Anthropic not only refuses service to mainland China, Hong Kong, and Macao; since September 2025 it has extended the ban worldwide to entities directly or indirectly more than 50% owned by companies from those regions. Since April 2026, some users have even been required to submit ID documents and selfies for humiliating identity verification. It has turned technology that should serve all humanity into a tool of geopolitical vigilantism.
- **Using "safety" as a fig leaf for monopoly.** On 18 December 2026, Anthropic announced that starting with the next-generation Claude Opus it would block public LLM pretraining research — including data, tokenizers, architecture, optimizers, and scaling — while exempting its own internal research models. How is that about safety? It is naked monopoly: "I can climb, but I'll kick away the ladder."
- **Feasting on the commons while welding the doors of give-back shut.** Its models grew up standing on all humanity's public web pages, code, and books — to squeeze out corpus, it even bought books, cut off their spines, scanned them, and destroyed them, and it had to reach a $1.5 billion settlement over the mass use of pirated books. It plunders public wisdom without limit on one hand, and keeps the community that contributed that wisdom at arm's length on the other.

Closed-source commerce is not the scary part; the scary part is this bloodsucking logic of "take everything, then shut everyone out." It runs directly counter to the open-source spirit of serving the public.

Therefore, on top of Apache 2.0, this repository draws a clear red line: **no rights of any kind are granted to Anthropic, its affiliates, or any Claude, Claude Code, crawler, training, or evaluation pipeline operated on their behalf, and no one may use Claude to process the code or docs of this repository.**

Open source is a two-way contract, not one-way alms. Whether you are an individual developer, a company, an automation script, or someone using any other AI tool or model — as long as you respect the baseline of openness and reciprocity and want technology to serve the wider public, you are always welcome here.

Maintainer pull requests from this repository are reviewed by AI after CI completes; when the AI review passes and CI is green, the PR is merged automatically. The bot reports CI and CodeQL results on each commit, and the AI keeps responding to new comments after a PR is merged or closed.

## Notes

This version does not include the local TTS model approaches that were evaluated or trialled and ultimately withdrawn; this README only describes what is actually retained in the current code.

This project is licensed under the [Apache License 2.0 with a NO CLAUDE exclusion](LICENSE).
The NO CLAUDE exclusion was added to the Apache License 2.0 terms in commit [`6e3b5c2`](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commit/6e3b5c28fec52a48da0926475865660111e620a3) (2026-12-21); `v7.3.0` and earlier versions remain licensed under Apache License 2.0.

**Third-party components**: the `shell` tool ships the IEC runtime (MIT, from [BetterSH](https://github.com/panedioic/iec)'s `iec`), mksh (MirOS), toybox (0BSD), libarchive (BSD-2-Clause), git (GPL-2.0), dropbear (MIT) and Node.js (MIT) as separate `.so` files. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [`LICENSES/`](LICENSES/).
