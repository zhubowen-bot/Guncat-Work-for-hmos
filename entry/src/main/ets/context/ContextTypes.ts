// ContextTypes: v8 context kernel pure data model (ArkTS-compatible TypeScript, no HarmonyOS imports).
// Immutable items are owned by the kernel; mutations of state arrays happen only through kernel commands.

export const CONTEXT_BUDGET_TOKENS: number = 1000000;
export const AUTO_COMPACT_THRESHOLD_TOKENS: number = 850000;
export const SUMMARY_PREFIX: string = '[Guncat compaction summary v6]\n';
export const RUNTIME_SNAPSHOT_PREFIX: string = '【运行时上下文】';
export const PROJECT_INSTRUCTIONS_PREFIX: string = '【项目指令】';

export class HashProvider {
  sha256Hex(text: string): string {
    return '';
  }
}

export class SummaryValidationInput {
  text: string = '';
  complete: boolean = false;
  finishReason: string = '';
  toolCallCount: number = 0;
  hasToolCalls: boolean = false;
  estimatedOutputTokens: number = 0;
  maxOutputTokens: number = 32768;
}

export class SummaryValidationResult {
  ok: boolean = false;
  reason: string = '';
}

export class ContextProfile {
  provider: string = '';
  model: string = '';
  protocol: string = '';
  baseUrl: string = '';
  endpointClass: string = '';
  systemPrompt: string = '';
  fixedUiPrompt: string = '';
  toolRegistryHash: string = '';
  supportsFilesApi: boolean = false;
  // Attachment policy flags matching existing Guncat strategies.
  uploadAllImagesViaFilesApi: boolean = false;
  imageFilesApiThresholdBytes: number = 4 * 1024 * 1024;
  anthropicCompatibleBase64Only: boolean = false;
  // Non-reversible account identity scope (short hash of API key; raw key never stored).
  // File IDs can be account-scoped at the provider, so bindings must not cross accounts.
  accountScope: string = '';
}

export class ContextItem {
  itemId: string = '';
  ownerThreadId: string = '';
  historySequence: number = 0;
  kind: string = ''; // user_message|assistant_message|reasoning|function_call|function_call_output|attachment|host_context|compaction_summary|memory_context
  role: string = '';
  text: string = '';
  payloadRef: string = '';
  metaJson: string = '';
  source: string = ''; // user|assistant|tool|host|install|legacy
  installArtifact: boolean = false;
  turnId: string = '';
  parentItemId: string = '';
  parentKind: string = ''; // user_message|tool_output
  ordinal: number = 0;
  callUid: string = '';
  channel: string = '';
  snapshotSeq: number = 0;
  contentHash: string = '';
  attachmentId: string = '';
  attachmentIds: string[] = [];
  inputId: string = '';
  // Protocol reasoning fidelity: DeepSeek requires reasoning_content echoed when tools are present;
  // Anthropic requires thinking signatures; Responses keeps raw reasoning items.
  reasoning: string = '';
  thinkingSignature: string = '';
  redactedThinking: string = '';
  reasoningItems: string = '';
  isError: boolean = false;
  parsedText: string = '';
  legacyRef: string = '';
}

export class ContextCheckpoint {
  checkpointId: string = '';
  threadId: string = '';
  seq: number = 0;
  parentCheckpointId: string = '';
  baseGeneration: number = 0;
  baseHeadSequence: number = 0;
  installedThroughSequence: number = 0;
  replacementItemIds: string[] = [];
  summaryItemId: string = '';
  memorySnapshotJson: string = '';
  carriedSampledThroughSequence: number = 0;
}

export class ContextThreadState {
  threadId: string = '';
  parentThreadId: string = '';
  baseSequence: number = 0;
  headSequence: number = 0;
  nextHistorySequence: number = 1;
  sampledThroughSequence: number = 0;
  generation: number = 0;
  currentCheckpointId: string = '';
  status: string = 'active'; // active|archived
  graceRemaining: number = 0;
  parentCheckpointForFork: string = '';
}

