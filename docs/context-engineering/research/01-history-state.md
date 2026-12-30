# Codex History / Context / Working-Memory Subsystem — Engineering Research Report

Scope: `C:\Users\a1519\Documents\GitHub\codex\codex-rs` — `core/src/context_manager/*`, `core/src/state/session.rs`, `core/src/session/{mod.rs,compaction_replacement.rs,rollout_reconstruction.rs,async_compaction.rs}`, `core/src/compact*.rs`, `core/src/stream_events_utils.rs`, `core/src/compact_pending_input.rs`, `history/src/{lib.rs,compaction_checkpoint.rs,compaction_resume_metadata.rs}`, `thread-store/src/local/live_writer.rs`, `protocol/src/protocol.rs` (`TokenUsage*`). All references are `path:line` relative to `codex-rs/`. Line numbers refer to the working tree read on 2026-12-30.

This report is read-only research. No repo files were modified.

---

## 0. Mental model in one paragraph

Codex does **not** have one "history array". It has a `ContextManager` (`core/src/context_manager/history.rs:130`) whose model-visible `items: Arc<Vec<ResponseItemEnvelope>>` is only one of several coordinated pieces of state: an independent sampling/delivery-proof cursor, a set of version counters, a token-usage boundary pair, a compatibility `review_history`, a host-only `RetainedContext`, a rejected-media set, a reference context baseline, and a world-state baseline. Every mutation path (`record_item_with_metadata`, `replace_annotated`, `replace_compacted`, `drop_last_n_user_turns`, `remove_first_item`, `normalize_history`) has a precise contract about which of those are advanced, preserved, reset, or copied-on-write. Compaction installs a *replacement* `Vec<ResponseItemEnvelope>` (usually built off-lock, sometimes speculatively) into `items` under the session state lock after optimistic validation, then persists a `CompactedItem` that carries that replacement verbatim plus companion records (`WorldState`, `TurnContext`, `ThreadSettingsApplied`). Cold resume does not "replay everything"; it picks the newest usable compaction that is a complete reconstruction base, reverse-scans the suffix to reconstruct metadata/rollback/window, then forward-replays only the surviving suffix. This is the core pattern Guncat should copy conceptually, and it is also why naive "append a summary" compaction is insufficient.

---

## 1. Exact ownership and state fields

### 1.1 `ContextManager` fields (authoritative)

Defined at `core/src/context_manager/history.rs:130-181`:

| Field | Type | Meaning / ownership |
|---|---|---|
| `guardian_evidence_changes` | `LiveGuardianEvidenceChanges` (`Weak<GuardianReviewEvidence>`) | Notification edge only; clone resets the weak pointer so speculative clones stay silent (`history.rs:109-126`). |
| `context_ids` | `ThreadContextIds` | ID allocator for item IDs / windows, derived from rollout during reconstruction (`history.rs:132`, `rollout_reconstruction.rs:234`). |
| `sampling` | `SamplingProgress` | `{ last_sequence, sampled_through }`, the delivery-proof machine (`sampling.rs:7-10`). Not persisted directly; rebuilt from envelope metadata. |
| `restored_through_sequence` | `u64` (pub(crate)) | Inclusive sequence cutoff for calls that may still be running in a fork source; used only to suppress panic/synthetic-output decisions during normalization (`history.rs:134-135`, `normalize.rs:94-105`). Set on resume to `history.input_sequence()` (`session/mod.rs:2290`). |
| `items` | `Arc<Vec<ResponseItemEnvelope>>` | Model-visible history, oldest→newest, copy-on-write via `Arc::make_mut`. Snapshots share the vector (`history.rs:136-138`). |
| `review_history` | `Option<TranscriptHistory>` | Independent compatibility transcript for Guardian review when `GuardianContextMode != ThreadOwned`; has its own `generation` (`history.rs:139-141`). |
| `review_budgeting` | `ContextBudgeting` | Fixed vs Elastic recording policy; captured before recording so replay/legacy backup use same policy (`history.rs:141-142`). |
| `retained_context` | `Arc<RetainedContext>` | Host-owned facts independent of the model window: accepted user messages, verified answers, file audio, sender messages, ordering (`history.rs:143-144`). |
| `rejected_audio_file_ids` | `Arc<BTreeSet<String>>` | Provider-rejected immutable file IDs; retained history stays append-only, only request projections omit them (`history.rs:145-147`, `history.rs:1034-1042`). |
| `file_audio_durations` | `Arc<FileAudioDurations>` | Late duration lookups can change audio plan without advancing `history_version` (`history.rs:148`, `history.rs:1054-1059`). |
| `guardian_review_mode` | `GuardianContextMode` | `Legacy` / `ThreadOwned` / `Independent`; decides whether review uses parent window, backup, or checkpoint (`history.rs:149-150`, `history.rs:261-290`). |
| `guardian_include_additional_context` | `bool` | Policy for whether `additional_context_tool_output` items are review-visible (`history.rs:151`). |
| `retain_inherited_user_messages` | `bool` | Whether child/fork inherited user messages count as local authorization (`history.rs:152`). |
| `history_version` | `u64` | Bumped on every history rewrite: `replace_annotated`, `replace_compacted`, `extend_rejected_audio_file_ids`; **not** bumped by ordinary appends (`history.rs:153-154`, `history.rs:1028`, `history.rs:1146`, `history.rs:1189`). This is the compaction/async-compaction generation. |
| `reset_version` | `u64` (pub(crate)) | "Last destructive history replacement; ordinary input and compaction preserve it." Set to `history_version` only by `replace_annotated` (reset/rollback) and by `replace_compacted` when a Legacy checkpoint is promoted to ThreadOwned (`history.rs:155-157`, `history.rs:1147`, `history.rs:1189-1192`). `guardian_root_history_version` exposes it to invalidate root reviews (`session/guardian_checkpoint.rs:28-36`). |
| `user_message_revision` | `u64` | Monotonic user-input/reset revision, independent of compaction generation. Incremented on accepted user messages, `VerifiedAnswer`, `replace_annotated`, Legacy→ThreadOwned promotion, sender-authored user metadata (`history.rs:158-159`, `history.rs:546-547`, `history.rs:935`, `history.rs:1136`, `history.rs:1163`, `history_user_authorization.rs:246`). |
| `guardian_review_context_revision` | `u64` | Process-unique revision from a global `AtomicU64` (`history.rs:104-107`), so resumed roots cannot match a worker's cached assistant evidence (`history.rs:160-161`). Bumped on delivered assistant messages and rejected-audio changes (`history.rs:550-552`, `history.rs:1029`). |
| `token_info` | `Option<TokenUsageInfo>` | Last server/estimated context baseline + cumulative spend (`history.rs:162`). |
| `last_server_reported_usage_item_count` | `usize` | Index boundary: items at this index and later are *not* covered by the last usable server usage. Explicitly "not saved in rollouts" (`history.rs:163-165`). |
| `last_model_output_item_count` | `Option<usize>` | Index immediately after latest model-generated item, including failed responses (`history.rs:166-167`). Maintained on record, normalize, reset, and usage update. |
| `reference_context_item` | `Option<TurnContextItem>` | Baseline for settings diffing / full reinjection (`history.rs:168-177`). |
| `world_state_baseline` | `Option<WorldStateSnapshot>` | Comparison checkpoint for world-state diffs (`history.rs:178-180`). |

### 1.2 `SamplingProgress`

`core/src/context_manager/sampling.rs:7-10`:

```rust
pub(super) struct SamplingProgress {
    pub(super) last_sequence: u64,
    sampled_through: u64,
}
```

- `last_sequence` = highest `history_sequence` assigned/seen in this history. Exposed as `ContextManager::input_sequence()` (`history.rs:1065-1067`). It is the "append identity" cursor.
- `sampled_through` = highest input sequence known to have been included in a *regular inference request that recorded model output*. It is **not** advanced by appends, compactions, or compactor output.
- Both are reconstructed from envelope metadata, not stored in `ContextManager` directly. `sampling` is `Default` at construction (`history.rs:446`) and re-derived by `SamplingProgress::restore` on every `replace_annotated` (`history.rs:1131`).

### 1.3 `ResponseItemEnvelope` and `CodexHarnessMetadata`

`history/src/lib.rs:48-53` — `ResponseItemEnvelope { item: ResponseItem, metadata: Option<CodexHarnessMetadata> }`. Metadata is persisted separately from the model-visible `ResponseItem` (`history/src/lib.rs:46-47`).

