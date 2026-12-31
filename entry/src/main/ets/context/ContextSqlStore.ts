// ContextSqlStore: production transactional SQL persistence for the v8 context kernel.
// SQL is generic (SQLite-compatible); platform adapter supplies a SqlDriver (HarmonyOS relationalStore
// adapter lives outside this pure module; validation uses Node's node:sqlite).
import {
  ContextState, ContextProfile, ContextItem, ContextCheckpoint, ContextThreadState, ContextAttachment,
  AttachmentFileBinding, HostContextSnapshot, ItemDeliveryRecord, ContextInput, CacheInvalidation,
  BudgetLedgerEntry, CompactionRecord, PinConstraint,
  ContextEvent, OutboundAttempt, ToolBatchState, ToolCallState, ContextUsageRecord, HashProvider,
} from './ContextTypes';
import { ContextDigest } from './ContextDigest';

export class SqlDriver {
  execute(sql: string, binds: Object[] = []): void {
    throw new Error('NOT_IMPLEMENTED');
  }
  query(sql: string, binds: Object[] = []): Object[] {
    throw new Error('NOT_IMPLEMENTED');
  }
  begin(): void {}
  commit(): void {}
  rollback(): void {}
}

export class LedgerEntry {
  txnId: string = '';
  commandType: string = '';
  actorEpoch: number = 0;
  postDigest: string = '';
  resultJson: string = '';
}

export class ArchivePurgeResult {
  removedCount: number = 0;
  removedBytes: number = 0;
  remainingCount: number = 0;
  remainingBytes: number = 0;
  removedAttachmentFiles: number = 0;
}

export class ContextSqlStore {
  static readonly SCHEMA: string[] = [
    'CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS conversation_state(id INTEGER PRIMARY KEY CHECK(id=1), active_thread_id TEXT, active_run_id TEXT, run_generation INTEGER, compactions_in_run INTEGER, pending_invalidation_reason TEXT, pending_invalidation_checkpoint_id TEXT, last_profile_hash TEXT)',
    'CREATE TABLE IF NOT EXISTS threads(thread_id TEXT PRIMARY KEY, parent_thread_id TEXT, base_sequence INTEGER, head_sequence INTEGER, next_history_sequence INTEGER, sampled_through_sequence INTEGER, generation INTEGER, current_checkpoint_id TEXT, status TEXT, grace_remaining INTEGER, parent_checkpoint_for_fork TEXT)',
    'CREATE TABLE IF NOT EXISTS items(item_id TEXT PRIMARY KEY, owner_thread_id TEXT, history_sequence INTEGER, kind TEXT, role TEXT, text TEXT, payload_ref TEXT, meta_json TEXT, source TEXT, install_artifact INTEGER, turn_id TEXT, input_id TEXT, parent_item_id TEXT, parent_kind TEXT, ordinal INTEGER, call_uid TEXT, channel TEXT, snapshot_seq INTEGER, content_hash TEXT, attachment_id TEXT, attachment_ids_json TEXT, reasoning TEXT, thinking_signature TEXT, redacted_thinking TEXT, reasoning_items TEXT, is_error INTEGER, parsed_text TEXT, legacy_ref TEXT)',
    'CREATE TABLE IF NOT EXISTS checkpoints(checkpoint_id TEXT PRIMARY KEY, thread_id TEXT, seq INTEGER, parent_checkpoint_id TEXT, base_head_sequence INTEGER, installed_through_sequence INTEGER, replacement_item_ids_json TEXT, summary_item_id TEXT, memory_snapshot_json TEXT, carried_sampled_through_sequence INTEGER)',
    'CREATE TABLE IF NOT EXISTS attachments(attachment_item_id TEXT PRIMARY KEY, owner_thread_id TEXT, attachment_id TEXT, name TEXT, mime TEXT, source TEXT, kind TEXT, workspace_rel_path TEXT, sha256 TEXT, byte_length INTEGER, file_ref TEXT)',
    'CREATE TABLE IF NOT EXISTS attachment_bindings(attachment_item_id TEXT, endpoint_key TEXT, mode TEXT, file_id TEXT, url TEXT, content_hash TEXT, immutable INTEGER, created_txn TEXT, PRIMARY KEY(attachment_item_id, endpoint_key))',
    'CREATE TABLE IF NOT EXISTS host_snapshots(channel TEXT PRIMARY KEY, seq INTEGER, content_hash TEXT, text TEXT, item_id TEXT)',
    'CREATE TABLE IF NOT EXISTS item_deliveries(thread_id TEXT, item_id TEXT, state TEXT, PRIMARY KEY(thread_id, item_id))',
    'CREATE TABLE IF NOT EXISTS inputs(input_id TEXT PRIMARY KEY, client_message_id TEXT UNIQUE, kind TEXT, payload_ref TEXT, state TEXT, acceptance_order INTEGER, materialized_thread_id TEXT, materialized_item_id TEXT, history_sequence INTEGER)',
    'CREATE TABLE IF NOT EXISTS attempts(attempt_id TEXT PRIMARY KEY, kind TEXT, state TEXT, thread_id TEXT, base_generation INTEGER, base_head_sequence INTEGER, base_checkpoint_id TEXT, covered_item_ids_json TEXT, covered_input_ids_json TEXT, request_digest TEXT, estimated_tokens INTEGER, response_hash TEXT, error_code TEXT, summary_text TEXT, request_bytes_hash TEXT, created_at INTEGER)',
    'CREATE TABLE IF NOT EXISTS tool_batches(batch_id TEXT PRIMARY KEY, thread_id TEXT, state TEXT, output_item_ids_json TEXT, legacy_ref_base TEXT)',
    'CREATE TABLE IF NOT EXISTS tool_calls(call_uid TEXT PRIMARY KEY, batch_id TEXT, ordinal INTEGER, tool_name TEXT, state TEXT, result_text TEXT, item_id TEXT, is_error INTEGER)',
    'CREATE TABLE IF NOT EXISTS usage_records(seq INTEGER PRIMARY KEY AUTOINCREMENT, attempt_id TEXT, provider TEXT, model TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, cost_micros INTEGER)',
    'CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT, payload_json TEXT)',
    'CREATE TABLE IF NOT EXISTS cache_invalidations(seq INTEGER PRIMARY KEY AUTOINCREMENT, reason TEXT, old_hash TEXT, new_hash TEXT, checkpoint_id TEXT, profile_hash TEXT)',
    'CREATE TABLE IF NOT EXISTS budget_ledger(attempt_id TEXT PRIMARY KEY, kind TEXT, model TEXT, protocol TEXT, frame_chars INTEGER, estimated_tokens INTEGER, raw_estimate_tokens INTEGER, threshold_tokens INTEGER, decision_code TEXT, provider_prompt_tokens INTEGER, provider_completion_tokens INTEGER)',
    'CREATE TABLE IF NOT EXISTS compaction_records(attempt_id TEXT PRIMARY KEY, checkpoint_id TEXT, trigger_name TEXT, installed INTEGER, rejected_code TEXT, model TEXT, protocol TEXT, before_frame_chars INTEGER, after_frame_chars INTEGER, before_estimated_tokens INTEGER, after_estimated_tokens INTEGER, saved_tokens INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER, summary_chars INTEGER, duration_ms INTEGER, dropped_summary_messages INTEGER)',
    'CREATE TABLE IF NOT EXISTS pins(pin_id TEXT PRIMARY KEY, source_kind TEXT, source_item_id TEXT, source_message_id TEXT, text TEXT, seq INTEGER, active INTEGER)',
    'CREATE TABLE IF NOT EXISTS legacy_import_refs(seq INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT UNIQUE)',
    'CREATE TABLE IF NOT EXISTS request_frame_chunks(seq INTEGER PRIMARY KEY, chunk TEXT)',
    'CREATE TABLE IF NOT EXISTS archived_items(item_id TEXT PRIMARY KEY, archived_seq INTEGER, owner_thread_id TEXT, history_sequence INTEGER, payload_json TEXT, payload_bytes INTEGER)',
    'CREATE TABLE IF NOT EXISTS txn_ledger(txn_id TEXT PRIMARY KEY, command_type TEXT, actor_epoch INTEGER, post_digest TEXT, result_json TEXT)',
  ];

