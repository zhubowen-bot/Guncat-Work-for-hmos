// ContextDigest: deterministic business-state digest (independent of UI/cache view and audit timestamps).
import { ContextState, ContextItem, ContextThreadState, ContextCheckpoint, ContextAttachment, AttachmentFileBinding, HostContextSnapshot, ItemDeliveryRecord, ContextInput, HashProvider } from './ContextTypes';
import { CanonicalJson } from './ContextJson';
import { ContextProjection } from './ContextProjection';

export class ContextDigest {
  static stateDigest(state: ContextState, hash: HashProvider): string {
    const items: Object[] = [];
    const sortedItems: ContextItem[] = state.items.slice();
    sortedItems.sort((a: ContextItem, b: ContextItem): number => a.itemId < b.itemId ? -1 : (a.itemId > b.itemId ? 1 : 0));
    if (state.itemDigestCache === undefined || state.itemDigestCache === null) {
      state.itemDigestCache = {};
    }
    const dirty: Record<string, boolean> = {};
    for (let d: number = 0; d < state.dirtyItemIds.length; d++) {
      dirty[state.dirtyItemIds[d]] = true;
    }
    const liveIds: Record<string, boolean> = {};
    for (let i: number = 0; i < sortedItems.length; i++) {
      const it: ContextItem = sortedItems[i];
      liveIds[it.itemId] = true;
      let contentDigest: string = state.itemDigestCache[it.itemId];
      if (contentDigest === undefined || dirty[it.itemId] === true) {
        contentDigest = hash.sha256Hex(CanonicalJson.encode({
          itemId: it.itemId, ownerThreadId: it.ownerThreadId, historySequence: it.historySequence,
          kind: it.kind, role: it.role, text: it.text, source: it.source, installArtifact: it.installArtifact,
          parentItemId: it.parentItemId, callUid: it.callUid, channel: it.channel, attachmentId: it.attachmentId,
          inputId: it.inputId, reasoning: it.reasoning, thinkingSignature: it.thinkingSignature,
          redactedThinking: it.redactedThinking, reasoningItems: it.reasoningItems, isError: it.isError,
          parsedText: it.parsedText, legacyRef: it.legacyRef,
        }));
        state.itemDigestCache[it.itemId] = contentDigest;
      }
      items.push({ itemId: it.itemId, contentDigest: contentDigest });
    }
    for (let k in state.itemDigestCache) {
      if (liveIds[k] !== true) {
        delete state.itemDigestCache[k];
      }
    }
    const threads: Object[] = [];
    const sortedThreads: ContextThreadState[] = state.threads.slice();
    sortedThreads.sort((a: ContextThreadState, b: ContextThreadState): number => a.threadId < b.threadId ? -1 : 1);
    for (let i: number = 0; i < sortedThreads.length; i++) {
      const t: ContextThreadState = sortedThreads[i];
      threads.push({
        threadId: t.threadId, parentThreadId: t.parentThreadId, baseSequence: t.baseSequence,
        headSequence: t.headSequence, nextHistorySequence: t.nextHistorySequence,
        sampledThroughSequence: t.sampledThroughSequence, generation: t.generation,
        currentCheckpointId: t.currentCheckpointId, status: t.status,
      });
    }
    const checkpoints: Object[] = [];
    const sortedCp: ContextCheckpoint[] = state.checkpoints.slice();
    sortedCp.sort((a: ContextCheckpoint, b: ContextCheckpoint): number => a.checkpointId < b.checkpointId ? -1 : 1);
    for (let i: number = 0; i < sortedCp.length; i++) {
      const c: ContextCheckpoint = sortedCp[i];
      checkpoints.push({
        checkpointId: c.checkpointId, threadId: c.threadId, seq: c.seq, parentCheckpointId: c.parentCheckpointId,
        baseHeadSequence: c.baseHeadSequence, installedThroughSequence: c.installedThroughSequence,
        replacementItemIds: c.replacementItemIds, summaryItemId: c.summaryItemId,
      });
    }
    const attachments: Object[] = [];
    for (let i: number = 0; i < state.attachments.length; i++) {
      const a: ContextAttachment = state.attachments[i];
      attachments.push({ attachmentItemId: a.attachmentItemId, attachmentId: a.attachmentId, name: a.name, mime: a.mime, sha256: a.sha256, byteLength: a.byteLength, fileRef: a.fileRef });
    }
    const bindings: Object[] = [];
    const sortedBind: AttachmentFileBinding[] = state.bindings.slice();
    sortedBind.sort((a: AttachmentFileBinding, b: AttachmentFileBinding): number => {
      const ka: string = ContextProjection.bindingKey(a.attachmentItemId, a.endpointKey);
      const kb: string = ContextProjection.bindingKey(b.attachmentItemId, b.endpointKey);
      return ka < kb ? -1 : (ka > kb ? 1 : 0);
    });
    for (let i: number = 0; i < sortedBind.length; i++) {
      const b: AttachmentFileBinding = sortedBind[i];
      bindings.push({ attachmentItemId: b.attachmentItemId, endpointKey: b.endpointKey, mode: b.mode, fileId: b.fileId, url: b.url, contentHash: b.contentHash });
    }
    const host: Object[] = [];
    for (let i: number = 0; i < state.hostSnapshots.length; i++) {
      const h: HostContextSnapshot = state.hostSnapshots[i];
      host.push({ channel: h.channel, seq: h.seq, contentHash: h.contentHash, itemId: h.itemId });
    }
    const deliveries: Object[] = [];
    const sortedD: ItemDeliveryRecord[] = state.itemDeliveries.slice();
    sortedD.sort((a: ItemDeliveryRecord, b: ItemDeliveryRecord): number => {
      const ka: string = a.threadId + '|' + a.itemId;
      const kb: string = b.threadId + '|' + b.itemId;
      return ka < kb ? -1 : (ka > kb ? 1 : 0);
    });
    for (let i: number = 0; i < sortedD.length; i++) {
      deliveries.push({ threadId: sortedD[i].threadId, itemId: sortedD[i].itemId, state: sortedD[i].state });
    }
    const inputs: Object[] = [];
    for (let i: number = 0; i < state.inputs.length; i++) {
      const inp: ContextInput = state.inputs[i];
      inputs.push({ inputId: inp.inputId, clientMessageId: inp.clientMessageId, state: inp.state, acceptanceOrder: inp.acceptanceOrder, materializedItemId: inp.materializedItemId, materializedThreadId: inp.materializedThreadId });
    }
    const body: Object = {
      version: 'v8_state_digest_2',
      activeThreadId: state.activeThreadId,
      profileHash: ContextProjection.profileHash(state.profile, hash),
      items: items,
      threads: threads,
      checkpoints: checkpoints,
      attachments: attachments,
      bindings: bindings,
      hostSnapshots: host,
      itemDeliveries: deliveries,
      inputs: inputs,
      attempts: state.attempts.map(a => ({ attemptId: a.attemptId, kind: a.kind, state: a.state, threadId: a.threadId, baseGeneration: a.baseGeneration, baseHeadSequence: a.baseHeadSequence, baseCheckpointId: a.baseCheckpointId, coveredItemIds: a.coveredItemIds, coveredInputIds: a.coveredInputIds, responseHash: a.responseHash, errorCode: a.errorCode })),
      toolBatches: state.toolBatches.map(b => ({ batchId: b.batchId, threadId: b.threadId, state: b.state, legacyRefBase: b.legacyRefBase, calls: b.calls.map(c => ({ callUid: c.callUid, ordinal: c.ordinal, toolName: c.toolName, state: c.state, resultText: c.resultText, isError: c.isError })), outputItemIds: b.outputItemIds })),
      budgetLedger: state.budgetLedger.map(b => ({ attemptId: b.attemptId, kind: b.kind, model: b.model, protocol: b.protocol, frameChars: b.frameChars, estimatedTokens: b.estimatedTokens, rawEstimateTokens: b.rawEstimateTokens, thresholdTokens: b.thresholdTokens, decisionCode: b.decisionCode, providerPromptTokens: b.providerPromptTokens, providerCompletionTokens: b.providerCompletionTokens })),
      compactionRecords: state.compactionRecords.map(c => ({ attemptId: c.attemptId, checkpointId: c.checkpointId, trigger: c.trigger, installed: c.installed, rejectedCode: c.rejectedCode, model: c.model, protocol: c.protocol, beforeFrameChars: c.beforeFrameChars, afterFrameChars: c.afterFrameChars, beforeEstimatedTokens: c.beforeEstimatedTokens, afterEstimatedTokens: c.afterEstimatedTokens, savedTokens: c.savedTokens, promptTokens: c.promptTokens, completionTokens: c.completionTokens, summaryChars: c.summaryChars, durationMs: c.durationMs, droppedSummaryMessages: c.droppedSummaryMessages })),
      archivedItemCount: state.archivedItemCount,
      archivedDigestTail: state.archivedDigestTail,
      archivedPayloadBytes: state.archivedPayloadBytes,
      archivedSeqMax: state.archivedSeqMax,
      importedLegacyRefs: state.importedLegacyRefs.slice(),
      pins: state.pins.map(p => ({ pinId: p.pinId, sourceKind: p.sourceKind, sourceItemId: p.sourceItemId, sourceMessageId: p.sourceMessageId, text: p.text, seq: p.seq, active: p.active })),
      activeRunId: state.activeRunId,
      runGeneration: state.runGeneration,
      itemCount: state.items.length,
      checkpointCount: state.checkpoints.length,
    };
    return hash.sha256Hex(CanonicalJson.encode(body));
  }
}
