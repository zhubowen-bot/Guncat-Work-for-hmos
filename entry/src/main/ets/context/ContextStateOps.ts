// ContextStateOps: deterministic append/compaction/binding operations for v8 kernel pure slice.
import { PinConstraint,
  ContextState, ContextProfile, ContextItem, ContextThreadState, ContextCheckpoint,
  ContextAttachment, AttachmentFileBinding, HostContextSnapshot, ContextEvent, HashProvider,
  RUNTIME_SNAPSHOT_PREFIX, PROJECT_INSTRUCTIONS_PREFIX, SUMMARY_PREFIX,
} from './ContextTypes';
import { ContextProjection } from './ContextProjection';

export class AppendResult {
  item: ContextItem | null = null;
  appended: boolean = false;
}

export class ContextStateOps {
  static newState(profile: ContextProfile, hash: HashProvider): ContextState {
    const state: ContextState = new ContextState();
    state.profile = profile;
    const t: ContextThreadState = new ContextThreadState();
    t.threadId = 'T1';
    t.status = 'active';
    t.nextHistorySequence = 1;
    state.threads.push(t);
    state.activeThreadId = 'T1';
    state.lastProfileHash = ContextProjection.profileHash(profile, hash);
    return state;
  }

  static activeThread(state: ContextState): ContextThreadState {
    const t: ContextThreadState | null = ContextProjection.findThread(state, state.activeThreadId);
    if (t === null) {
      throw new Error('ACTIVE_THREAD_MISSING');
    }
    return t;
  }

  static findHostSnapshot(state: ContextState, channel: string): HostContextSnapshot | null {
    for (let i: number = 0; i < state.hostSnapshots.length; i++) {
      if (state.hostSnapshots[i].channel === channel) {
        return state.hostSnapshots[i];
      }
    }
    return null;
  }

  // Persist transcript identity independently of live items/archive so replaying conv.messages after
  // compaction or archive purge never re-imports old messages.
  static recordLegacyIdentity(state: ContextState, ref: string): void {
    if (ref === '') {
      return;
    }
    for (let i: number = 0; i < state.importedLegacyRefs.length; i++) {
      if (state.importedLegacyRefs[i] === ref) {
        return;
      }
    }
    state.importedLegacyRefs.push(ref);
    state.pendingImportedLegacyRefs.push(ref);
  }

  static pushItem(state: ContextState, item: ContextItem): ContextItem {
    const t: ContextThreadState = ContextStateOps.activeThread(state);
    item.ownerThreadId = state.activeThreadId;
    item.historySequence = state.nextSeq;
    state.nextSeq++;
    if (item.itemId === '') {
      item.itemId = 'it_' + state.nextItemNum.toString();
      state.nextItemNum++;
    }
    state.items.push(item);
    state.dirtyItemIds.push(item.itemId);
    if (item.historySequence > t.headSequence) {
      t.headSequence = item.historySequence;
    }
    if (item.historySequence + 1 > t.nextHistorySequence) {
      t.nextHistorySequence = item.historySequence + 1;
    }
    return item;
  }

  static appendUserMessage(state: ContextState, text: string, source: string = 'user',
    legacyRef: string = ''): ContextItem {
    const it: ContextItem = new ContextItem();
    it.kind = 'user_message';
    it.role = 'user';
    it.text = text;
    it.source = source;
    it.legacyRef = legacyRef;
    return ContextStateOps.pushItem(state, it);
  }

  static appendAssistantMessage(state: ContextState, text: string, reasoning: string = '',
    thinkingSignature: string = '', redactedThinking: string = '', reasoningItems: string = ''): ContextItem {
    const it: ContextItem = new ContextItem();
    it.kind = 'assistant_message';
    it.role = 'assistant';
    it.text = text;
    it.reasoning = reasoning;
    it.thinkingSignature = thinkingSignature;
    it.redactedThinking = redactedThinking;
    it.reasoningItems = reasoningItems;
    it.source = 'assistant';
    return ContextStateOps.pushItem(state, it);
  }