  static init(driver: SqlDriver): void {
    for (let i: number = 0; i < ContextSqlStore.SCHEMA.length; i++) {
      driver.execute(ContextSqlStore.SCHEMA[i], []);
    }
  }

  private static setMeta(driver: SqlDriver, key: string, value: string): void {
    driver.execute('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)', [key, value]);
  }

  private static getMeta(driver: SqlDriver, key: string): string {
    const rows: Object[] = driver.query('SELECT value FROM meta WHERE key=?', [key]);
    if (rows.length === 0) {
      return '';
    }
    const r: Record<string, Object> = rows[0] as Record<string, Object>;
    return r !== undefined && r['value'] !== undefined ? r['value'].toString() : '';
  }

  private static boolInt(v: boolean): number {
    return v ? 1 : 0;
  }

  // Persist the complete kernel state atomically together with txn_ledger entry.
  static commitState(driver: SqlDriver, state: ContextState, txnId: string, commandType: string,
    actorEpoch: number, hash: HashProvider, postDigest: string = '', resultJson: string = '{}'): void {
    const digest: string = postDigest !== '' ? postDigest : ContextDigest.stateDigest(state, hash);
    driver.begin();
    try {
      ContextSqlStore.saveStateRows(driver, state);
      driver.execute('INSERT OR REPLACE INTO txn_ledger(txn_id,command_type,actor_epoch,post_digest,result_json) VALUES(?,?,?,?,?)',
        [txnId, commandType, actorEpoch, digest, resultJson]);
      driver.commit();
    } catch (e) {
      driver.rollback();
      throw e as Error;
    }
  }