Relevant metadata fields (`history/src/lib.rs:94-160`):

- `history_sequence: Option<u64>` — thread-local append sequence; compaction preserves identities of retained inputs (`history/src/lib.rs:97-100`).
- `sampled_through_sequence: Option<u64>` — "Highest input sequence included in a regular request that recorded model output. Compaction carries this checkpoint without advancing it. Never model-visible." (`history/src/lib.rs:101-104`).
- `user_input_order: Option<u64>` — acceptance/delivery order independent of queued input recording (`history/src/lib.rs:210-215`).
- `compaction_model_hash: Option<String>` — producer compatibility for an opaque checkpoint (`history/src/lib.rs:202-205`).
- `compaction_without_file_error_sources`, `compaction_output`, `inherited_user_message`, `retained_source`, `history_truncation_token_limit`, `tool_audio_budget_applied`, etc.

### 1.4 `SessionState`

`core/src/state/session.rs:75-129`. The history owner plus session-scoped companions:

- `history: ContextManager` (`:92`).
- `history_reset: CancellationToken` (`:99`) — cancelled when `replace_annotated_history` determines reviews must be invalidated (`:238-240`).
- `pending_recorded_mail_sequence: u64` (`:96`) — durable injected mail awaiting ordinary wake.
- `pending_audio_duration_ids: BTreeSet<String>` (`:98`).
- `pending_reports: Arc<PendingReports>` (`:93`) — retained across replacement by `Arc::make_mut(&mut pending_reports).retain(&items)` (`:232`).
- `latest_rate_limits`, `latest_token_usage_record` (`:100-101`), `previous_turn_settings` (`:106`), `last_started_turn_id` (`:110`), `turn_attribution` (`:113`), `restored_turn_routing` (`:115`).
- `auto_compact_window: AutoCompactWindow` (`:115`) — window number/ids/prefill; advanced during compaction (`session/mod.rs:5732`).
- `async_compaction: AsyncCompactionState` (`:117`) — speculative background compaction result.
- `last_sampling_cot_removed` (`:118`) — cleared by every history replacement (`:230`).
- `reasoning_effort_pin` (`:119`) — set to `UseFirstRequest` after compaction installation (`session/mod.rs:5733`).
- `next_turn_is_first`, `initial_settings_pending` (`:127-128`).

### 1.5 `HistoryReplacement`

`core/src/context_manager/history.rs:233-238`:

```rust
pub(crate) enum HistoryReplacement {
    Compaction { reviewer_compaction_hash: Option<String> },
    Reset,
}
```

This is the discriminant that decides version/reset/cancellation semantics in `SessionState::replace_annotated_history` (`state/session.rs:225-248`).

### 1.6 `CompactionPrefix` and installation modes

`core/src/session/mod.rs:541-566`:

```rust
pub(crate) struct CompactionPrefix {
    pub(crate) generation: u64,   // history_version at capture
    pub(crate) len: usize,        // prefix length at capture
    pub(crate) auth_owner: Option<AuthOwner>,
}
pub(crate) enum CompactedHistoryInstallation<'a> {
    AudioBudget { snapshot: &'a ContextManager, turn_context, started_item },
    Complete(CompactedHistoryMetadata, Option<(&CompactionTraceContext, &ContextManager)>),
    Prefix(PrefixCompactionInstallation<'a>),
}
```

- `AudioBudget` is an optimistic "same history, no append" replacement (`same_audio_input` check: `history.rs:1054-1059`).
- `Complete` trusts the caller-built replacement (local/remote compaction that already ran under a consistent snapshot).
- `Prefix` is the speculative async/remote path: the replacement was built from a captured prefix, so installation must re-validate `generation`, `len`, and `auth_owner` under the lock (`compaction_replacement.rs:48-63`).

---

## 2. Every history mutation/replacement primitive

### 2.1 Append / record paths

| Primitive | Location | Preconditions | Postconditions / invariants |
|---|---|---|---|
| `record_items` | `history.rs:795-801` | Items are `Deref<ResponseItem>`. | Delegates to `record_item_with_metadata` with `metadata=None`. |
| `record_annotated_items` | `history.rs:808-831` | Envelopes may be mutated to capture provenance. | Calls `sampling.record(envelope)` **before** append, applies truncation, records retained context, annotates `retained_source`; model output updates `last_model_output_item_count`; appends; notifies guardian evidence. |
| `prepare_item_sampling` | `history.rs:836-838` | Caller is about to attempt durable acceptance. | Reserves `history_sequence` before the fallible write; does not append. |
| `stage_realtime_input` | `history.rs:841-868` | Realtime input not yet accepted. | Captures retained provenance *without* copying/appending model history; restores `user_message_revision` and returns a staged `Arc<RetainedContext>`. |
| `record_sealed_realtime_input` | `history.rs:870-879` | Realtime seal succeeded. | Installs staged retained context then calls `replay_annotated_item`, so accepted input is appended only after durability. |
| `replay_annotated_item` | `history.rs:881-900` | Replaying persisted originals. | Avoids assigning new identities to known versions; restores source revision if captured source matches persisted `retained_source`; appends via `record_item_with_metadata`. |
| `record_item_with_metadata` | `history.rs:902-950` | `is_api_message` gate (`history.rs:1531-1554`). | Clone into envelope; `sampling.record`; truncate tool outputs unless `tool_audio_budget_applied`; update `review_history`; record sender user messages (bumps `user_message_revision`); record retained message (may bump revision); set `retained_source`; if model-generated, `last_model_output_item_count = items.len()+1`; push. |
| `record_retained_context*` | `history.rs:532-556` | Host fact event. | `Arc::make_mut(retained_context).record_and_capture`; `VerifiedAnswer` bumps `user_message_revision`, `DeliveredAssistantMessage` bumps `guardian_review_context_revision`. |
| `extend_rejected_audio_file_ids` | `history.rs:1016-1032` | New rejections. | Copy-on-write set; if changed, invalidates review projection, increments `history_version`, bumps `guardian_review_context_revision`, notifies evidence. Note: **does** bump history_version even though it is not an item rewrite. |
| `restore_rejected_audio_file_ids` | `history.rs:1039-1042` | Replay. | Replaces set without touching versions. |

`is_api_message` (`history.rs:1531-1554`) is the admission filter: system-role messages are dropped; `ConfigurationUpdate` only if `harness_authored_configuration`; `CompactionTrigger` and `Other` are never stored.

### 2.2 Replace / reset primitives

**`replace_annotated` — `history.rs:1130-1151`** (the canonical destructive replacement)

Preconditions: caller holds authoritative replacement items.
Postconditions, in order:
1. `sampling = SamplingProgress::restore(&mut items)` — reassign missing sequences and recover cursors from metadata.
2. `restored_through_sequence = min(restored_through_sequence, sampling.last_sequence)`.
3. `retained_context = Arc::new(retained_context.empty_with_same_limits())` — clears host facts but preserves retention policy.
4. `user_message_revision += 1`.
5. If `review_history` exists, reset it from non-guardian-context items.
6. `items = Arc::new(items)`.
7. `reset_last_usage_boundary()`.
8. `history_version += 1`; `reset_version = history_version`.
9. `world_state_baseline = None`.
10. Notify guardian evidence.

`replace` (test-only) wraps `replace_annotated` (`history.rs:1125-1128`).

**`replace_compacted` — `history.rs:1153-1194`** (compaction install into ContextManager)

Preconditions: caller has already validated replacement and holds state lock.
Postconditions:
- Computes `promoted = mode == Legacy && for_checkpoint(items, hash) == ThreadOwned`.
- If `promoted`: mode → ThreadOwned, `user_message_revision += 1`, and later `reset_version = history_version`.
- Clears `review_history` when ThreadOwned and no missing/legacy user messages; if mode is Legacy and no review history, builds a fresh `TranscriptHistory` from current annotated items **before** replacing `items`.
- `items = Arc::new(items)`.
- `reset_last_usage_boundary()`.
- `history_version += 1`; if promoted, `reset_version = history_version`.
- `world_state_baseline = None`; notify.
- Returns `promoted` (so caller can decide whether to cancel `history_reset`).

Note: **compaction does not reset `retained_context`**. It is preserved, which is why `CompactedItem` also snapshots `retained_context` for replay.