export class ContextAttachment {
  attachmentItemId: string = '';
  ownerThreadId: string = '';
  attachmentId: string = '';
  name: string = '';
  mime: string = '';
  source: string = ''; // upload|workspace|tool_image
  kind: string = ''; // image|file
  workspaceRelPath: string = '';
  sha256: string = '';
  byteLength: number = 0;
  // Binary bytes are NOT stored as base64 in transcript/DB. This hash points to attachment file store.
  fileRef: string = '';
}

export class AttachmentFileBinding {
  attachmentItemId: string = '';
  endpointKey: string = '';
  mode: string = ''; // file_id|url|base64_fallback
  fileId: string = '';
  url: string = '';
  contentHash: string = '';
  immutable: boolean = true;
  createdTxn: string = '';
}

export class HostContextSnapshot {
  channel: string = '';
  seq: number = 0;
  contentHash: string = '';
  text: string = '';
  itemId: string = '';
}

export class ContextEvent {
  eventType: string = '';
  txnId: string = '';
  payloadJson: string = '';
  createdAt: number = 0;
}

export class ItemDeliveryRecord {
  threadId: string = '';
  itemId: string = '';
  state: string = ''; // pending|sampled|excluded
}

export class ContextInput {
  inputId: string = '';
  clientMessageId: string = '';
  kind: string = 'user';
  payloadRef: string = '';
  state: string = 'accepted'; // accepted|materialized|cancelled
  acceptanceOrder: number = 0;
  materializedThreadId: string = '';
  materializedItemId: string = '';
  historySequence: number = 0;
}

export class OutboundAttempt {
  attemptId: string = '';
  kind: string = 'turn'; // turn|compaction
  state: string = 'prepared';
  threadId: string = '';
  baseGeneration: number = 0;
  baseHeadSequence: number = 0;
  baseCheckpointId: string = '';
  coveredItemIds: string[] = [];
  coveredInputIds: string[] = [];
  requestDigest: string = '';
  requestBytesHash: string = '';
  estimatedTokens: number = 0;
  responseHash: string = '';
  errorCode: string = '';
  summaryText: string = '';
  createdAt: number = 0;
}

export class ToolCallState {
  callUid: string = '';
  batchId: string = '';
  ordinal: number = 0;
  toolName: string = '';
  state: string = 'pending'; // pending|executing|completed|aborted|unknown
  resultText: string = '';
  isError: boolean = false;
  itemId: string = '';
}

export class ToolBatchState {
  batchId: string = '';
  threadId: string = '';
  state: string = 'open'; // open|sealed
  calls: ToolCallState[] = [];
  outputItemIds: string[] = [];
  // When this batch records a live assistant message that also exists in legacy conv.messages,
  // the base legacyRef keeps idempotent legacy ingestion from duplicating assistant/tool items.
  legacyRefBase: string = '';
}

export class ContextUsageRecord {
  attemptId: string = '';
  provider: string = '';
  model: string = '';
  promptTokens: number = 0;
  completionTokens: number = 0;
  costMicros: number = 0;
}

// Explicitly user-pinned constraint/answer (never auto-extracted). Only sourceKind
// 'user_message' | 'ask_user_question' are accepted; compaction render preserves active pins.
export class PinConstraint {
  pinId: string = '';
  sourceKind: string = '';
  sourceItemId: string = '';
  sourceMessageId: string = '';
  text: string = '';
  seq: number = 0;
  active: boolean = true;
}

// Kernel-owned budget ledger entry per outbound attempt (deterministic; no wall clock).
export class BudgetLedgerEntry {
  attemptId: string = '';
  kind: string = ''; // turn | compaction
  model: string = '';
  protocol: string = '';
  frameChars: number = 0;
  estimatedTokens: number = 0; // effective (max raw/calibrated) estimate used for budget decision
  rawEstimateTokens: number = 0;
  thresholdTokens: number = 0;
  decisionCode: string = ''; // ok | needs_compact | BLOCKED_CONTEXT_CAPACITY | UNSUPPORTED_SMALL_WINDOW_MODEL
  providerPromptTokens: number = -1;
  providerCompletionTokens: number = -1;
}