  static saveStateRows(driver: SqlDriver, state: ContextState): void {
    // Read all meta once and batch only changed keys into a single INSERT at the end. Previously
    // every single tool/turn command issued ~20 independent meta writes + reads plus full rewrites
    // of threads/checkpoints/deliveries/inputs/pins/snapshots on the UI thread.
    const existingMeta: Record<string, string> = {};
    const metaRows: Object[] = driver.query('SELECT key,value FROM meta', []);
    for (let i: number = 0; i < metaRows.length; i++) {
      existingMeta[ContextSqlStore.str(metaRows[i], 'key')] = ContextSqlStore.str(metaRows[i], 'value');
    }
    const metaOf = (key: string): string => {
      const v: string | undefined = existingMeta[key];
      return v !== undefined ? v : '';
    };
    const pendingMetaKeys: string[] = [];
    const pendingMetaValues: string[] = [];
    const queueMeta = (key: string, value: string): void => {
      if (metaOf(key) === value) {
        return;
      }
      existingMeta[key] = value;
      pendingMetaKeys.push(key);
      pendingMetaValues.push(value);
    };

    queueMeta('schema_version', 'v8');
    queueMeta('profile_json', JSON.stringify(state.profile));
    queueMeta('nextSeq', state.nextSeq.toString());
    queueMeta('nextItemNum', state.nextItemNum.toString());
    queueMeta('nextCheckpointNum', state.nextCheckpointNum.toString());
    queueMeta('nextInputOrder', state.nextInputOrder.toString());
    queueMeta('nextInputNum', state.nextInputNum.toString());
    queueMeta('nextAttemptNum', state.nextAttemptNum.toString());
    queueMeta('nextBatchNum', state.nextBatchNum.toString());
    queueMeta('nextPinNum', state.nextPinNum.toString());
    queueMeta('archivedItemCount', state.archivedItemCount.toString());
    queueMeta('archivedDigestTail', state.archivedDigestTail);
    queueMeta('archivedPayloadBytes', state.archivedPayloadBytes.toString());
    queueMeta('archivedSeqMax', state.archivedSeqMax.toString());
    queueMeta('lastRequestHash', state.lastRequestHash);

    // Store the previous request frame in bounded chunks (HarmonyOS RDB single-row 2MB limit).
    const frameKey: string = state.lastRequestHash + ':' + state.lastRequestBytes.length.toString();
    if (metaOf('persisted_request_frame_key') !== frameKey) {
      driver.execute('DELETE FROM request_frame_chunks', []);
      const chunkSize: number = 200000;
      let chunkSeq: number = 1;
      for (let off: number = 0; off < state.lastRequestBytes.length; off += chunkSize) {
        const end: number = Math.min(off + chunkSize, state.lastRequestBytes.length);
        driver.execute('INSERT INTO request_frame_chunks(seq,chunk) VALUES(?,?)', [chunkSeq, state.lastRequestBytes.substring(off, end)]);
        chunkSeq++;
      }
      queueMeta('persisted_request_frame_key', frameKey);
    }

    // Durable transcript identities: tiny append-only rows, never rewritten or deleted by archive purge.
    for (let i: number = 0; i < state.pendingImportedLegacyRefs.length; i++) {
      driver.execute('INSERT OR IGNORE INTO legacy_import_refs(ref) VALUES(?)', [state.pendingImportedLegacyRefs[i]]);
    }

    // Append-only archive: summarized raw items live here forever (full evidence), never rewritten.
    for (let i: number = 0; i < state.pendingArchivedItems.length; i++) {
      const ai: ContextItem = state.pendingArchivedItems[i];
      const seq: number = state.archivedSeqMax - state.pendingArchivedItems.length + i + 1;
      const payloadBytes: number = ai.text.length + ai.reasoning.length + ai.reasoningItems.length + ai.parsedText.length + ai.thinkingSignature.length + ai.redactedThinking.length + 64;
      driver.execute('INSERT OR REPLACE INTO archived_items(item_id,archived_seq,owner_thread_id,history_sequence,payload_json,payload_bytes) VALUES(?,?,?,?,?,?)',
        [ai.itemId, seq, ai.ownerThreadId, ai.historySequence, JSON.stringify(ai), payloadBytes]);
    }

    driver.execute('INSERT OR REPLACE INTO conversation_state(id,active_thread_id,active_run_id,run_generation,compactions_in_run,pending_invalidation_reason,pending_invalidation_checkpoint_id,last_profile_hash) VALUES(1,?,?,?,?,?,?,?)',
      [state.activeThreadId, state.activeRunId, state.runGeneration, state.compactionsInRun, state.pendingInvalidationReason, state.pendingInvalidationCheckpointId, state.lastProfileHash]);

    // Incremental item writes: only new/mutated items (dirtyItemIds) are upserted.
    for (let i: number = 0; i < state.pendingArchivedItems.length; i++) {
      driver.execute('DELETE FROM items WHERE item_id=?', [state.pendingArchivedItems[i].itemId]);
    }
    const dirtyMark: Record<string, boolean> = {};
    for (let i: number = 0; i < state.dirtyItemIds.length; i++) {
      dirtyMark[state.dirtyItemIds[i]] = true;
    }
    for (let i: number = 0; i < state.items.length; i++) {
      const it: ContextItem = state.items[i];
      if (dirtyMark[it.itemId] !== true) {
        continue;
      }
      driver.execute('INSERT OR REPLACE INTO items(item_id,owner_thread_id,history_sequence,kind,role,text,payload_ref,meta_json,source,install_artifact,turn_id,input_id,parent_item_id,parent_kind,ordinal,call_uid,channel,snapshot_seq,content_hash,attachment_id,attachment_ids_json,reasoning,thinking_signature,redacted_thinking,reasoning_items,is_error,parsed_text,legacy_ref) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        [it.itemId, it.ownerThreadId, it.historySequence, it.kind, it.role, it.text, it.payloadRef, it.metaJson, it.source, ContextSqlStore.boolInt(it.installArtifact), it.turnId, it.inputId, it.parentItemId, it.parentKind, it.ordinal, it.callUid, it.channel, it.snapshotSeq, it.contentHash, it.attachmentId, JSON.stringify(it.attachmentIds), it.reasoning, it.thinkingSignature, it.redactedThinking, it.reasoningItems, ContextSqlStore.boolInt(it.isError), it.parsedText, it.legacyRef]);
    }

    driver.execute('DELETE FROM threads', []);
    for (let i: number = 0; i < state.threads.length; i++) {
      const t: ContextThreadState = state.threads[i];
      driver.execute('INSERT INTO threads(thread_id,parent_thread_id,base_sequence,head_sequence,next_history_sequence,sampled_through_sequence,generation,current_checkpoint_id,status,grace_remaining,parent_checkpoint_for_fork) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        [t.threadId, t.parentThreadId, t.baseSequence, t.headSequence, t.nextHistorySequence, t.sampledThroughSequence, t.generation, t.currentCheckpointId, t.status, t.graceRemaining, t.parentCheckpointForFork]);
    }

    // Checkpoints change only when a new checkpoint is created (compaction/fork), which always
    // advances nextCheckpointNum. Avoid rewriting all up-to-8 checkpoint payloads every command.
    if (metaOf('persisted_checkpoints_next') !== state.nextCheckpointNum.toString()) {
      driver.execute('DELETE FROM checkpoints', []);
      for (let i: number = 0; i < state.checkpoints.length; i++) {
        const c: ContextCheckpoint = state.checkpoints[i];
        driver.execute('INSERT INTO checkpoints(checkpoint_id,thread_id,seq,parent_checkpoint_id,base_head_sequence,installed_through_sequence,replacement_item_ids_json,summary_item_id,memory_snapshot_json,carried_sampled_through_sequence) VALUES(?,?,?,?,?,?,?,?,?,?)',
          [c.checkpointId, c.threadId, c.seq, c.parentCheckpointId, c.baseHeadSequence, c.installedThroughSequence, JSON.stringify(c.replacementItemIds), c.summaryItemId, c.memorySnapshotJson, c.carriedSampledThroughSequence]);
      }
      queueMeta('persisted_checkpoints_next', state.nextCheckpointNum.toString());
    }

    // Attachments/bindings are append-only; only insert rows beyond the persisted count.
    const prevAttachments: number = parseInt(metaOf('persisted_attachments_count') || '0', 10);
    let attachStart: number = prevAttachments;
    if (state.attachments.length < prevAttachments) {
      driver.execute('DELETE FROM attachments', []);
      attachStart = 0;
    }
    for (let i: number = attachStart; i < state.attachments.length; i++) {
      const a: ContextAttachment = state.attachments[i];
      driver.execute('INSERT OR REPLACE INTO attachments(attachment_item_id,owner_thread_id,attachment_id,name,mime,source,kind,workspace_rel_path,sha256,byte_length,file_ref) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        [a.attachmentItemId, a.ownerThreadId, a.attachmentId, a.name, a.mime, a.source, a.kind, a.workspaceRelPath, a.sha256, a.byteLength, a.fileRef]);
    }
    queueMeta('persisted_attachments_count', state.attachments.length.toString());

    const prevBindings: number = parseInt(metaOf('persisted_bindings_count') || '0', 10);
    let bindStart: number = prevBindings;
    if (state.bindings.length < prevBindings) {
      driver.execute('DELETE FROM attachment_bindings', []);
      bindStart = 0;
    }
    for (let i: number = bindStart; i < state.bindings.length; i++) {
      const b: AttachmentFileBinding = state.bindings[i];
      driver.execute('INSERT OR REPLACE INTO attachment_bindings(attachment_item_id,endpoint_key,mode,file_id,url,content_hash,immutable,created_txn) VALUES(?,?,?,?,?,?,?,?)',
        [b.attachmentItemId, b.endpointKey, b.mode, b.fileId, b.url, b.contentHash, ContextSqlStore.boolInt(b.immutable), b.createdTxn]);
    }
    queueMeta('persisted_bindings_count', state.bindings.length.toString());

    // Host snapshots are rewritten only when a channel content actually changed.
    if (metaOf('persisted_host_snapshot_revision') !== state.hostSnapshotRevision.toString()) {
      driver.execute('DELETE FROM host_snapshots', []);
      for (let i: number = 0; i < state.hostSnapshots.length; i++) {
        const h: HostContextSnapshot = state.hostSnapshots[i];
        driver.execute('INSERT OR REPLACE INTO host_snapshots(channel,seq,content_hash,text,item_id) VALUES(?,?,?,?,?)', [h.channel, h.seq, h.contentHash, h.text, h.itemId]);
      }
      queueMeta('persisted_host_snapshot_revision', state.hostSnapshotRevision.toString());
    }

    // Inputs/deliveries change only on input acceptance/materialization/sampling/fork; tool begin and
    // record commands no longer rewrite the whole per-input history on every tool call.
    if (metaOf('persisted_delivery_revision') !== state.deliveryRevision.toString()) {
      driver.execute('DELETE FROM item_deliveries', []);
      for (let i: number = 0; i < state.itemDeliveries.length; i++) {
        const d: ItemDeliveryRecord = state.itemDeliveries[i];
        driver.execute('INSERT INTO item_deliveries(thread_id,item_id,state) VALUES(?,?,?)', [d.threadId, d.itemId, d.state]);
      }
      driver.execute('DELETE FROM inputs', []);
      for (let i: number = 0; i < state.inputs.length; i++) {
        const inp: ContextInput = state.inputs[i];
        driver.execute('INSERT OR REPLACE INTO inputs(input_id,client_message_id,kind,payload_ref,state,acceptance_order,materialized_thread_id,materialized_item_id,history_sequence) VALUES(?,?,?,?,?,?,?,?,?)',
          [inp.inputId, inp.clientMessageId, inp.kind, inp.payloadRef, inp.state, inp.acceptanceOrder, inp.materializedThreadId, inp.materializedItemId, inp.historySequence]);
      }
      queueMeta('persisted_delivery_revision', state.deliveryRevision.toString());
    }

    // Attempts / tool batches / budget ledger are mutable but small: upsert only dirty rows.
    const seenDirtyAttempt: Record<string, boolean> = {};
    for (let i: number = 0; i < state.dirtyAttemptIds.length; i++) {
      const aid: string = state.dirtyAttemptIds[i];
      if (seenDirtyAttempt[aid] === true) {
        continue;
      }
      seenDirtyAttempt[aid] = true;
      for (let k: number = 0; k < state.attempts.length; k++) {
        const a: OutboundAttempt = state.attempts[k];
        if (a.attemptId !== aid) {
          continue;
        }
        driver.execute('INSERT OR REPLACE INTO attempts(attempt_id,kind,state,thread_id,base_generation,base_head_sequence,base_checkpoint_id,covered_item_ids_json,covered_input_ids_json,request_digest,estimated_tokens,response_hash,error_code,summary_text,request_bytes_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
          [a.attemptId, a.kind, a.state, a.threadId, a.baseGeneration, a.baseHeadSequence, a.baseCheckpointId, JSON.stringify(a.coveredItemIds), JSON.stringify(a.coveredInputIds), a.requestDigest, a.estimatedTokens, a.responseHash, a.errorCode, a.summaryText, a.requestBytesHash, a.createdAt]);
        break;
      }
    }

    const seenDirtyBatch: Record<string, boolean> = {};
    for (let i: number = 0; i < state.dirtyBatchIds.length; i++) {
      const bid: string = state.dirtyBatchIds[i];
      if (seenDirtyBatch[bid] === true) {
        continue;
      }
      seenDirtyBatch[bid] = true;
      for (let k: number = 0; k < state.toolBatches.length; k++) {
        const b: ToolBatchState = state.toolBatches[k];
        if (b.batchId !== bid) {
          continue;
        }
        driver.execute('INSERT OR REPLACE INTO tool_batches(batch_id,thread_id,state,output_item_ids_json,legacy_ref_base) VALUES(?,?,?,?,?)',
          [b.batchId, b.threadId, b.state, JSON.stringify(b.outputItemIds), b.legacyRefBase]);
        driver.execute('DELETE FROM tool_calls WHERE batch_id=?', [b.batchId]);
        for (let c: number = 0; c < b.calls.length; c++) {
          const call: ToolCallState = b.calls[c];
          driver.execute('INSERT OR REPLACE INTO tool_calls(call_uid,batch_id,ordinal,tool_name,state,result_text,item_id,is_error) VALUES(?,?,?,?,?,?,?,?)',
            [call.callUid, b.batchId, call.ordinal, call.toolName, call.state, call.resultText, call.itemId, ContextSqlStore.boolInt(call.isError)]);
        }
        break;
      }
    }

    // Append-only audit tables: insert only entries beyond the persisted count.
    const usagePersisted: number = parseInt(metaOf('persisted_usage_count') || '0', 10);
    for (let i: number = usagePersisted; i < state.usageRecords.length; i++) {
      const u: ContextUsageRecord = state.usageRecords[i];
      driver.execute('INSERT INTO usage_records(attempt_id,provider,model,prompt_tokens,completion_tokens,cost_micros) VALUES(?,?,?,?,?,?)', [u.attemptId, u.provider, u.model, u.promptTokens, u.completionTokens, u.costMicros]);
    }
    queueMeta('persisted_usage_count', state.usageRecords.length.toString());

    const eventsPersisted: number = parseInt(metaOf('persisted_events_count') || '0', 10);
    for (let i: number = eventsPersisted; i < state.events.length; i++) {
      const e: ContextEvent = state.events[i];
      driver.execute('INSERT INTO events(event_type,payload_json) VALUES(?,?)', [e.eventType, e.payloadJson]);
    }
    queueMeta('persisted_events_count', state.events.length.toString());

    const invPersisted: number = parseInt(metaOf('persisted_invalidations_count') || '0', 10);
    for (let i: number = invPersisted; i < state.invalidations.length; i++) {
      const c: CacheInvalidation = state.invalidations[i];
      driver.execute('INSERT INTO cache_invalidations(reason,old_hash,new_hash,checkpoint_id,profile_hash) VALUES(?,?,?,?,?)', [c.reason, c.oldHash, c.newHash, c.checkpointId, c.profileHash]);
    }
    queueMeta('persisted_invalidations_count', state.invalidations.length.toString());

    const seenDirtyBudget: Record<string, boolean> = {};
    for (let i: number = 0; i < state.dirtyBudgetIds.length; i++) {
      const bid: string = state.dirtyBudgetIds[i];
      if (seenDirtyBudget[bid] === true) {
        continue;
      }
      seenDirtyBudget[bid] = true;
      for (let k: number = 0; k < state.budgetLedger.length; k++) {
        const b: BudgetLedgerEntry = state.budgetLedger[k];
        if (b.attemptId !== bid) {
          continue;
        }
        driver.execute('INSERT OR REPLACE INTO budget_ledger(attempt_id,kind,model,protocol,frame_chars,estimated_tokens,raw_estimate_tokens,threshold_tokens,decision_code,provider_prompt_tokens,provider_completion_tokens) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
          [b.attemptId, b.kind, b.model, b.protocol, b.frameChars, b.estimatedTokens, b.rawEstimateTokens, b.thresholdTokens, b.decisionCode, b.providerPromptTokens, b.providerCompletionTokens]);
        break;
      }
    }

    if (metaOf('persisted_pins_revision') !== state.pinsRevision.toString()) {
      driver.execute('DELETE FROM pins', []);
      for (let i: number = 0; i < state.pins.length; i++) {
        const p: PinConstraint = state.pins[i];
        driver.execute('INSERT INTO pins(pin_id,source_kind,source_item_id,source_message_id,text,seq,active) VALUES(?,?,?,?,?,?,?)',
          [p.pinId, p.sourceKind, p.sourceItemId, p.sourceMessageId, p.text, p.seq, ContextSqlStore.boolInt(p.active)]);
      }
      queueMeta('persisted_pins_revision', state.pinsRevision.toString());
    }

    const compPersisted: number = parseInt(metaOf('persisted_compaction_records_count') || '0', 10);
    for (let i: number = compPersisted; i < state.compactionRecords.length; i++) {
      const c: CompactionRecord = state.compactionRecords[i];
      driver.execute('INSERT OR REPLACE INTO compaction_records(attempt_id,checkpoint_id,trigger_name,installed,rejected_code,model,protocol,before_frame_chars,after_frame_chars,before_estimated_tokens,after_estimated_tokens,saved_tokens,prompt_tokens,completion_tokens,summary_chars,duration_ms,dropped_summary_messages) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        [c.attemptId, c.checkpointId, c.trigger, ContextSqlStore.boolInt(c.installed), c.rejectedCode, c.model, c.protocol, c.beforeFrameChars, c.afterFrameChars, c.beforeEstimatedTokens, c.afterEstimatedTokens, c.savedTokens, c.promptTokens, c.completionTokens, c.summaryChars, c.durationMs, c.droppedSummaryMessages]);
    }
    queueMeta('persisted_compaction_records_count', state.compactionRecords.length.toString());

    // Flush meta changes in one multi-row upsert instead of ~20 independent statements.
    if (pendingMetaKeys.length > 0) {
      const rows: string[] = [];
      const binds: Object[] = [];
      for (let i: number = 0; i < pendingMetaKeys.length; i++) {
        rows.push('(?,?)');
        binds.push(pendingMetaKeys[i]);
        binds.push(pendingMetaValues[i]);
      }
      driver.execute('INSERT OR REPLACE INTO meta(key,value) VALUES ' + rows.join(','), binds);
    }
  }

  static loadState(driver: SqlDriver): ContextState {
    const state: ContextState = new ContextState();
    const profileJson: string = ContextSqlStore.getMeta(driver, 'profile_json');
    if (profileJson !== '') {
      state.profile = JSON.parse(profileJson) as ContextProfile;
    }
    const parseNum = (key: string, fallback: number): number => {
      const v: string = ContextSqlStore.getMeta(driver, key);
      return v !== '' ? parseInt(v, 10) : fallback;
    };
    state.nextSeq = parseNum('nextSeq', 1);
    state.nextItemNum = parseNum('nextItemNum', 1);
    state.nextCheckpointNum = parseNum('nextCheckpointNum', 1);
    state.nextInputOrder = parseNum('nextInputOrder', 1);
    state.nextInputNum = parseNum('nextInputNum', 1);
    state.nextAttemptNum = parseNum('nextAttemptNum', 1);
    state.nextBatchNum = parseNum('nextBatchNum', 1);
    state.nextPinNum = parseNum('nextPinNum', 1);
    state.archivedItemCount = parseNum('archivedItemCount', 0);
    state.archivedDigestTail = ContextSqlStore.getMeta(driver, 'archivedDigestTail');
    state.archivedPayloadBytes = parseNum('archivedPayloadBytes', 0);
    state.archivedSeqMax = parseNum('archivedSeqMax', 0);
    state.deliveryRevision = parseNum('persisted_delivery_revision', 0);
    state.pinsRevision = parseNum('persisted_pins_revision', 0);
    state.hostSnapshotRevision = parseNum('persisted_host_snapshot_revision', 0);
    state.lastRequestHash = ContextSqlStore.getMeta(driver, 'lastRequestHash');
    const frameRows: Object[] = driver.query('SELECT chunk FROM request_frame_chunks ORDER BY seq ASC', []);
    const frameParts: string[] = [];
    for (let i: number = 0; i < frameRows.length; i++) {
      frameParts.push(ContextSqlStore.str(frameRows[i], 'chunk'));
    }
    const reconstructedFrame: string = frameParts.join('');
    state.lastRequestBytes = reconstructedFrame;
    // Fail loud on a damaged/partial frame store rather than silently skipping append-only checks.
    // persisted_request_frame_key is hash:length of the frame that was split into chunks.
    const persistedFrameKey: string = ContextSqlStore.getMeta(driver, 'persisted_request_frame_key');
    if (persistedFrameKey !== '') {
      const colon: number = persistedFrameKey.lastIndexOf(':');
      const expectedHash: string = colon >= 0 ? persistedFrameKey.substring(0, colon) : '';
      const expectedLen: number = colon >= 0 ? parseInt(persistedFrameKey.substring(colon + 1), 10) : -1;
      if (expectedLen < 0 || reconstructedFrame.length !== expectedLen ||
        (state.lastRequestHash !== '' && expectedHash !== state.lastRequestHash)) {
        throw new Error('REQUEST_FRAME_STORE_CORRUPT');
      }
    } else if (state.lastRequestHash !== '' && reconstructedFrame === '') {
      throw new Error('REQUEST_FRAME_STORE_CORRUPT');
    }

    let rows: Object[] = driver.query('SELECT * FROM conversation_state WHERE id=1', []);
    if (rows.length > 0) {
      state.activeThreadId = ContextSqlStore.str(rows[0], 'active_thread_id');
      state.activeRunId = ContextSqlStore.str(rows[0], 'active_run_id');
      state.runGeneration = ContextSqlStore.num(rows[0], 'run_generation');
      state.compactionsInRun = ContextSqlStore.num(rows[0], 'compactions_in_run');
      state.pendingInvalidationReason = ContextSqlStore.str(rows[0], 'pending_invalidation_reason');
      state.pendingInvalidationCheckpointId = ContextSqlStore.str(rows[0], 'pending_invalidation_checkpoint_id');
      state.lastProfileHash = ContextSqlStore.str(rows[0], 'last_profile_hash');
    }

    rows = driver.query('SELECT * FROM items', []);
    for (let i: number = 0; i < rows.length; i++) {
      const it: ContextItem = new ContextItem();
      it.itemId = ContextSqlStore.str(rows[i], 'item_id');
      it.ownerThreadId = ContextSqlStore.str(rows[i], 'owner_thread_id');
      it.historySequence = ContextSqlStore.num(rows[i], 'history_sequence');
      it.kind = ContextSqlStore.str(rows[i], 'kind');
      it.role = ContextSqlStore.str(rows[i], 'role');
      it.text = ContextSqlStore.str(rows[i], 'text');
      it.payloadRef = ContextSqlStore.str(rows[i], 'payload_ref');
      it.metaJson = ContextSqlStore.str(rows[i], 'meta_json');
      it.source = ContextSqlStore.str(rows[i], 'source');
      it.installArtifact = ContextSqlStore.num(rows[i], 'install_artifact') === 1;
      it.turnId = ContextSqlStore.str(rows[i], 'turn_id');
      it.inputId = ContextSqlStore.str(rows[i], 'input_id');
      it.parentItemId = ContextSqlStore.str(rows[i], 'parent_item_id');
      it.parentKind = ContextSqlStore.str(rows[i], 'parent_kind');
      it.ordinal = ContextSqlStore.num(rows[i], 'ordinal');
      it.callUid = ContextSqlStore.str(rows[i], 'call_uid');
      it.channel = ContextSqlStore.str(rows[i], 'channel');
      it.snapshotSeq = ContextSqlStore.num(rows[i], 'snapshot_seq');
      it.contentHash = ContextSqlStore.str(rows[i], 'content_hash');
      it.attachmentId = ContextSqlStore.str(rows[i], 'attachment_id');
      it.attachmentIds = JSON.parse(ContextSqlStore.str(rows[i], 'attachment_ids_json') || '[]') as string[];
      it.reasoning = ContextSqlStore.str(rows[i], 'reasoning');
      it.thinkingSignature = ContextSqlStore.str(rows[i], 'thinking_signature');
      it.redactedThinking = ContextSqlStore.str(rows[i], 'redacted_thinking');
      it.reasoningItems = ContextSqlStore.str(rows[i], 'reasoning_items');
      it.isError = ContextSqlStore.num(rows[i], 'is_error') === 1;
      it.parsedText = ContextSqlStore.str(rows[i], 'parsed_text');
      it.legacyRef = ContextSqlStore.str(rows[i], 'legacy_ref');
      state.items.push(it);
    }

    rows = driver.query('SELECT * FROM threads', []);
    for (let i: number = 0; i < rows.length; i++) {
      const t: ContextThreadState = new ContextThreadState();
      t.threadId = ContextSqlStore.str(rows[i], 'thread_id');
      t.parentThreadId = ContextSqlStore.str(rows[i], 'parent_thread_id');
      t.baseSequence = ContextSqlStore.num(rows[i], 'base_sequence');
      t.headSequence = ContextSqlStore.num(rows[i], 'head_sequence');
      t.nextHistorySequence = ContextSqlStore.num(rows[i], 'next_history_sequence');
      t.sampledThroughSequence = ContextSqlStore.num(rows[i], 'sampled_through_sequence');
      t.generation = ContextSqlStore.num(rows[i], 'generation');
      t.currentCheckpointId = ContextSqlStore.str(rows[i], 'current_checkpoint_id');
      t.status = ContextSqlStore.str(rows[i], 'status');
      t.graceRemaining = ContextSqlStore.num(rows[i], 'grace_remaining');
      t.parentCheckpointForFork = ContextSqlStore.str(rows[i], 'parent_checkpoint_for_fork');
      state.threads.push(t);
    }

    rows = driver.query('SELECT * FROM checkpoints', []);
    for (let i: number = 0; i < rows.length; i++) {
      const c: ContextCheckpoint = new ContextCheckpoint();
      c.checkpointId = ContextSqlStore.str(rows[i], 'checkpoint_id');
      c.threadId = ContextSqlStore.str(rows[i], 'thread_id');
      c.seq = ContextSqlStore.num(rows[i], 'seq');
      c.parentCheckpointId = ContextSqlStore.str(rows[i], 'parent_checkpoint_id');
      c.baseHeadSequence = ContextSqlStore.num(rows[i], 'base_head_sequence');
      c.installedThroughSequence = ContextSqlStore.num(rows[i], 'installed_through_sequence');
      c.replacementItemIds = JSON.parse(ContextSqlStore.str(rows[i], 'replacement_item_ids_json') || '[]') as string[];
      c.summaryItemId = ContextSqlStore.str(rows[i], 'summary_item_id');
      c.memorySnapshotJson = ContextSqlStore.str(rows[i], 'memory_snapshot_json');
      c.carriedSampledThroughSequence = ContextSqlStore.num(rows[i], 'carried_sampled_through_sequence');
      state.checkpoints.push(c);
    }

    rows = driver.query('SELECT * FROM attachments', []);
    for (let i: number = 0; i < rows.length; i++) {
      const a: ContextAttachment = new ContextAttachment();
      a.attachmentItemId = ContextSqlStore.str(rows[i], 'attachment_item_id');
      a.ownerThreadId = ContextSqlStore.str(rows[i], 'owner_thread_id');
      a.attachmentId = ContextSqlStore.str(rows[i], 'attachment_id');
      a.name = ContextSqlStore.str(rows[i], 'name');
      a.mime = ContextSqlStore.str(rows[i], 'mime');
      a.source = ContextSqlStore.str(rows[i], 'source');
      a.kind = ContextSqlStore.str(rows[i], 'kind');
      a.workspaceRelPath = ContextSqlStore.str(rows[i], 'workspace_rel_path');
      a.sha256 = ContextSqlStore.str(rows[i], 'sha256');
      a.byteLength = ContextSqlStore.num(rows[i], 'byte_length');
      a.fileRef = ContextSqlStore.str(rows[i], 'file_ref');
      state.attachments.push(a);
    }

    rows = driver.query('SELECT * FROM attachment_bindings', []);
    for (let i: number = 0; i < rows.length; i++) {
      const b: AttachmentFileBinding = new AttachmentFileBinding();
      b.attachmentItemId = ContextSqlStore.str(rows[i], 'attachment_item_id');
      b.endpointKey = ContextSqlStore.str(rows[i], 'endpoint_key');
      b.mode = ContextSqlStore.str(rows[i], 'mode');
      b.fileId = ContextSqlStore.str(rows[i], 'file_id');
      b.url = ContextSqlStore.str(rows[i], 'url');
      b.contentHash = ContextSqlStore.str(rows[i], 'content_hash');
      b.immutable = ContextSqlStore.num(rows[i], 'immutable') === 1;
      b.createdTxn = ContextSqlStore.str(rows[i], 'created_txn');
      state.bindings.push(b);
    }

    rows = driver.query('SELECT * FROM host_snapshots', []);
    for (let i: number = 0; i < rows.length; i++) {
      const h: HostContextSnapshot = new HostContextSnapshot();
      h.channel = ContextSqlStore.str(rows[i], 'channel');
      h.seq = ContextSqlStore.num(rows[i], 'seq');
      h.contentHash = ContextSqlStore.str(rows[i], 'content_hash');
      h.text = ContextSqlStore.str(rows[i], 'text');
      h.itemId = ContextSqlStore.str(rows[i], 'item_id');
      state.hostSnapshots.push(h);
    }

    rows = driver.query('SELECT * FROM item_deliveries', []);
    for (let i: number = 0; i < rows.length; i++) {
      const d: ItemDeliveryRecord = new ItemDeliveryRecord();
      d.threadId = ContextSqlStore.str(rows[i], 'thread_id');
      d.itemId = ContextSqlStore.str(rows[i], 'item_id');
      d.state = ContextSqlStore.str(rows[i], 'state');
      state.itemDeliveries.push(d);
    }

    rows = driver.query('SELECT * FROM inputs', []);
    for (let i: number = 0; i < rows.length; i++) {
      const inp: ContextInput = new ContextInput();
      inp.inputId = ContextSqlStore.str(rows[i], 'input_id');
      inp.clientMessageId = ContextSqlStore.str(rows[i], 'client_message_id');
      inp.kind = ContextSqlStore.str(rows[i], 'kind');
      inp.payloadRef = ContextSqlStore.str(rows[i], 'payload_ref');
      inp.state = ContextSqlStore.str(rows[i], 'state');
      inp.acceptanceOrder = ContextSqlStore.num(rows[i], 'acceptance_order');
      inp.materializedThreadId = ContextSqlStore.str(rows[i], 'materialized_thread_id');
      inp.materializedItemId = ContextSqlStore.str(rows[i], 'materialized_item_id');
      inp.historySequence = ContextSqlStore.num(rows[i], 'history_sequence');
      state.inputs.push(inp);
    }

    rows = driver.query('SELECT * FROM attempts', []);
    for (let i: number = 0; i < rows.length; i++) {
      const a: OutboundAttempt = new OutboundAttempt();
      a.attemptId = ContextSqlStore.str(rows[i], 'attempt_id');
      a.kind = ContextSqlStore.str(rows[i], 'kind');
      a.state = ContextSqlStore.str(rows[i], 'state');
      a.threadId = ContextSqlStore.str(rows[i], 'thread_id');
      a.baseGeneration = ContextSqlStore.num(rows[i], 'base_generation');
      a.baseHeadSequence = ContextSqlStore.num(rows[i], 'base_head_sequence');
      a.baseCheckpointId = ContextSqlStore.str(rows[i], 'base_checkpoint_id');
      a.coveredItemIds = JSON.parse(ContextSqlStore.str(rows[i], 'covered_item_ids_json') || '[]') as string[];
      a.coveredInputIds = JSON.parse(ContextSqlStore.str(rows[i], 'covered_input_ids_json') || '[]') as string[];
      a.requestDigest = ContextSqlStore.str(rows[i], 'request_digest');
      a.estimatedTokens = ContextSqlStore.num(rows[i], 'estimated_tokens');
      a.responseHash = ContextSqlStore.str(rows[i], 'response_hash');
      a.errorCode = ContextSqlStore.str(rows[i], 'error_code');
      a.summaryText = ContextSqlStore.str(rows[i], 'summary_text');
      a.requestBytesHash = ContextSqlStore.str(rows[i], 'request_bytes_hash');
      a.createdAt = ContextSqlStore.num(rows[i], 'created_at');
      state.attempts.push(a);
    }

    rows = driver.query('SELECT * FROM tool_batches', []);
    const batchRows: Object[] = rows;
    for (let i: number = 0; i < batchRows.length; i++) {
      const b: ToolBatchState = new ToolBatchState();
      b.batchId = ContextSqlStore.str(batchRows[i], 'batch_id');
      b.threadId = ContextSqlStore.str(batchRows[i], 'thread_id');
      b.state = ContextSqlStore.str(batchRows[i], 'state');
      b.outputItemIds = JSON.parse(ContextSqlStore.str(batchRows[i], 'output_item_ids_json') || '[]') as string[];
      b.legacyRefBase = ContextSqlStore.str(batchRows[i], 'legacy_ref_base');
      const crows: Object[] = driver.query('SELECT * FROM tool_calls WHERE batch_id=?', [b.batchId]);
      for (let k: number = 0; k < crows.length; k++) {
        const c: ToolCallState = new ToolCallState();
        c.callUid = ContextSqlStore.str(crows[k], 'call_uid');
        c.batchId = b.batchId;
        c.ordinal = ContextSqlStore.num(crows[k], 'ordinal');
        c.toolName = ContextSqlStore.str(crows[k], 'tool_name');
        c.state = ContextSqlStore.str(crows[k], 'state');
        c.resultText = ContextSqlStore.str(crows[k], 'result_text');
        c.itemId = ContextSqlStore.str(crows[k], 'item_id');
        c.isError = ContextSqlStore.num(crows[k], 'is_error') === 1;
        b.calls.push(c);
      }
      state.toolBatches.push(b);
    }

    rows = driver.query('SELECT * FROM usage_records', []);
    for (let i: number = 0; i < rows.length; i++) {
      const u: ContextUsageRecord = new ContextUsageRecord();
      u.attemptId = ContextSqlStore.str(rows[i], 'attempt_id');
      u.provider = ContextSqlStore.str(rows[i], 'provider');
      u.model = ContextSqlStore.str(rows[i], 'model');
      u.promptTokens = ContextSqlStore.num(rows[i], 'prompt_tokens');
      u.completionTokens = ContextSqlStore.num(rows[i], 'completion_tokens');
      u.costMicros = ContextSqlStore.num(rows[i], 'cost_micros');
      state.usageRecords.push(u);
    }

    rows = driver.query('SELECT * FROM events', []);
    for (let i: number = 0; i < rows.length; i++) {
      const e: ContextEvent = new ContextEvent();
      e.eventType = ContextSqlStore.str(rows[i], 'event_type');
      e.payloadJson = ContextSqlStore.str(rows[i], 'payload_json');
      state.events.push(e);
    }

    rows = driver.query('SELECT * FROM cache_invalidations', []);
    for (let i: number = 0; i < rows.length; i++) {
      const c: CacheInvalidation = new CacheInvalidation();
      c.reason = ContextSqlStore.str(rows[i], 'reason');
      c.oldHash = ContextSqlStore.str(rows[i], 'old_hash');
      c.newHash = ContextSqlStore.str(rows[i], 'new_hash');
      c.checkpointId = ContextSqlStore.str(rows[i], 'checkpoint_id');
      c.profileHash = ContextSqlStore.str(rows[i], 'profile_hash');
      state.invalidations.push(c);
    }
    rows = driver.query('SELECT * FROM budget_ledger', []);
    for (let i: number = 0; i < rows.length; i++) {
      const b: BudgetLedgerEntry = new BudgetLedgerEntry();
      b.attemptId = ContextSqlStore.str(rows[i], 'attempt_id');
      b.kind = ContextSqlStore.str(rows[i], 'kind');
      b.model = ContextSqlStore.str(rows[i], 'model');
      b.protocol = ContextSqlStore.str(rows[i], 'protocol');
      b.frameChars = ContextSqlStore.num(rows[i], 'frame_chars');
      b.estimatedTokens = ContextSqlStore.num(rows[i], 'estimated_tokens');
      b.rawEstimateTokens = ContextSqlStore.num(rows[i], 'raw_estimate_tokens');
      b.thresholdTokens = ContextSqlStore.num(rows[i], 'threshold_tokens');
      b.decisionCode = ContextSqlStore.str(rows[i], 'decision_code');
      b.providerPromptTokens = ContextSqlStore.num(rows[i], 'provider_prompt_tokens');
      b.providerCompletionTokens = ContextSqlStore.num(rows[i], 'provider_completion_tokens');
      state.budgetLedger.push(b);
    }

    rows = driver.query('SELECT * FROM compaction_records', []);
    for (let i: number = 0; i < rows.length; i++) {
      const c: CompactionRecord = new CompactionRecord();
      c.attemptId = ContextSqlStore.str(rows[i], 'attempt_id');
      c.checkpointId = ContextSqlStore.str(rows[i], 'checkpoint_id');
      c.trigger = ContextSqlStore.str(rows[i], 'trigger_name');
      c.installed = ContextSqlStore.num(rows[i], 'installed') === 1;
      c.rejectedCode = ContextSqlStore.str(rows[i], 'rejected_code');
      c.model = ContextSqlStore.str(rows[i], 'model');
      c.protocol = ContextSqlStore.str(rows[i], 'protocol');
      c.beforeFrameChars = ContextSqlStore.num(rows[i], 'before_frame_chars');
      c.afterFrameChars = ContextSqlStore.num(rows[i], 'after_frame_chars');
      c.beforeEstimatedTokens = ContextSqlStore.num(rows[i], 'before_estimated_tokens');
      c.afterEstimatedTokens = ContextSqlStore.num(rows[i], 'after_estimated_tokens');
      c.savedTokens = ContextSqlStore.num(rows[i], 'saved_tokens');
      c.promptTokens = ContextSqlStore.num(rows[i], 'prompt_tokens');
      c.completionTokens = ContextSqlStore.num(rows[i], 'completion_tokens');
      c.summaryChars = ContextSqlStore.num(rows[i], 'summary_chars');
      c.durationMs = ContextSqlStore.num(rows[i], 'duration_ms');
      c.droppedSummaryMessages = ContextSqlStore.num(rows[i], 'dropped_summary_messages');
      state.compactionRecords.push(c);
    }

    rows = driver.query('SELECT * FROM pins', []);
    for (let i: number = 0; i < rows.length; i++) {
      const p: PinConstraint = new PinConstraint();
      p.pinId = ContextSqlStore.str(rows[i], 'pin_id');
      p.sourceKind = ContextSqlStore.str(rows[i], 'source_kind');
      p.sourceItemId = ContextSqlStore.str(rows[i], 'source_item_id');
      p.sourceMessageId = ContextSqlStore.str(rows[i], 'source_message_id');
      p.text = ContextSqlStore.str(rows[i], 'text');
      p.seq = ContextSqlStore.num(rows[i], 'seq');
      p.active = ContextSqlStore.num(rows[i], 'active') === 1;
      state.pins.push(p);
    }

    rows = driver.query('SELECT ref FROM legacy_import_refs ORDER BY seq ASC', []);
    for (let i: number = 0; i < rows.length; i++) {
      state.importedLegacyRefs.push(ContextSqlStore.str(rows[i], 'ref'));
    }

    return state;
  }

  static lookupLedger(driver: SqlDriver, txnId: string): LedgerEntry | null {
    const rows: Object[] = driver.query('SELECT * FROM txn_ledger WHERE txn_id=?', [txnId]);
    if (rows.length === 0) {
      return null;
    }
    const e: LedgerEntry = new LedgerEntry();
    e.txnId = ContextSqlStore.str(rows[0], 'txn_id');
    e.commandType = ContextSqlStore.str(rows[0], 'command_type');
    e.actorEpoch = ContextSqlStore.num(rows[0], 'actor_epoch');
    e.postDigest = ContextSqlStore.str(rows[0], 'post_digest');
    e.resultJson = ContextSqlStore.str(rows[0], 'result_json');
    return e;
  }

  // Explicit user-initiated archive purge (raw evidence retained by default; only called on request).
  // Keeps the newest `keepLatest` archived items by archived_seq; state counters/bytes are updated in
  // SQL meta and the caller must reload the actor state afterwards.
  static purgeArchivedItems(driver: SqlDriver, keepLatest: number): ArchivePurgeResult {
    const res: ArchivePurgeResult = new ArchivePurgeResult();
    const keepN: number = keepLatest > 0 ? keepLatest : 0;
    driver.begin();
    try {
      const rows: Object[] = driver.query('SELECT archived_seq, payload_bytes FROM archived_items ORDER BY archived_seq DESC', []);
      if (rows.length <= keepN) {
        driver.commit();
        res.remainingCount = rows.length;
        for (let i: number = 0; i < rows.length; i++) {
          res.remainingBytes += ContextSqlStore.num(rows[i], 'payload_bytes');
        }
        return res;
      }
      let cutoffSeq: number = 0;
      const toDelete: number[] = [];
      for (let i: number = keepN; i < rows.length; i++) {
        toDelete.push(ContextSqlStore.num(rows[i], 'archived_seq'));
      }
      for (let i: number = 0; i < toDelete.length; i++) {
        driver.execute('DELETE FROM archived_items WHERE archived_seq=?', [toDelete[i]]);
        res.removedCount++;
      }
      // recompute removed bytes from rows already fetched for i >= keepN; remaining bytes from < keepN
      for (let i: number = 0; i < rows.length; i++) {
        const bytes: number = ContextSqlStore.num(rows[i], 'payload_bytes');
        if (i < keepN) {
          res.remainingBytes += bytes;
        } else {
          res.removedBytes += bytes;
        }
      }
      const oldCount: number = parseInt(ContextSqlStore.getMeta(driver, 'archivedItemCount') || '0', 10);
      const oldBytes: number = parseInt(ContextSqlStore.getMeta(driver, 'archivedPayloadBytes') || '0', 10);
      const newCount: number = Math.max(0, oldCount - res.removedCount);
      const newBytes: number = Math.max(0, oldBytes - res.removedBytes);
      ContextSqlStore.setMeta(driver, 'archivedItemCount', newCount.toString());
      ContextSqlStore.setMeta(driver, 'archivedPayloadBytes', newBytes.toString());
      res.remainingCount = rows.length - res.removedCount;
      res.remainingBytes = rows.length > keepN || keepN > 0 ? res.remainingBytes : 0;
      driver.commit();
      return res;
    } catch (e) {
      driver.rollback();
      throw e as Error;
    }
  }

  // Audit/replay retrieval of archived raw items (append-only evidence table). Newest last by archived_seq.
  static loadArchivedItems(driver: SqlDriver, afterSeq: number = 0, limit: number = 100): ContextItem[] {
    const rows: Object[] = driver.query('SELECT payload_json FROM archived_items WHERE archived_seq>? ORDER BY archived_seq ASC LIMIT ?', [afterSeq, limit]);
    const out: ContextItem[] = [];
    for (let i: number = 0; i < rows.length; i++) {
      const json: string = ContextSqlStore.str(rows[i], 'payload_json');
      if (json !== '') {
        try {
          out.push(JSON.parse(json) as ContextItem);
        } catch (e) {
          // corrupt archive row: fail loud by throwing so audit does not silently hide evidence
          throw new Error('ARCHIVE_ROW_CORRUPT');
        }
      }
    }
    return out;
  }

  static loadAllArchivedItems(driver: SqlDriver): ContextItem[] {
    return ContextSqlStore.loadArchivedItems(driver, 0, 1000000);
  }

  private static str(row: Object, col: string): string {
    const rec: Record<string, Object> = row as Record<string, Object>;
    const v: Object | undefined = rec[col];
    return v === undefined || v === null ? '' : v.toString();
  }

  private static num(row: Object, col: string): number {
    const rec: Record<string, Object> = row as Record<string, Object>;
    const v: Object | undefined = rec[col];
    return v === undefined || v === null ? 0 : Number(v);
  }
}