**`drop_last_n_user_turns` — `history.rs:1214-1321`** (rollback primitive)

Preconditions: `num_turns != 0`; snapshot cloned first.
Behavior:
- `num_turns == 0` → no-op.
- Finds `user_positions` using `is_instruction_turn_boundary` (`history.rs:1891-1912`), which excludes contextual user messages, summary messages, realtime session-end input, and includes inter-agent assistant instructions.
- If no instruction turns: still calls `replace_annotated(snapshot)` to preserve version semantics, but restores prior `retained_context` afterward (`history.rs:1222-1227`).
- `cut_idx` = first instruction turn if `n >= len`, else `positions[len-n]`.
- Truncates `review_history` before `snapshot[cut_idx]`.
- `trim_pre_turn_context_updates` walks backward removing contiguous contextual developer/user items immediately above the cut, never crossing `first_instruction_turn_idx`; if it removes a *mixed* initial-context developer bundle, clears `reference_context_item` (`history.rs:1478-1529`).
- Builds `retained_items = snapshot[..cut_idx]` with an acceptance-order filter: assistant messages and function calls whose `RetainedInputSource.acceptance_order() >= boundary` are removed (`history.rs:1247-1262`).
- If the cut is the first instruction turn, strips `ModelSwitchInstructions` and `PersistentModeState` fragments from the first turn's developer message (`history.rs:1263-1287`).
- Retained-context rollback: `RetainedContext::rollback(&removed_turns, first_removed_message_id, source)` or legacy `retain_answers(...)` (`history.rs:1299-1318`).
- Finally calls `replace_annotated(retained_items)`, then restores the separately-computed `retained_context` and `review_history` (`history.rs:1319-1321`). So rollback uses `replace_annotated` for version/sampling semantics but preserves host facts appropriately.

**`remove_first_item` — `history.rs:1110-1123`**

Used by compaction retry when context window is exceeded. Removes index 0, then `normalize::remove_corresponding_for` to remove its call/output counterpart, resets usage boundary, clears world-state baseline. Does **not** bump `history_version` (it is a prefix trim for a retried request, not a semantic history replacement).

**`normalize_history` — `history.rs:1444-1461`**

Called on prompt projection (`for_prompt_annotated`, `history.rs:960-971`), not on stored history unless caller persists the projection. Enforces:
1. every call has an output (`ensure_call_outputs_present`, `normalize.rs:93-162`);
2. every output has a call or named external event (`remove_orphan_outputs`, `normalize.rs:213-242`);
3. unsupported media stripped (`strip_unsupported_media`, `normalize.rs:272-315`);
4. `last_model_output_item_count` recomputed (`history.rs:1455-1459`).

`ensure_call_outputs_present` synthesizes `"aborted"` outputs with stable UUIDv5 IDs (`normalize.rs:22`, `normalize.rs:165-175`) so repeated prompt normalization preserves prompt-cache IDs. It panics (or logs for function/search) only when the call is not `may_be_unfinished`, i.e. not inherited and `history_sequence > restored_through_sequence` (`normalize.rs:94-105`).

### 2.3 Session-level replacement orchestrator

**`SessionState::replace_annotated_history` — `state/session.rs:225-248`**

```text
last_sampling_cot_removed = None
pending_reports.retain(&items)
invalidate_reviews = match replacement {
  Compaction { reviewer_compaction_hash } => history.replace_compacted(...),
  Reset => { turn_attribution=None; restored_turn_routing=None;
             pending_recorded_mail_sequence=0; history.replace_annotated(items); true }
}
if invalidate_reviews { take(history_reset).cancel() }
history.set_reference_context_item(reference_context_item)
auto_compact_window.clear_prefill()
```

Critical distinction: `Reset` always invalidates reviews; `Compaction` only does so if `replace_compacted` returns `promoted`.

**`Session::replace_compacted_history` — `session/mod.rs:5581-5779`** is the atomic install + persist sequence. Detailed in §5.

---

## 3. How `sampling` sequence and `sampled_through` prove delivery and pending input

### 3.1 Assignment

`SamplingProgress::record` (`sampling.rs:13-23`):

- Assigns `history_sequence = last_sequence + 1` if missing (strict add).
- `last_sequence = max(last_sequence, sequence)`.
- `sampled_through = max(sampled_through, metadata.sampled_through_sequence.unwrap_or_default())`.
- **Stamps the envelope's `sampled_through_sequence = Some(sampled_through)`** — every item carries the current delivery watermark as of the moment it was recorded.

This is why appending never acknowledges input: a newly recorded input gets its own `history_sequence` but inherits the old `sampled_through` watermark.

`SamplingProgress::restore` (`sampling.rs:25-41`):

- Recomputes `last_sequence` and `sampled_through` from all metadata.
- Sets `last_sequence = max(last_sequence, sampled_through)` (a sampled sequence must also be a known sequence).
- Assigns missing sequences to legacy inputs, explicitly "keep them pending until a normal request includes them; never guess from output order" (`sampling.rs:36-39`).

`SamplingProgress::checkpoint` (`sampling.rs:43-50`):

- Assigns missing sequences, then writes the current `sampled_through` watermark into the **first** item's metadata. Called immediately before `replace_annotated_history` during compaction (`session/mod.rs:5727`), so the replacement carries the delivery watermark forward in a stable position without advancing it.

`sampled_through(items)` (`sampling.rs:66-76`) returns the max `sampled_through_sequence` over all envelopes; this is the public proof oracle.

### 3.2 Where the watermark is produced

At sampling time, `StepContext.sampled_through_sequence = Some(history.input_sequence())` (`session/turn.rs:2259`). When a completed model response item is recorded, `record_completed_response_item_with_finalized_facts` attaches `CodexHarnessMetadata { sampled_through_sequence: Some(sequence), .. }` (`stream_events_utils.rs:99-106`). The sequence used is the request's pre-response `input_sequence` (`turn.rs:2256-2260`: `input_item_count = history.raw_items().len()` then `sampled_through_sequence: Some(history.input_sequence())`).

Therefore an input with `history_sequence = s` is proven delivered iff `s <= sampled_through(history)`, because a regular model response that was produced from a request containing sequence `s` carries `sampled_through_sequence >= s`.

### 3.3 Where the proof is consumed

1. **Pending mail / compaction ordering** — `compact_pending_input::pending_mail_sequence` (`compact_pending_input.rs:13-19`) finds the first `AgentMessage` whose `history_sequence > sampled_through(history)`. That message was never shown to the model in a normal request. `is_retained_pending_mail` (`compact_pending_input.rs:21-29`) then preserves it across compaction (bounded by `MAX_RETAINED_AGENT_MESSAGE_TOKENS = 10_000`). `insert_summary` (`compact_pending_input.rs:31-49`) places the compaction summary *before* the first pending-mail sequence, so the summary does not falsely acknowledge it.

2. **Audio retry / retention** — `compact_audio::AudioTrim::plan` computes `sampled = sampled_through(...)` and uses `required_for_turn(prompt[i], turn_start, sampled)` to decide which audio clips cannot be trimmed (`compact_audio.rs:227-239`); `compact_audio/retry.rs:143` considers a clip pending only if `sequence > sampled_through(items)`.

3. **Compaction checkpointing** — `session/mod.rs:5727` calls `state.history.checkpoint_sampling(&mut items)` before install, writing the watermark into the replacement's first item. Compaction never sets `sampled_through` from compactor output; the compactor's own output cannot prove delivery.

4. **Tests** — `sampling_checkpoint_excludes_input_appended_during_request` (`history_tests.rs:67-90`) proves exactly this: input appended after `request_sequence = history.input_sequence()` remains `> sampled_through` even after the response is recorded, because the response metadata carries the earlier request sequence.

### 3.4 `restored_through_sequence`

Distinct from `sampled_through`: it is a fork/resume safety cutoff. On resume `restored_through_sequence = history.input_sequence()` (`session/mod.rs:2290`). In `ensure_call_outputs_present`, calls with `history_sequence <= restored_through_sequence` (or inherited) are considered `may_be_unfinished`, so a missing output does not panic; it gets a synthetic aborted output (`normalize.rs:94-105`). `replace_annotated` clamps it down to `sampling.last_sequence` so it never exceeds the replacement's sequence space (`history.rs:1132-1134`).

---

## 4. Token accounting boundaries

### 4.1 The two counters