// Kernel audit record for every compaction attempt (installed or rejected).
export class CompactionRecord {
  attemptId: string = '';
  checkpointId: string = '';
  trigger: string = ''; // manual | auto | overflow | boundary
  installed: boolean = false;
  rejectedCode: string = '';
  model: string = '';
  protocol: string = '';
  beforeFrameChars: number = 0;
  afterFrameChars: number = 0;
  beforeEstimatedTokens: number = 0;
  afterEstimatedTokens: number = 0;
  savedTokens: number = 0;
  promptTokens: number = 0;
  completionTokens: number = 0;
  summaryChars: number = 0;
  durationMs: number = 0;
  droppedSummaryMessages: number = 0;
}

export class CacheInvalidation {
  reason: string = '';
  oldHash: string = '';
  newHash: string = '';
  checkpointId: string = '';
  profileHash: string = '';
}

export class ContextState {
  activeThreadId: string = 'T1';
  profile: ContextProfile = new ContextProfile();
  items: ContextItem[] = [];
  checkpoints: ContextCheckpoint[] = [];
  threads: ContextThreadState[] = [];
  attachments: ContextAttachment[] = [];
  bindings: AttachmentFileBinding[] = [];
  hostSnapshots: HostContextSnapshot[] = [];
  itemDeliveries: ItemDeliveryRecord[] = [];
  inputs: ContextInput[] = [];
  attempts: OutboundAttempt[] = [];
  toolBatches: ToolBatchState[] = [];
  usageRecords: ContextUsageRecord[] = [];
  nextAttemptNum: number = 1;
  nextBatchNum: number = 1;
  activeRunId: string = '';
  runGeneration: number = 0;
  compactionsInRun: number = 0;
  pendingInvalidationReason: string = '';
  pendingInvalidationCheckpointId: string = '';
  nextInputOrder: number = 1;
  nextInputNum: number = 1;
  events: ContextEvent[] = [];
  invalidations: CacheInvalidation[] = [];
  budgetLedger: BudgetLedgerEntry[] = [];
  compactionRecords: CompactionRecord[] = [];
  pins: PinConstraint[] = [];
  nextPinNum: number = 1;
  // Transient outbox of raw items moved out of the active state by compaction; SQL persists them
  // into append-only archived_items and the actor clears the outbox after commit.
  pendingArchivedItems: ContextItem[] = [];
  // Transient incremental-write marker: newly appended or mutated item ids since last commit.
  dirtyItemIds: string[] = [];
  dirtyAttemptIds: string[] = [];
  dirtyBatchIds: string[] = [];
  dirtyBudgetIds: string[] = [];
  // Transient persistence revisions for tables that used to be rewritten on every command.
  // SQL persists them in meta; loadState restores them; they are not part of the business digest.
  deliveryRevision: number = 0;
  pinsRevision: number = 0;
  hostSnapshotRevision: number = 0;
  // Durable imported/recorded transcript identities (survive compaction and explicit archive purge).
  importedLegacyRefs: string[] = [];
  pendingImportedLegacyRefs: string[] = [];
  // Transient per-item content-digest cache so ledger stateDigest only hashes new/changed items.
  itemDigestCache: Record<string, string> = {};
  archivedItemCount: number = 0;
  archivedDigestTail: string = '';
  archivedPayloadBytes: number = 0;
  archivedSeqMax: number = 0;
  nextSeq: number = 1;
  nextItemNum: number = 1;
  nextCheckpointNum: number = 1;
  lastRequestBytes: string = '';
  lastRequestHash: string = '';
  lastProfileHash: string = '';
}