  static appendToolCall(state: ContextState, batchId: string, ordinal: number, toolName: string, argsJson: string,
    callUidOverride: string = ''): ContextItem {
    const it: ContextItem = new ContextItem();
    it.kind = 'function_call';
    it.role = toolName;
    it.text = argsJson;
    it.callUid = callUidOverride !== '' ? callUidOverride : batchId + ':' + ordinal.toString();
    it.turnId = batchId;
    it.source = 'assistant';
    return ContextStateOps.pushItem(state, it);
  }

  static appendToolOutput(state: ContextState, callUid: string, outputText: string, isError: boolean = false): ContextItem {
    const it: ContextItem = new ContextItem();
    it.kind = 'function_call_output';
    it.role = 'tool';
    it.text = outputText;
    it.callUid = callUid;
    it.isError = isError;
    it.source = 'tool';
    return ContextStateOps.pushItem(state, it);
  }

  // Attachment item + binary pointer metadata. Binary file store is handled by host; no base64 stored here.
  static appendAttachment(state: ContextState, parentItemId: string, parentKind: string, ordinal: number,
    name: string, mime: string, kind: string, source: string, sha256: string, byteLength: number, fileRef: string): ContextItem {
    const attItem: ContextItem = new ContextItem();
    attItem.kind = 'attachment';
    attItem.role = 'attachment';
    attItem.parentItemId = parentItemId;
    attItem.parentKind = parentKind;
    attItem.ordinal = ordinal;
    attItem.source = source;
    attItem.attachmentId = 'att_' + state.nextItemNum.toString();
    state.nextItemNum++;
    const attItem2: ContextItem = ContextStateOps.pushItem(state, attItem);
    const att: ContextAttachment = new ContextAttachment();
    att.attachmentItemId = attItem2.itemId;
    att.ownerThreadId = state.activeThreadId;
    att.attachmentId = attItem.attachmentId;
    att.name = name;
    att.mime = mime;
    att.source = source;
    att.kind = kind;
    att.sha256 = sha256;
    att.byteLength = byteLength;
    att.fileRef = fileRef;
    state.attachments.push(att);
    const parent: ContextItem | null = ContextProjection.findItem(state, parentItemId);
    if (parent !== null) {
      parent.attachmentIds.push(attItem2.itemId);
      state.dirtyItemIds.push(parent.itemId);
    }
    return attItem2;
  }

  static registerAttachmentBinding(state: ContextState, attachmentItemId: string, endpointKey: string,
    mode: string, fileId: string, url: string, contentHash: string, createdTxn: string): AttachmentFileBinding {
    const existing: AttachmentFileBinding | null = ContextProjection.findBinding(state, attachmentItemId, endpointKey);
    if (existing !== null) {
      if (existing.mode === mode && existing.fileId === fileId && existing.url === url) {
        return existing;
      }
      throw new Error('ATTACHMENT_BINDING_IMMUTABLE');
    }
    if (mode !== 'file_id' && mode !== 'url' && mode !== 'base64_fallback') {
      throw new Error('INVALID_ATTACHMENT_BINDING_MODE');
    }
    if (mode === 'file_id' && fileId === '') {
      throw new Error('MISSING_FILE_ID');
    }
    if (mode === 'url' && url === '') {
      throw new Error('MISSING_URL');
    }
    const b: AttachmentFileBinding = new AttachmentFileBinding();
    b.attachmentItemId = attachmentItemId;
    b.endpointKey = endpointKey;
    b.mode = mode;
    b.fileId = fileId;
    b.url = url;
    b.contentHash = contentHash;
    b.immutable = true;
    b.createdTxn = createdTxn;
    state.bindings.push(b);
    return b;
  }