`last_server_reported_usage_item_count` and `last_model_output_item_count` live on `ContextManager` (`history.rs:163-167`), deliberately **not** persisted in rollouts.

- `last_model_output_item_count`: maintained on every appended model-generated item (`history.rs:945-947`, `is_model_generated_item` at `history.rs:1851-1871`). `is_model_generated_item` includes assistant messages, reasoning, function/custom/local-shell/web-search/image-generation calls, and both compaction item types; excludes outputs, configuration updates, triggers, agent messages.
- `last_server_reported_usage_item_count`: the prefix length covered by the last usable server usage. Set in `set_token_info_with_boundary` (`history.rs:706-713`).

### 4.2 `update_token_info` — boundary computation

`history.rs:1323-1349`:

```rust
let info = TokenUsageInfo::new_or_append(&self.token_info, usage, includes_reasoning, model_context_window);
let covered_item_count = self.last_model_output_item_count.unwrap_or(0).max(input_item_count);
self.set_token_info_with_boundary(Some(info), covered_item_count);
```

`input_item_count` is the request's input length, captured at `turn.rs:2256-2259` and passed through `TokenUsageContext::Sampling { includes_reasoning, input_item_count }` (`session/mod.rs:470-477`, `session/turn.rs:4009-4014`). This handles the "empty successful response" case: if the model emits nothing, `last_model_output_item_count` may point before the request's input, but `input_item_count` ensures the whole request prefix is considered covered.

### 4.3 `reset_last_usage_boundary` — after history changes

`history.rs:1352-1360`:

- Recomputes `last_model_output_item_count` from `items` (last model-generated index + 1).
- Sets `last_server_reported_usage_item_count = last_model_output_item_count.unwrap_or(items.len())`.

Called by `replace_annotated`, `replace_compacted`, `remove_first_item`, and `normalize_history`. Consequence: after a compaction/rollback, the token baseline is *not* trusted for the new history shape; it falls back to "everything up to the last model output is covered, estimate the rest".

### 4.4 `get_total_token_usage` — combining server count + estimates

`history.rs:1398-1420`:

```text
last_tokens = token_info.last_token_usage.total_tokens (or 0)
unreported = estimated_tokens_since_last_usage(...)
if token_info.last_usage_includes_reasoning == Some(true):
    total = last_tokens + unreported
else:
    total = last_tokens + get_non_last_reasoning_items_tokens() + unreported
```

`estimated_tokens_since_last_usage` (`history.rs:1422-1435`) estimates `items[last_server_reported_usage_item_count..]` via `estimate_response_item_model_visible_bytes` (4 bytes/token heuristic, `approx_tokens_from_byte_count_i64`).

`get_non_last_reasoning_items_tokens` (`history.rs:1363-1388`) adds encrypted reasoning tokens **only before the last instruction-turn boundary and only up to the usage boundary**, because:
- reasoning after the usage boundary is already in the tail estimate;
- if the server's last usage already includes retained reasoning (`last_usage_includes_reasoning == Some(true)`), adding it again would double count.

Reasoning estimator: `estimate_reasoning_length(encoded_len) = encoded_len * 3/4 - 650` (`history.rs:1556-1562`), converted via bytes→tokens. Plaintext reasoning (`encrypted_content: None`) is explicitly 0 (`history.rs:1718-1722`).

### 4.5 `TokenUsageInfo` semantics

`protocol/src/protocol.rs:2700-2762`:

- `new_or_append`: adds `last` to `total_token_usage`, sets `last_token_usage = last`, sets `last_usage_includes_reasoning = Some(includes_reasoning)`, updates context window if provided (`protocol.rs:2713-2733`).
- `SpendingOnly` path (`session/mod.rs:6663-6681`) adds provider usage to cumulative `total_token_usage` but **does not change the context baseline**: it clones `info`, sets `last_token_usage = reported`, `last_usage_includes_reasoning = None`, and writes it back. Note it deliberately returns a `token_info` to contributors whose `last_token_usage` is the spending amount, while the stored context count remains the previous baseline (`session/mod.rs:6677-6681`). Used for incomplete/failed responses (`record_incomplete_response_usage`, `session/mod.rs:6491-6517`) and retry attempts (`turn.rs:4007-4009`: `retry_prompt.is_some()` → `SpendingOnly`).
- `recompute_token_usage` (`session/mod.rs:6712-6758`) locally estimates full history, sets `last_token_usage.total_tokens = estimate`, `last_usage_includes_reasoning = Some(true)`, and installs boundary = `history.raw_items().len()`. Called after every successful compaction install (`compact.rs:494-495`, `compact_audio.rs:314`, `compact_remote_v2_installation.rs:332`).
- `fill_to_context_window` (`protocol.rs:2737-2751`) is used by `set_token_usage_full` for forced full-window display.

### 4.6 Tests that pin the boundaries

- `total_token_usage_includes_all_items_since_last_usage` (`history_tests.rs:1511-1585`): proves (a) tail items are estimated after usage, (b) an empty successful response covers `input_item_count`, (c) failed-response spending does not cover retained output, (d) local output after the last model item is excluded from server coverage but subsequent tool output is estimated.
- `total_token_usage_respects_saved_reasoning_accounting` (`history_tests.rs:1212-1236`): `None` legacy and `Some(false)` → 125 (adds reasoning), `Some(true)` → 100.
- `non_last_reasoning_tokens_ignore_entries_after_last_user` (`history_tests.rs:1189-1211`): exact arithmetic of the encrypted reasoning estimate.
- `items_since_last_usage_*` (`history_tests.rs:1238-1279`): boundary slicing.

---

## 5. Compaction installation, rollback, atomicity

### 5.1 Local/Complete path

`compact::run_compact_task_inner_impl` builds `new_history` off the current history snapshot:

1. `history_snapshot = sess.clone_history().await` (`compact.rs:413`).
2. Build summary replacement from that snapshot (`compact.rs:424`).
3. Pending mail handling: `pending_mail_sequence(history.annotated_items())`; if pending, pop summary, remove retained pending mail from `new_history`, extend with original pending mail, sort by `history_sequence`, truncate, and `insert_summary` before it (`compact.rs:435-464`).
4. `world_state.render_full_with_host_roster`, `assemble_initial_context`, split prefix/context, `assemble_compaction_history` (`compact.rs:466-476`).
5. `sess.advance_auto_compact_window()` **before** install (`compact.rs:467`) to get new window metadata.
6. `sess.replace_compacted_history(...)` with `CompactedHistoryMetadata` (`compact.rs:478-492`).
7. `sess.recompute_token_usage(...)` after install (`compact.rs:494-495`).
8. Emit `TurnItemCompleted` (`compact.rs:497`).

### 5.2 `replace_compacted_history` atomicity contract

`session/mod.rs:5581-5779`:

**Phase A — pre-lock preparation (no state mutation):**
- Extracts `compaction_model_hash` and trace input.
- If a compaction model hash exists, stamps `compaction_model_hash` onto the newest `Compaction`/`ContextCompaction` envelope in `items` (`session/mod.rs:5595-5607`).
- Acquires `thread_settings::acquire_persistence_lock(self).await` (`:5610`) — this is the cross-cutting ordering barrier: it waits for accepted updates to persist and prevents later settings updates from overtaking the checkpoint write.
- Captures realtime `observation_clock_floor_ms` (`:5611-5614`).

**Phase B — under `state = self.state.lock().await` (single atomic section):**
- Builds a `CompactedHistoryReplacement` depending on installation mode (`:5624-5671`):
  - `AudioBudget`: rejects unless `state.history.same_audio_input(snapshot)` — compares `history_version`, `Arc::ptr_eq(items)`, and `Arc::ptr_eq(file_audio_durations)` (`history.rs:1054-1059`). This is the optimistic concurrency check for audio-only edits.
  - `Complete`: retains input context from previous world-state baseline into the supplied baseline (`:5649-5658`).
  - `Prefix`: `assemble_replacement` validates `history_version == prefix.generation`, `len >= prefix.len`, `auth_owner` match; validates window-prefix sections haven't changed meaning; reuses previous world-state baseline; appends suffix with reasoning stripped and optional framing; advances window; returns `None` on any mismatch (`:5660-5669`, `compaction_replacement.rs:48-131`).
- Assigns missing response item IDs and prefix IDs to fresh context items (`session/mod.rs:5679-5693`).
- For `Complete`, preserves goal-update messages accepted after the compaction input snapshot (`session/mod.rs:5695-5713`).
- `state.history.checkpoint_sampling(&mut items)` (`:5727`).
- `state.history.extend_rejected_audio_file_ids(...)` (`:5729`).
- `state.replace_annotated_history(items, Some(reference_context_item.clone()), HistoryReplacement::Compaction { reviewer_compaction_hash })` (`:5730-5732`).
- `state.reasoning_effort_pin = UseFirstRequest` (`:5733`).
- `state.history.set_world_state_baseline(world_state_baseline.clone())` (`:5734-5735`).
- Builds `CompactedItem` using the **replacement captured under the lock** (`:5741-5752`), including `replacement_history: Some(replacement_history)` (a clone of `items` before move), `guardian_history`, `retained_context`, `mcp_resource_origins`, window ids, `compaction_response_id`, `latest_token_usage_record`, `resume_metadata`.
- Returns `(compacted_item, world_state_baseline, started_item)`.

**Phase C — after lock release (durability + announcements):**
- Trace `record_local_install` (`:5756-5763`).
- Emit `TurnItemStarted` if the prefix install deferred start (`:5765-5768`).
- Persist a **single rollout append** containing `[Compacted, WorldState(full), TurnContext, EventMsg(ThreadSettingsApplied)]` (`:5770-5775`).
- Queue `SessionStartSource::Compact` (`:5776-5778`).
- Return `true`.

Atomicity properties:
- The in-memory replacement and the `CompactedItem` payload are derived from the same `items` vector under one lock, so live history and the persisted checkpoint cannot diverge (the comment at `compact.rs:81-83` states this invariant explicitly).
- The rollout append is one batch; `persist_rollout_items` returns false only if `live_thread.append_items` errors, and the caller has already committed in-memory state (`:5774`, `session/mod.rs:6162-6181`). So this is "memory first, durable append best-effort" — crash between memory install and append yields old rollout, which is recoverable by replay because the old history is still a valid prefix. The new in-memory state is lost, not corrupted.
- `replace_compacted_history` returns `false` on stale prefix/audio snapshot **before** any mutation (`compaction_replacement.rs:50-63`, `session/mod.rs:5627-5629`, `5664-5668`). `compact_remote_v2_installation_tests.rs:78-205` proves `Skip` leaves history, window, and world state unchanged, while `Foreground` falls back to a fresh request.

### 5.3 Rollback

Rollback is a rollout event (`EventMsg::ThreadRolledBack { num_turns }`) processed in two places:

- **Live**: `history.drop_last_n_user_turns(num_turns)` (called from the session rollback path; replay uses the same primitive at `rollout_reconstruction.rs:643-647`).
- **Replay**: reverse scan accumulates `pending_rollback_turns` (`rollout_reconstruction.rs:373-378`) and `finalize_active_segment` skips the next N user-turn segments (`rollout_reconstruction.rs:135-143`); forward replay also calls `drop_last_n_user_turns` on the rebuilt history (`rollout_reconstruction.rs:643-647`).

`drop_last_n_user_turns` is built on `replace_annotated`, so rollback bumps `history_version`, sets `reset_version`, increments `user_message_revision`, resets the usage boundary, clears the world-state baseline, and cancels Guardian reviews via `history_reset`.

### 5.4 Async/remote prefix compaction

`async_compaction.rs`:
- `maybe_start` captures `CompactionAttempt { history_version, model_slug, compaction_hash, auth_owner }` under the state lock and clones `ContextManager` (COW) as the background input (`async_compaction.rs:87-124`).
- `take_ready` only returns a candidate if `candidate.prefix.generation == state.history.history_version()` (`async_compaction.rs:181`).
- `wait_for_pending` rejects if attempt `history_version`, model slug, comp hash, or auth owner differ (`async_compaction.rs:195-210`).
- `PrefixCompactionInstallation::assemble_replacement` re-validates under the install lock (`compaction_replacement.rs:48-63`).
- `compaction_replay_tests.rs:93-131` proves audio checkpoint rejects a concurrent append even when `history_version` is unchanged (append does not bump version!): it uses `same_audio_input`, which compares `Arc::ptr_eq(items)`, and also rejects a COW-touched `file_audio_durations` that did not change content. This is a critical subtlety: **ordinary append does not bump `history_version`**, so generation alone is insufficient for audio-trim install; pointer identity is required.

---

## 6. Rollout persistence, replay, crash consistency

### 6.1 Persisted records

`RolloutItem` (`history/src/lib.rs:461-488`) includes `SessionMeta`, `DynamicToolsUpdated`, `ResponseItem(envelope)`, `InterAgentCommunication`, `Compacted(Box<CompactedItem>)`, `TurnContext`, `TokenUsageRecord`, `WorldState`, `SecurityRiskScore`, `RetainedContext(event)`, `EventMsg { event, metadata }`, `RealtimeItem`.

`CompactedItem` (`history/src/lib.rs:632-649`):

```rust
pub struct CompactedItem {
    pub message: String,
    pub replacement_history: Option<Vec<ResponseItemEnvelope>>,
    pub guardian_history: Option<GuardianHistoryCheckpoint>,
    pub retained_context: Option<RetainedContext>,
    pub mcp_resource_origins: Option<McpResourceOriginCheckpoint>,
    pub window_number: Option<u64>,
    pub first_window_id: Option<ContextWindowId>,
    pub previous_window_id: Option<ContextWindowId>,
    pub window_id: Option<ContextWindowId>,
    pub compaction_response_id: Option<String>,
    pub latest_token_usage_record: Option<TokenUsageRecord>,
    pub resume_metadata: Option<CompactionResumeMetadata>,
}
```

`replacement_history` is the exact live replacement (cloned under the lock at `session/mod.rs:5728`), so replay can install it verbatim rather than re-running compaction. `CompactionResumeMetadata` (`history/src/compaction_resume_metadata.rs:12-39`) carries `next_item_ordinal`, `rejected_audio_file_ids`, `spawn_environment_grant`, `dynamic_tools`, `observation_clock_floor_ms`, `multi_agent_version`, `last_started_turn_id`, `turn_attribution`, `previous_turn_settings`. Its presence distinguishes the new resume contract from legacy checkpoints.

Persistence call: `persist_rollout_items` → `append_rollout_items` → `LiveThread::append_items` (`session/mod.rs:6162-6181`, `thread-store/src/live_thread.rs:302`, `thread-store/src/local/live_writer.rs:198-207`). `append_rollout_items` logs and returns `false` on error; a write may reach history even if flush later fails (`dynamic_tools_write_pending` comment at `state/session.rs:88-89`). The writer uses per-thread live writer locks and `write_and_project` (`live_writer.rs:198-207`, `254-300`), so appends are serialized per thread.

### 6.2 `CompactionCheckpoint` selection

`history/src/compaction_checkpoint.rs`:

- `latest(items)` scans from the end and returns the newest `Compaction`/`ContextCompaction` **even if malformed/unusable**, so consumers cannot silently fall back to an older grant (`compaction_checkpoint.rs:14-25`, module doc at `:1-3`).
- `is_usable` requires `id: Some(_)` and non-empty `encrypted_content` (for `ContextCompaction`, `encrypted_content: Some(non-empty)`) (`:32-43`).
- `is_compatible_with(reviewer_hash)` requires producer hash and reviewer hash both present, non-empty, equal (`:45-49`).
- Test `latest_checkpoint_keeps_its_own_producer_even_when_unusable` (`compaction_checkpoint_tests.rs:8-51`) proves the newest checkpoint's producer is kept even when `is_usable()` is false; an old usable checkpoint is only selected if it is actually the newest.

### 6.3 Reconstruction algorithm

Entry: `Session::reconstruct_history_from_rollout` (`rollout_reconstruction.rs:191-224`) → `ContextManager::reconstruct_rollout` (`rollout_reconstruction.rs:226-724`).

**Step 1 — ID allocator.** `context_ids_from_rollout(rollout_items)` (`rollout_reconstruction.rs:234`). Replay may mint temporary revisions, so it uses an independent allocator.

**Step 2 — Durable rejection facts.** Scan all rollout items and union `Compacted.resume_metadata.rejected_audio_file_ids` and `EventMsg.metadata.rejected_audio_file_ids` (`rollout_reconstruction.rs:244-261`). File IDs are immutable, so retaining after rollback is conservative.