  // Append host runtime snapshot/project instructions only when content changed; always at history tail.
  static appendHostContextIfChanged(state: ContextState, channel: string, text: string, hash: HashProvider): AppendResult {
    const result: AppendResult = new AppendResult();
    const contentHash: string = hash.sha256Hex(text);
    const last: HostContextSnapshot | null = ContextStateOps.findHostSnapshot(state, channel);
    if (last !== null && last.contentHash === contentHash) {
      return result;
    }
    const seq: number = last !== null ? last.seq + 1 : 1;
    const label: string = channel === 'project_instructions' ? PROJECT_INSTRUCTIONS_PREFIX : RUNTIME_SNAPSHOT_PREFIX;
    const it: ContextItem = new ContextItem();
    it.kind = 'host_context';
    it.role = 'context';
    it.source = 'host';
    it.channel = channel;
    it.snapshotSeq = seq;
    it.contentHash = contentHash;
    it.text = label + text + '\n本消息为最新状态快照，取代此前所有' + channel + '快照。';
    const saved: ContextItem = ContextStateOps.pushItem(state, it);
    const snap: HostContextSnapshot = new HostContextSnapshot();
    snap.channel = channel;
    snap.seq = seq;
    snap.contentHash = contentHash;
    snap.text = text;
    snap.itemId = saved.itemId;
    let replaced: boolean = false;
    for (let i: number = 0; i < state.hostSnapshots.length; i++) {
      if (state.hostSnapshots[i].channel === channel) {
        state.hostSnapshots[i] = snap;
        replaced = true;
        break;
      }
    }
    if (!replaced) {
      state.hostSnapshots.push(snap);
    }
    state.hostSnapshotRevision++;
    result.appended = true;
    result.item = saved;
    return result;
  }

  // Compact visible history into replacement vector [M_new?][H_new(latest host)?][S_new][raw tail].
  // Summary is FREE-TEXT; no section/marker/citation validation here.
  static addPin(state: ContextState, sourceKind: string, sourceItemId: string, sourceMessageId: string,
    text: string, pinId: string = ''): PinConstraint {
    if (sourceKind !== 'user_message' && sourceKind !== 'ask_user_question') {
      throw new Error('INVALID_PIN_SOURCE_KIND');
    }
    if (text.trim() === '') {
      throw new Error('EMPTY_PIN_TEXT');
    }
    for (let i: number = 0; i < state.pins.length; i++) {
      const p: PinConstraint = state.pins[i];
      if (p.sourceKind === sourceKind && p.sourceItemId === sourceItemId &&
        p.sourceMessageId === sourceMessageId && p.text === text) {
        p.active = true;
        state.pinsRevision++;
        return p;
      }
    }
    const pin: PinConstraint = new PinConstraint();
    pin.pinId = pinId !== '' ? pinId : 'pin_' + state.nextPinNum.toString();
    if (pinId === '' || pinId === pin.pinId) {
      state.nextPinNum++;
    }
    pin.sourceKind = sourceKind;
    pin.sourceItemId = sourceItemId;
    pin.sourceMessageId = sourceMessageId;
    pin.text = text;
    pin.seq = state.pins.length + 1;
    pin.active = true;
    state.pins.push(pin);
    state.pinsRevision++;
    return pin;
  }

  static unpin(state: ContextState, pinId: string): PinConstraint {
    for (let i: number = 0; i < state.pins.length; i++) {
      if (state.pins[i].pinId === pinId) {
        state.pins[i].active = false;
        // Release pinned text from persisted/accounted storage on unpin (pinId/source remain for audit).
        state.pins[i].text = '';
        state.pinsRevision++;
        return state.pins[i];
      }
    }
    throw new Error('PIN_NOT_FOUND');
  }