**Step 3 — Window seed.** If any legacy compaction lacks `window_number`, ignore session-meta window; otherwise use `SessionMeta.context_window` (`rollout_reconstruction.rs:262-275`).

**Step 4 — Select replay base.** `select_input_compaction` (`rollout_reconstruction.rs:64-92`):
- Only the **newest** compaction can bound replay. If it lacks `replacement_history`, `window_number`, or (unless paginated) `resume_metadata`, return `None` → replay everything. An older compaction cannot substitute because the newer one may have changed history/window state.
- `ReplayCheckpoint { compacted, suffix }` where `suffix = rollout_items[index+1..]`.

`replay_items = suffix`, `resume_metadata = selected.compacted.resume_metadata`, `history_checkpoint = selected`, `window = reconstructed_window_from_compaction` (`rollout_reconstruction.rs:277-282`).

**Step 5 — Reverse scan for metadata/rollback/window** (`rollout_reconstruction.rs:284-548`):
- Collect `started_turn_ids` from `TurnStarted` events to associate segments.
- `last_started_turn_id` from newest `TurnStarted` or resume metadata (`:307-318`).
- `checkpoint_turn_id` from resume metadata (`:320-328`).
- `pending_rollback_turns` accumulates `ThreadRolledBack.num_turns` while scanning backward (`:373-378`).
- `ActiveReplaySegment` tracks `turn_id`, `turn_completed`, `counts_as_user_turn`, `previous_turn_settings`, `reference_context_item` (`NeverSet | Cleared | Latest`), `turn_attribution`, `world_state_replay`, `history_checkpoint`, `window`.
- On `Compacted`: push to world-state replay, set window if none, mark `reference_context_item = Cleared` if never set, and record the newest replacement-history checkpoint in this segment (`:344-370`).
- On `TurnStarted`: finalize the active segment; `finalize_active_segment` (`:126-188`) drops it if `pending_rollback_turns > 0` (decrementing only for user-turn segments), otherwise merges world-state replay, selects the first surviving `history_checkpoint`, window, previous settings, reference context, and attribution.
- On `ResponseItem`: `counts_as_user_turn |= is_instruction_turn_boundary` (`:509-513`).
- On `UserMessage` event: `counts_as_user_turn = true` (`:402-408`).
- `TurnComplete` with mismatched turn id → `late_completed_turn_ids` (`:380-399`); `TurnAborted` handling (`:410-430`).
- `TurnContext` sets `previous_turn_settings` and `Latest` reference context if compatible (`:439-470`).

**Step 6 — Build model-visible history** (`:553-576`):
- If `history_checkpoint` has `replacement_history`, `history.replace_annotated(items.clone())`, then `restore_review_context(retained_context, guardian_history, None)`.
- `rollout_suffix = history_checkpoint.suffix` (or all items if none).
- Forward replay (`:589-665`):
  - `RealtimeItem` → `realtime_carryover_input`, deduped via `saved_tails`.
  - `RetainedContext(event)` → `record_retained_context`.
  - `ResponseItem` → `replay_annotated_item` (preserves sequences/IDs).
  - `InterAgentCommunication` → `to_model_input_item` + `record_items`.
  - `Compacted` with `replacement_history: None` (legacy): `saw_legacy_compaction_without_replacement_history = true`; rebuild via `compact::build_compacted_history(&history, &compacted.message)`, then restore retained context (`:621-641`).
  - `ThreadRolledBack` → `drop_last_n_user_turns(num_turns)` (`:643-647`).

**Step 7 — Reference context / world state** (`:667-702`):
- `reference_context_item` becomes `None` if `NeverSet` or `Cleared`; legacy compaction without replacement history forces `None` (`:667-679`).
- World-state replay is reversed to chronological order and applied: `Compacted` → baseline `None`; `WorldState(full)` → replace; `WorldState(patch)` → merge patch; a patch without a full snapshot is logged and ignored (`:681-702`).

**Step 8 — Window fallback** (`:698-708`): `window.or(initial_window).unwrap_or(ReconstructedWindow { number: count(Compacted), ... })`.

**Step 9 — Return `RolloutReconstruction`** with `history`, `retained_context`, `guardian_history`, `last_started_turn_id`, `previous_turn_settings`, `reference_context_item`, `turn_attribution`, `world_state_baseline`, `window_number/ids`, `rejected_audio_file_ids` (`:709-723`).

### 6.4 Applying reconstruction to live state

`Session::apply_rollout_reconstruction` (`session/mod.rs:2208-2296`):
- Restores realtime observation clock/handoffs.
- Prepares inline images (in-memory only; replay does not mutate saved history), audio, file durations (`:2239-2264`).
- Resolves reviewer compaction hash if latest checkpoint usable and guardian reuses parent compaction (`:2265-2278`).
- Under state lock: `replace_annotated_history(history, reference_context_item, HistoryReplacement::Reset)`, then `restored_through_sequence = history.input_sequence()`, restore rejected audio, `restore_review_context(...)`, set `last_started_turn_id`, `turn_attribution`, `restored_turn_routing`, pending reports (`:2280-2320+`).

This is a `Reset`, so it bumps `history_version`, `reset_version`, `user_message_revision` and cancels reviews — appropriate for cold resume.

Token UI seeding: `last_token_info_from_rollout` scans reverse for `EventMsg::TokenCount` (`session/mod.rs:2361-2369`), and `last_token_usage_record_from_rollout` returns the newest `TokenUsageRecord` or falls back to `Compacted.latest_token_usage_record` (`session/mod.rs:2371-2383`). This is why `latest_token_usage_record` is snapshotted into the checkpoint: it bounds the scan.

### 6.5 Crash consistency properties

- **Append-only rollout + idempotent replay.** `replay_annotated_item` avoids reassigning identities; `SamplingProgress::restore` re-derives cursors; `CompactionCheckpoint::latest` makes the newest checkpoint authoritative even if malformed.
- **Compaction is a single batch append.** `replace_compacted_history` persists `[Compacted, WorldState, TurnContext, ThreadSettingsApplied]` in one `append_items` call (`session/mod.rs:5770-5775`), so a partially written checkpoint can be detected: `select_input_compaction` requires `replacement_history`, `window_number`, and (for non-paginated) `resume_metadata`; otherwise it replays from the beginning rather than trusting a partial checkpoint (`rollout_reconstruction.rs:82-90`).
- **Companion records can be missing.** `CompactionResumeMetadata` exists precisely because "resume metadata for values not represented by companion rollout records" (`history/src/lib.rs:647-649`). `select_input_compaction` allows paginated histories to use a checkpoint even without `resume_metadata` because pagination guarantees companion records (`rollout_reconstruction.rs:76-84`). Test `paginated_compaction_does_not_restore_missing_companions_from_older_history` (`rollout_reconstruction_tests.rs:1340-1374`).
- **Rollback is durable as events, not rewrites.** The rollout is never rewritten; rollback markers are applied during replay (`rollout_reconstruction.rs:373-378`, `:643-647`) and live via `drop_last_n_user_turns`. This gives crash consistency: a rollback event is atomic as a single appended record.
- **Stale compaction outputs are discarded.** `async_compaction` uses generation/model/auth checks (`async_compaction.rs:181,196-210`), and `PrefixCompactionInstallation` revalidates under the install lock (`compaction_replacement.rs:48-63`). `compaction_replay_tests.rs:93-131` proves concurrent append rejection.
- **Flush uncertainty is handled explicitly.** `seal_realtime_records` comments: "An uncertain flush keeps ownership of the already queued model-facing seal. Retrying confirms that batch instead of appending it again." (`thread-store/src/local/live_writer.rs:250-252`).

---

## 7. Failure / edge cases and how tests prove them

### 7.1 Delivery-proof edge cases

| Case | Mechanism | Test |
|---|---|---|
| Input appended while request in flight | `sampled_through` only advances from recorded model output metadata | `sampling_checkpoint_excludes_input_appended_during_request` (`history_tests.rs:67-90`) |
| Legacy inputs with no sequence | `restore` assigns distinct sequences and leaves them pending | `SamplingProgress::restore` doc (`sampling.rs:36-39`); `reconstruct_history_uses_replacement_history_verbatim` asserts sequences assigned `1..n`, `sampled_through=0` (`compaction_replay_tests.rs:233-276`) |
| Pending agent mail must survive compaction and not be "acknowledged" by summary | `pending_mail_sequence` + `insert_summary` before pending sequence | `compact_pending_input.rs:13-49`; `active_context_stays_between_repeated_user_ids_and_before_pending_mail` (`compact_remote_v2.rs:1100-1156`) |
| Compaction must not advance delivery watermark | `checkpoint_sampling` copies current watermark to first replacement item | `sampling.rs:43-50`, `session/mod.rs:5727` |

### 7.2 Token-accounting edge cases

| Case | Mechanism | Test |
|---|---|---|
| Empty successful response covers input | `covered = max(last_model_output_item_count, input_item_count)` | `total_token_usage_includes_all_items_since_last_usage` (`history_tests.rs:1531-1545`) |
| Failed/incomplete response reports spend but does not cover retained output | `SpendingOnly` updates `total_token_usage` only; boundary unchanged | `total_token_usage_includes_all_items_since_last_usage` (`history_tests.rs:1547-1562`), `record_incomplete_response_usage` (`session/mod.rs:6491-6517`) |
| Retried request should not move context baseline | `retry_prompt.is_some()` → `SpendingOnly` | `turn.rs:4007-4015` |
| Reasoning double-count | `last_usage_includes_reasoning` tri-state + `get_non_last_reasoning_items_tokens` bounded by last instruction boundary and usage boundary | `total_token_usage_respects_saved_reasoning_accounting` (`history_tests.rs:1212-1236`), `non_last_reasoning_tokens_ignore_entries_after_last_user` (`history_tests.rs:1189-1211`) |
| Local output after final model item not covered | `last_server_reported_usage_item_count` stays before it | `total_token_usage_includes_all_items_since_last_usage` (`history_tests.rs:1563-1584`) |
| Compaction recomputes baseline | `recompute_token_usage` sets boundary = all items and `includes_reasoning=true` | `session/mod.rs:6712-6758` |

### 7.3 Replacement/rollback edge cases

| Case | Mechanism | Test |
|---|---|---|
| Rollback with no instruction turns | `replace_annotated` called anyway; retained context restored | `drop_last_n_user_turns` (`history.rs:1222-1227`) |
| Rollback exceeds user turns | Cut at first instruction turn, preserving pre-turn prefix | `reconstruct_history_rollback_clears_history_and_metadata_when_exceeding_user_turns` (`rollout_reconstruction_tests.rs:907-934`) |
| Mixed initial-context developer bundle trimmed | `trim_pre_turn_context_updates` clears `reference_context_item` | `drop_last_n_user_turns_clears_reference_context_for_mixed_developer_context_bundles` (`history_tests.rs:2770-2803`) |
| Rollback preserves pre-turn context updates | `trim_pre_turn_context_updates` stops at non-contextual items | `drop_last_n_user_turns_trims_context_updates_above_rolled_back_turn` (`history_tests.rs:2590-2645`) |
| Same-turn steer / legacy answers | `retain_answers` with source call position | `legacy_checkpoint_rollback_keeps_answers_before_a_same_turn_steer` (`history_tests.rs:643-693`) |
| Assistant sources recorded ahead of queued input | `RetainedInputSource.acceptance_order` filter | `rollback_removes_assistant_sources_recorded_ahead_of_queued_input` (`history_tests.rs:2446-2477`) |
| Session-end realtime input not a rollback turn | `is_instruction_turn_boundary` excludes `realtime_session_end_input` | `session_end_input_does_not_consume_a_rollback_turn` (`history_tests.rs:2322-2361`), `hangup_input_replays_once_and_does_not_create_a_rollback_boundary` (`rollout_reconstruction_tests.rs:2008+`) |
| Inter-agent assistant messages are turn boundaries | `is_user_turn_boundary` includes `InterAgentCommunication` content | `inter_agent_assistant_messages_are_turn_boundaries` (`history_tests.rs:1280-1285`), `reconstruct_history_rollback_counts_inter_agent_assistant_turns` (`rollout_reconstruction_tests.rs:847-905`) |

### 7.4 Compaction install atomicity edge cases

| Case | Mechanism | Test |
|---|---|---|
| Concurrent append during audio checkpoint | `same_audio_input` pointer checks (history_version alone insufficient) | `audio_checkpoint_rejects_concurrent_append_and_preserves_checkpoint_producer` (`compaction_replay_tests.rs:93-131`) |
| Stale async prefix (replacement/account/prefix change) | `CompactionPrefix` generation/len/auth validation, fallback policy | `prepared_prefix_rejection_respects_caller_intent` (`compact_remote_v2_installation_tests.rs:78-205`) |
| Prefix replacement changes meaning of short paths | `window_prefix_ids` section comparison | `compaction_replacement.rs:64-70`; `prepared_prefix_rejection...` `ChangedPrefix` case |
| Compaction retains post-snapshot goal edits | `input_goal_ids` filter | `session/mod.rs:5695-5713` |
| Compaction install survives cold replay | `replacement_history` verbatim + `checkpoint_sampling` | `reconstruct_history_matches_live_compactions` (`compaction_replay_tests.rs:208-231`), `reconstruct_history_uses_replacement_history_verbatim` (`compaction_replay_tests.rs:233-276`) |
| Live vs replay equality for audio checkpoint | single ordered persistence lock | `audio_checkpoint_orders_realtime_carryover_for_cold_replay` (`compaction_replay_tests.rs:19-72`) |

### 7.5 Reconstruction edge cases

| Case | Mechanism | Test |
|---|---|---|
| Newest compaction incomplete | `select_input_compaction` returns None → full replay | `rollout_reconstruction.rs:82-90`; `paginated_compaction_does_not_restore_missing_companions_from_older_history` (`rollout_reconstruction_tests.rs:1340-1374`) |
| Legacy compaction without replacement history | Rebuild via `build_compacted_history`; clear `reference_context_item` | `reconstruct_history_legacy_compaction_without_replacement_history_*` (`rollout_reconstruction_tests.rs:1626-1728`) |
| World-state patch without full snapshot | warn + ignore | `rollout_reconstruction.rs:695-699`; `record_initial_history_requires_surviving_full_snapshot_without_user_turn` (`rollout_reconstruction_tests.rs:1003-1028`) |
| Late `TurnComplete` after newer turn | `late_completed_turn_ids` | `reconstruct_attribution_ignores_previous_turn_terminal*` (`rollout_reconstruction_tests.rs:1376-1490`) |
| Incomplete turn after compaction | `resume_metadata.is_some() && !turn_completed` clears previous settings | `rollout_reconstruction.rs:529-532`; `record_initial_history_resumed_trailing_incomplete_turn_*` (`rollout_reconstruction_tests.rs:1864-1927`) |
| Compaction clears reference baseline | `TurnReferenceContextItem::Cleared` | `record_initial_history_resumed_does_not_seed_reference_context_item_after_compaction` (`rollout_reconstruction_tests.rs:1029-1045`) |
| Window fallback count | `fallback_window_number = count(Compacted)` | `reconstruct_history_preserves_legacy_compaction_count_with_session_meta_window` (`rollout_reconstruction_tests.rs:1583-1625`) |

### 7.6 Normalization invariants (prompt projection)

`normalize_history` (`history.rs:1444-1461`) with tests:
- missing outputs: `normalize_adds_missing_output_for_*` (`history_tests.rs:3070-3167`, `3323-3475`); panics only for non-unfinished calls (`normalize_adds_missing_output_for_custom_tool_call_panics_in_debug`, `history_tests.rs:3476-3510`).
- orphan outputs removed: `normalize_removes_orphan_*` (`history_tests.rs:3168-3202`), mixed insertion/removal (`history_tests.rs:3203-3322`).
- stable synthetic IDs: `for_prompt_assigns_stable_id_to_synthetic_output_without_reordering_history` (`history_tests.rs:3384-3435`) — important for prompt-cache stability.
- named external outputs stand alone: `normalize_preserves_named_function_call_output_without_call_id` (`history_tests.rs:3364-3383`).

---

## 8. Design takeaways for Guncat (HarmonyOS ArkTS)

These are the load-bearing ideas, in priority order. They are conceptual; the Rust/guardian/realtime/audio-specific surface should not be copied literally.