  // Render ONLY explicitly active pinned constraints; no automatic extraction from history.
  static renderPinnedConstraints(state: ContextState): string {
    const lines: string[] = [];
    for (let i: number = 0; i < state.pins.length; i++) {
      const p: PinConstraint = state.pins[i];
      if (!p.active) {
        continue;
      }
      lines.push('- [pin ' + p.pinId + ' | ' + p.sourceKind + '] ' + p.text);
    }
    if (lines.length === 0) {
      return '';
    }
    return '【用户显式钉住的约束/回答（必须保留）】\n' + lines.join('\n');
  }

  static compactThread(state: ContextState, summaryText: string, pinnedText: string = '', keepTailCount: number = 0,
    hash: HashProvider | null = null): ContextCheckpoint {
    const t: ContextThreadState = ContextStateOps.activeThread(state);
    const visible: ContextItem[] = ContextProjection.visibleItems(state);
    const cut: number = Math.max(0, visible.length - keepTailCount);
    const tail: ContextItem[] = visible.slice(cut);

    const vector: ContextItem[] = [];
    if (pinnedText !== '') {
      const m: ContextItem = new ContextItem();
      m.kind = 'memory_context';
      m.role = 'context';
      m.source = 'install';
      m.installArtifact = true;
      m.text = pinnedText;
      vector.push(ContextStateOps.pushItem(state, m));
    }
    const hostChannels: string[] = [];
    for (let i: number = 0; i < state.hostSnapshots.length; i++) {
      hostChannels.push(state.hostSnapshots[i].channel);
    }
    hostChannels.sort();
    if (hostChannels.length > 0) {
      const parts: string[] = [];
      for (let i: number = 0; i < hostChannels.length; i++) {
        const snap: HostContextSnapshot | null = ContextStateOps.findHostSnapshot(state, hostChannels[i]);
        if (snap !== null) {
          const label: string = hostChannels[i] === 'project_instructions' ? PROJECT_INSTRUCTIONS_PREFIX : RUNTIME_SNAPSHOT_PREFIX;
          parts.push(label + snap.text);
        }
      }
      const h: ContextItem = new ContextItem();
      h.kind = 'host_context';
      h.role = 'context';
      h.source = 'install';
      h.installArtifact = true;
      h.channel = 'aggregate';
      h.text = parts.join('\n') + '\n本消息为最新状态快照，取代此前所有运行时上下文快照。';
      vector.push(ContextStateOps.pushItem(state, h));
    }
    const s: ContextItem = new ContextItem();
    s.kind = 'compaction_summary';
    s.role = 'context';
    s.source = 'install';
    s.installArtifact = true;
    s.text = SUMMARY_PREFIX + summaryText;
    const savedSummary: ContextItem = ContextStateOps.pushItem(state, s);
    vector.push(savedSummary);
    for (let i: number = 0; i < tail.length; i++) {
      vector.push(tail[i]);
    }
    const cp: ContextCheckpoint = new ContextCheckpoint();
    cp.checkpointId = 'cp_' + state.nextCheckpointNum.toString();
    state.nextCheckpointNum++;
    cp.threadId = state.activeThreadId;
    cp.seq = state.nextCheckpointNum - 1;
    cp.baseHeadSequence = t.headSequence;
    cp.installedThroughSequence = state.nextSeq - 1;
    const ids: string[] = [];
    for (let i: number = 0; i < vector.length; i++) {
      ids.push(vector[i].itemId);
    }
    cp.replacementItemIds = ids;
    cp.summaryItemId = savedSummary.itemId;
    state.checkpoints.push(cp);
    t.currentCheckpointId = cp.checkpointId;
    t.headSequence = cp.installedThroughSequence;
    t.nextHistorySequence = state.nextSeq;
    const ev: ContextEvent = new ContextEvent();
    ev.eventType = 'checkpoint_installed';
    ev.payloadJson = '{"checkpointId":"' + cp.checkpointId + '","summaryItemId":"' + savedSummary.itemId + '"}';
    state.events.push(ev);
    // Archive raw items covered by the installed checkpoint so active state stays bounded over long runs.
    // Only when no fork branch exists (fork needs raw lineage); attachments metadata remains in state.attachments.
    if (state.threads.length === 1) {
      const keep: Record<string, boolean> = {};
      for (let ci: number = 0; ci < state.checkpoints.length; ci++) {
        const cpKeep = state.checkpoints[ci];
        for (let ki: number = 0; ki < cpKeep.replacementItemIds.length; ki++) {
          keep[cpKeep.replacementItemIds[ki]] = true;
        }
      }
      const active: ContextItem[] = [];
      const archived: ContextItem[] = [];
      for (let i: number = 0; i < state.items.length; i++) {
        const it: ContextItem = state.items[i];
        const ownedByActive: boolean = it.ownerThreadId === state.activeThreadId || it.ownerThreadId === '';
        const covered: boolean = it.historySequence <= cp.installedThroughSequence;
        if (covered && ownedByActive && keep[it.itemId] !== true && !it.installArtifact) {
          archived.push(it);
        } else {
          active.push(it);
        }
      }
      if (archived.length > 0) {
        state.items = active;
        let tail: string = state.archivedDigestTail;
        for (let i: number = 0; i < archived.length; i++) {
          const it: ContextItem = archived[i];
          const itemDigest: string = hash !== null ? hash.sha256Hex(it.itemId + '|' + it.kind + '|' + it.text) : it.itemId;
          tail = hash !== null ? hash.sha256Hex(tail + '|' + itemDigest) : (tail + '|' + itemDigest);
          state.pendingArchivedItems.push(it);
          state.archivedItemCount++;
          state.archivedSeqMax++;
          state.archivedPayloadBytes += it.text.length + it.reasoning.length + it.reasoningItems.length + it.parsedText.length + it.thinkingSignature.length + it.redactedThinking.length + 64;
        }
        state.archivedDigestTail = tail;
        const aev: ContextEvent = new ContextEvent();
        aev.eventType = 'items_archived';
        aev.payloadJson = '{"checkpointId":"' + cp.checkpointId + '","count":' + archived.length.toString() +
          ',"archivedTotal":' + state.archivedItemCount.toString() + '}';
        state.events.push(aev);
      }
    }
    // Keep every thread's referenced current checkpoint, then fill up to 8 total with the most recent
    // distinct others (current + recent full checkpoints). Older checkpoint metadata can be dropped while
    // full raw evidence stays in archived_items and install artifacts.
    const keepRecentCheckpoints: number = 8;
    if (state.checkpoints.length > keepRecentCheckpoints) {
      const keepIds: Record<string, boolean> = {};
      let protectedCount: number = 0;
      for (let ti: number = 0; ti < state.threads.length; ti++) {
        const cpId: string = state.threads[ti].currentCheckpointId;
        if (cpId !== '' && keepIds[cpId] !== true) {
          keepIds[cpId] = true;
          protectedCount++;
        }
      }
      const others: ContextCheckpoint[] = [];
      for (let i: number = 0; i < state.checkpoints.length; i++) {
        const c: ContextCheckpoint = state.checkpoints[i];
        if (keepIds[c.checkpointId] !== true) {
          others.push(c);
        }
      }
      others.sort((a: ContextCheckpoint, b: ContextCheckpoint): number => b.seq - a.seq);
      const slots: number = Math.max(0, keepRecentCheckpoints - protectedCount);
      for (let i: number = 0; i < others.length && i < slots; i++) {
        keepIds[others[i].checkpointId] = true;
      }
      const kept: ContextCheckpoint[] = [];
      for (let i: number = 0; i < state.checkpoints.length; i++) {
        const c: ContextCheckpoint = state.checkpoints[i];
        if (keepIds[c.checkpointId] === true) {
          kept.push(c);
        }
      }
      state.checkpoints = kept;
    }
    return cp;
  }
}