1. **Separate "model-visible history" from "delivery/acceptance state".** The single most important idea is `history_sequence` + `sampled_through_sequence` stored per item. Appends get identities; only a recorded model response advances the delivery watermark. This gives you pending-input detection, safe compaction ordering (summary must not acknowledge unsent input), and retry/rollback correctness. Do not infer delivery from array position or from "we sent the request".

2. **Track a generation counter that ordinary appends do not bump.** `history_version` changes only on rewrites (compaction/reset/rejection set changes). But note the subtlety exposed by `same_audio_input`: if you need optimistic concurrency for a *projection* that depends on exact item content, generation alone is insufficient because appends do not change it. Use a content/snapshot token (pointer identity in Rust, a monotonically increasing append counter or structural hash in ArkTS) alongside the rewrite generation.

3. **Distinguish `history_version` from `reset_version`.** Compaction is a rewrite but not a destructive reset for review/authorization purposes; rollback/reset is. `reset_version` is what invalidates long-lived reviewers/caches. `user_message_revision` is a third axis for user-authorization changes, and `guardian_review_context_revision` a fourth for assistant-evidence freshness. Collapsing these into one version will cause either stale reviews or unnecessary invalidation.

4. **Token accounting is a boundary, not a single number.** Keep `last_server_reported_usage_item_count` and `last_model_output_item_count`, plus `last_usage_includes_reasoning: Option<bool>`. The `max(last_model_output, input_item_count)` rule is what makes empty responses correct. Failed responses must update spend without moving the context boundary. Local estimates cover the tail. Reasoning needs explicit double-count avoidance.

5. **Make compaction a replacement-history checkpoint, not a summary message.** `CompactedItem.replacement_history` is the exact post-compaction `Vec<Item>` including metadata. That is what makes cold resume deterministic and testable (`reconstruct_history_matches_live_compactions`). Persist companion records (world-state baseline, turn context, settings) in the same append batch, and include resume metadata for anything not represented by companions.

6. **Install under one lock, validate optimistically, persist after.** Build the replacement off-lock from a snapshot; under the state lock validate `generation`, prefix length, and identity/account, then atomically swap items + update all derived state + construct the checkpoint from the same vector. Persist the checkpoint after releasing the lock; if persistence fails, the old rollout remains replayable. This gives you "no torn checkpoint" without holding the lock during I/O.

7. **Replay must be bounded and defensive.** Select only the newest compaction, and only if it is a complete reconstruction base (`replacement_history`, `window_number`, `resume_metadata` unless paginated). Otherwise replay everything. Use a reverse scan to resolve rollback and metadata, then a forward replay for items. Never trust a malformed newest checkpoint to fall back to an older one — `CompactionCheckpoint::latest` deliberately returns the newest even when unusable.

8. **Rollback is an event, not a rewrite.** Persist `ThreadRolledBack { num_turns }`; apply it both live and during replay through the same `drop_last_n_user_turns` primitive. Define rollback units as "instruction turn boundaries" (real user messages + inter-agent instructions), excluding contextual user messages, summary messages, and session-end context.

9. **Preserve host-owned facts independently of the model window.** `RetainedContext` (accepted user messages, verified answers, sender metadata, file audio) survives compaction and is restored on replay. It is also what lets you rebuild a bounded review/authorization transcript without keeping the full raw history. For Guncat, this maps directly to a "working memory" store separate from the prompt window.

10. **Prompt projection should be a pure, repeatable function.** `for_prompt_annotated` normalizes on a COW clone; synthetic outputs get stable UUIDv5 IDs; unsupported media is replaced by placeholders; the stored history is not mutated. This keeps prompt-cache identity stable and lets you retry safely.

11. **Tests should compare live state to reconstructed state.** The strongest invariant in this codebase is `reconstruct_history_matches_live_compactions` and `audio_checkpoint_orders_realtime_carryover_for_cold_replay`: after any compaction, cold replay must equal live history exactly, including metadata. Build this test harness early; it catches almost every ordering/identity/rollback bug.

### Things not to copy literally

- `GuardianContextMode` / `TranscriptHistory` / review sessions are specific to Codex's safety-review product. The *pattern* (independent bounded transcript with its own generation) is useful; the policy machinery is not.
- Audio/file-image rejection and `FileAudioDurations` are product-specific. The general idea — durable rejection facts keyed by immutable IDs, applied only in prompt projection — is worth keeping.
- `RetainedContext` has substantial Guardian/authorization semantics (verified answers, sender authorization). Extract the ordering/source-revision ideas, not the policy.
- `CompactionPrefix` + `AuthOwner` + `thread_settings` persistence lock are tied to Codex's multi-window/remote-compaction architecture. A mobile single-window agent can use a simpler snapshot token + single writer lock.
- `ContextWindowId`/auto-compact window numbering is needed if you support remote compaction windows; otherwise a simpler `compaction_generation` is enough.

---

## Appendix A — Exact file:line index of key primitives

- `ContextManager` struct: `core/src/context_manager/history.rs:130-181`
- `HistoryReplacement`: `core/src/context_manager/history.rs:233-238`
- `SamplingProgress`: `core/src/context_manager/sampling.rs:7-76`
- `CodexHarnessMetadata` (`history_sequence`, `sampled_through_sequence`): `history/src/lib.rs:58-160`
- `record_item_with_metadata`: `core/src/context_manager/history.rs:902-950`
- `replace_annotated`: `core/src/context_manager/history.rs:1130-1151`
- `replace_compacted`: `core/src/context_manager/history.rs:1153-1194`
- `drop_last_n_user_turns`: `core/src/context_manager/history.rs:1214-1321`
- `remove_first_item`: `core/src/context_manager/history.rs:1110-1123`
- `normalize_history`: `core/src/context_manager/history.rs:1444-1461`
- `update_token_info`: `core/src/context_manager/history.rs:1323-1349`
- `reset_last_usage_boundary`: `core/src/context_manager/history.rs:1352-1360`
- `get_total_token_usage`: `core/src/context_manager/history.rs:1398-1420`
- `get_non_last_reasoning_items_tokens`: `core/src/context_manager/history.rs:1363-1388`
- `is_instruction_turn_boundary`: `core/src/context_manager/history.rs:1891-1912`
- `SessionState::replace_annotated_history`: `core/src/state/session.rs:225-248`
- `CompactedHistoryInstallation`: `core/src/session/mod.rs:541-566`
- `Session::replace_compacted_history`: `core/src/session/mod.rs:5581-5779`
- `PrefixCompactionInstallation::assemble_replacement`: `core/src/session/compaction_replacement.rs:40-132`
- `CompactedItem`: `history/src/lib.rs:632-649`
- `CompactionResumeMetadata`: `history/src/compaction_resume_metadata.rs:12-39`
- `CompactionCheckpoint`: `history/src/compaction_checkpoint.rs:5-50`
- `select_input_compaction`: `core/src/session/rollout_reconstruction.rs:64-92`
- `reconstruct_rollout`: `core/src/session/rollout_reconstruction.rs:226-724`
- `finalize_active_segment`: `core/src/session/rollout_reconstruction.rs:126-188`
- `apply_rollout_reconstruction`: `core/src/session/mod.rs:2208-2296`
- `last_token_info_from_rollout`: `core/src/session/mod.rs:2361-2369`
- `last_token_usage_record_from_rollout`: `core/src/session/mod.rs:2371-2383`
- `persist_rollout_items`: `core/src/session/mod.rs:6162-6181`
- `record_token_usage_info`: `core/src/session/mod.rs:6633-6705`
- `recompute_token_usage`: `core/src/session/mod.rs:6712-6758`
- `TokenUsageInfo`: `protocol/src/protocol.rs:2700-2762`
- `TokenUsage`: `protocol/src/protocol.rs:2662-2679`, `2855-2910`
- `compact_pending_input`: `core/src/compact_pending_input.rs:13-49`
- `record_completed_response_item` (sampling watermark write): `core/src/stream_events_utils.rs:99-106`
- `StepContext.sampled_through_sequence` assignment: `core/src/session/turn.rs:2256-2260`
- `async_compaction` generation checks: `core/src/session/async_compaction.rs:87-124, 175-211`
- `same_audio_input`: `core/src/context_manager/history.rs:1054-1059`
- `CompactionCheckpoint` tests: `history/src/compaction_checkpoint_tests.rs:8-51`
- Live-vs-replay tests: `core/src/session/compaction_replay_tests.rs:19-276`
- Rollback replay tests: `core/src/session/rollout_reconstruction_tests.rs:620-960`

