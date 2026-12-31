// ContextProjection: deterministic request projection + byte-prefix cache guard + Files API binding projection.
// Pure logic; HashProvider is injected (production adapter uses platform SHA-256, validation uses node:crypto).
import {
  ContextState, ContextProfile, ContextItem, ContextThreadState, ContextCheckpoint,
  ContextAttachment, AttachmentFileBinding, HostContextSnapshot, CacheInvalidation, HashProvider,
} from './ContextTypes';
import { CanonicalJson } from './ContextJson';

export class RequestFrame {
  bytes: string = '';
  hash: string = '';
}

export class ProfileDigest {
  endpointKey: string = '';
  profileHash: string = '';
}

export class ContextProjection {
  static profileHash(profile: ContextProfile, hash: HashProvider): string {
    return hash.sha256Hex(CanonicalJson.encode({
      provider: profile.provider,
      model: profile.model,
      protocol: profile.protocol,
      baseUrl: profile.baseUrl,
      endpointClass: profile.endpointClass,
      systemPrompt: profile.systemPrompt,
      fixedUiPrompt: profile.fixedUiPrompt,
      toolRegistryHash: profile.toolRegistryHash,
      supportsFilesApi: profile.supportsFilesApi,
      uploadAllImagesViaFilesApi: profile.uploadAllImagesViaFilesApi,
      imageFilesApiThresholdBytes: profile.imageFilesApiThresholdBytes,
      anthropicCompatibleBase64Only: profile.anthropicCompatibleBase64Only,
      accountScope: profile.accountScope,
    }));
  }

  static endpointKey(profile: ContextProfile, hash: HashProvider): string {
    return hash.sha256Hex(CanonicalJson.encode({
      provider: profile.provider,
      baseUrl: profile.baseUrl,
      protocol: profile.protocol,
      endpointClass: profile.endpointClass,
      accountScope: profile.accountScope,
    }));
  }

  static bindingKey(attachmentItemId: string, endpointKey: string): string {
    return attachmentItemId + '|' + endpointKey;
  }

  static findThread(state: ContextState, threadId: string): ContextThreadState | null {
    for (let i: number = 0; i < state.threads.length; i++) {
      if (state.threads[i].threadId === threadId) {
        return state.threads[i];
      }
    }
    return null;
  }

  static findItem(state: ContextState, itemId: string): ContextItem | null {
    for (let i: number = 0; i < state.items.length; i++) {
      if (state.items[i].itemId === itemId) {
        return state.items[i];
      }
    }
    return null;
  }

  static findCheckpoint(state: ContextState, checkpointId: string): ContextCheckpoint | null {
    for (let i: number = 0; i < state.checkpoints.length; i++) {
      if (state.checkpoints[i].checkpointId === checkpointId) {
        return state.checkpoints[i];
      }
    }
    return null;
  }

  static findAttachment(state: ContextState, attachmentItemId: string): ContextAttachment | null {
    for (let i: number = 0; i < state.attachments.length; i++) {
      if (state.attachments[i].attachmentItemId === attachmentItemId) {
        return state.attachments[i];
      }
    }
    return null;
  }

  static findBinding(state: ContextState, attachmentItemId: string, endpointKey: string): AttachmentFileBinding | null {
    const key: string = ContextProjection.bindingKey(attachmentItemId, endpointKey);
    for (let i: number = 0; i < state.bindings.length; i++) {
      if (ContextProjection.bindingKey(state.bindings[i].attachmentItemId, state.bindings[i].endpointKey) === key) {
        return state.bindings[i];
      }
    }
    return null;
  }

  static deliveryState(state: ContextState, threadId: string, itemId: string): string {
    for (let i: number = 0; i < state.itemDeliveries.length; i++) {
      const d = state.itemDeliveries[i];
      if (d.threadId === threadId && d.itemId === itemId) {
        return d.state;
      }
    }
    return '';
  }

  static effectiveDelivery(state: ContextState, threadId: string, item: ContextItem): string {
    const direct: string = ContextProjection.deliveryState(state, threadId, item.itemId);
    if (direct !== '') {
      return direct;
    }
    if (item.kind === 'attachment' && item.parentKind === 'user_message' && item.parentItemId !== '') {
      const parentState: string = ContextProjection.deliveryState(state, threadId, item.parentItemId);
      return parentState !== '' ? parentState : 'sampled';
    }
    return 'sampled';
  }

  // Raw path along fork lineage: parent path up to thread.baseSequence + own items after base.
  static pathRawItems(state: ContextState, threadId: string): ContextItem[] {
    const thread: ContextThreadState | null = ContextProjection.findThread(state, threadId);
    if (thread === null) {
      return [];
    }
    const out: ContextItem[] = [];
    if (thread.parentThreadId !== '' && thread.parentThreadId !== threadId) {
      const parentPath: ContextItem[] = ContextProjection.pathRawItems(state, thread.parentThreadId);
      for (let i: number = 0; i < parentPath.length; i++) {
        const it: ContextItem = parentPath[i];
        if (it.historySequence <= thread.baseSequence) {
          out.push(it);
        }
      }
    }
    const own: ContextItem[] = [];
    for (let i: number = 0; i < state.items.length; i++) {
      const it: ContextItem = state.items[i];
      if (it.ownerThreadId === threadId && it.historySequence > thread.baseSequence &&
        it.historySequence <= thread.headSequence && !it.installArtifact) {
        own.push(it);
      }
    }
    own.sort((a: ContextItem, b: ContextItem): number => a.historySequence - b.historySequence);
    for (let i: number = 0; i < own.length; i++) {
      out.push(own[i]);
    }
    return out;
  }

  static visibleItems(state: ContextState, threadId: string = ''): ContextItem[] {
    const tid: string = threadId !== '' ? threadId : state.activeThreadId;
    const thread: ContextThreadState | null = ContextProjection.findThread(state, tid);
    if (thread === null) {
      return [];
    }
    const raw: ContextItem[] = ContextProjection.pathRawItems(state, tid);
    if (thread.currentCheckpointId === '') {
      const outRaw: ContextItem[] = [];
      for (let i: number = 0; i < raw.length; i++) {
        if (ContextProjection.effectiveDelivery(state, tid, raw[i]) !== 'excluded') {
          outRaw.push(raw[i]);
        }
      }
      return outRaw;
    }
    const cp: ContextCheckpoint | null = ContextProjection.findCheckpoint(state, thread.currentCheckpointId);
    if (cp === null) {
      return raw;
    }
    const seen: Record<string, boolean> = {};
    const out: ContextItem[] = [];
    for (let i: number = 0; i < cp.replacementItemIds.length; i++) {
      const id: string = cp.replacementItemIds[i];
      if (seen[id] === true) {
        continue;
      }
      const it: ContextItem | null = ContextProjection.findItem(state, id);
      if (it !== null && ContextProjection.effectiveDelivery(state, tid, it) !== 'excluded') {
        seen[id] = true;
        out.push(it);
      }
    }
    for (let i: number = 0; i < raw.length; i++) {
      const it: ContextItem = raw[i];
      if (it.historySequence > cp.installedThroughSequence && seen[it.itemId] !== true &&
        ContextProjection.effectiveDelivery(state, tid, it) !== 'excluded') {
        seen[it.itemId] = true;
        out.push(it);
      }
    }
    return out;
  }

  static baseBlocks(profile: ContextProfile): Object[] {
    return [
      { role: 'system', name: 'base_instructions', text: profile.systemPrompt },
      { role: 'system', name: 'fixed_ui_mode', text: profile.fixedUiPrompt },
      { role: 'tools', toolRegistryHash: profile.toolRegistryHash, text: 'TOOL_SCHEMAS:' + profile.toolRegistryHash },
    ];
  }

  static attachmentBlock(state: ContextState, attItem: ContextItem, endpointKey: string): Object {
    const att: ContextAttachment | null = ContextProjection.findAttachment(state, attItem.itemId);
    if (att === null) {
      throw new Error('MISSING_ATTACHMENT_RECORD:' + attItem.itemId);
    }
    const binding: AttachmentFileBinding | null = ContextProjection.findBinding(state, attItem.itemId, endpointKey);
    if (binding === null) {
      throw new Error('MISSING_ATTACHMENT_BINDING:' + attItem.itemId);
    }
    if (binding.mode === 'file_id') {
      return { type: 'file', file_id: binding.fileId, name: att.name, mime: att.mime };
    }
    if (binding.mode === 'url') {
      return { type: 'image_url', url: binding.url };
    }
    if (binding.mode === 'base64_fallback') {
      // Binary is not stored in transcript; deterministic fallback rendering uses the content hash/binary file.
      return { type: 'image_base64_fallback', content_sha256: binding.contentHash, mime: att.mime };
    }
    throw new Error('INVALID_ATTACHMENT_BINDING_MODE:' + binding.mode);
  }

  static historyBlocks(state: ContextState, hash: HashProvider, threadId: string = ''): Object[] {
    const tid: string = threadId !== '' ? threadId : state.activeThreadId;
    const profile: ContextProfile = state.profile;
    const endpointKey: string = ContextProjection.endpointKey(profile, hash);
    const items: ContextItem[] = ContextProjection.visibleItems(state, tid);
    const attachmentsByParent: Record<string, ContextItem[]> = {};
    for (let i: number = 0; i < items.length; i++) {
      const it: ContextItem = items[i];
      if (it.kind === 'attachment') {
        const attRec: ContextAttachment | null = ContextProjection.findAttachment(state, it.itemId);
        if (attRec === null || attRec.kind !== 'image') {
          // Non-image attachments keep their parsed text inside the user message content;
          // they do not project as media parts.
          continue;
        }
        if (attachmentsByParent[it.parentItemId] === undefined) {
          attachmentsByParent[it.parentItemId] = [];
        }
        attachmentsByParent[it.parentItemId].push(it);
      }
    }
    const blocks: Object[] = [];
    for (let i: number = 0; i < items.length; i++) {
      const it: ContextItem = items[i];
      if (it.kind === 'attachment') {
        continue;
      }
      if (it.kind === 'user_message') {
        const atts: ContextItem[] = attachmentsByParent[it.itemId] !== undefined ? attachmentsByParent[it.itemId] : [];
        if (atts.length === 0) {
          blocks.push({ role: 'user', content: [{ type: 'text', text: it.text }] });
        } else {
          const parts: Object[] = [{ type: 'text', text: it.text }];
          for (let k: number = 0; k < atts.length; k++) {
            parts.push(ContextProjection.attachmentBlock(state, atts[k], endpointKey));
          }
          blocks.push({ role: 'user', content: parts });
        }
      } else if (it.kind === 'assistant_message') {
        const ab: Record<string, Object> = { role: 'assistant', text: it.text };
        if (it.reasoning !== '') { ab['reasoning'] = it.reasoning; }
        if (it.thinkingSignature !== '') { ab['thinkingSignature'] = it.thinkingSignature; }
        if (it.redactedThinking !== '') { ab['redactedThinking'] = it.redactedThinking; }
        if (it.reasoningItems !== '') { ab['reasoningItems'] = it.reasoningItems; }
        blocks.push(ab);
      } else if (it.kind === 'function_call') {
        blocks.push({ role: 'function_call', callUid: it.callUid, name: it.role, argsJson: it.text });
      } else if (it.kind === 'function_call_output') {
        const atts: ContextItem[] = attachmentsByParent[it.itemId] !== undefined ? attachmentsByParent[it.itemId] : [];
        const block: Record<string, Object> = { role: 'function_call_output', callUid: it.callUid, output: it.text, isError: it.isError };
        if (atts.length > 0) {
          const arr: Object[] = [];
          for (let k: number = 0; k < atts.length; k++) {
            arr.push(ContextProjection.attachmentBlock(state, atts[k], endpointKey));
          }
          block['attachments'] = arr;
        }
        blocks.push(block);
      } else if (it.kind === 'host_context') {
        blocks.push({
          role: 'user',
          content: [{
            type: 'text', text: it.text,
            hostContext: { channel: it.channel, seq: it.snapshotSeq },
          }],
        });
      } else if (it.kind === 'compaction_summary') {
        blocks.push({ role: 'user', content: [{ type: 'text', text: it.text, summary: true }] });
      } else if (it.kind === 'memory_context') {
        blocks.push({ role: 'user', content: [{ type: 'text', text: it.text, memory: true }] });
      } else {
        blocks.push({ role: it.role, kind: it.kind, text: it.text });
      }
    }
    return blocks;
  }

  // Pure composition of the deterministic framed request (no state mutation). Used for budget
  // evaluation/audit without consuming pending invalidation.
  static composeFrame(state: ContextState, hash: HashProvider, withHash: boolean = true): RequestFrame {
    const profileHash: string = ContextProjection.profileHash(state.profile, hash);
    const header: string = CanonicalJson.encode({
      version: 'v8-request-1',
      model: state.profile.model,
      protocol: state.profile.protocol,
      profileHash: profileHash,
    });
    const blocks: Object[] = ContextProjection.baseBlocks(state.profile)
      .concat(ContextProjection.historyBlocks(state, hash));
    const frames: string[] = [];
    for (let i: number = 0; i < blocks.length; i++) {
      frames.push(CanonicalJson.encode(blocks[i]));
    }
    const bytes: string = header + '\n' + frames.join('\n');
    // Budget evaluation only needs byte length; avoid hashing the whole frame on every step.
    const frameHash: string = withHash ? hash.sha256Hex(bytes) : '';
    const frame: RequestFrame = new RequestFrame();
    frame.bytes = bytes;
    frame.hash = frameHash;
    return frame;
  }

  // Build deterministic framed request bytes and enforce append-only prefix continuity.
  // explicitInvalidation ('compaction' | 'profile_change' | ...) is required when prefix is rewritten.
  static buildRequestFrame(state: ContextState, hash: HashProvider, explicitInvalidation: string = '', checkpointId: string = ''): RequestFrame {
    const profileHash: string = ContextProjection.profileHash(state.profile, hash);
    const frame: RequestFrame = ContextProjection.composeFrame(state, hash);
    const bytes: string = frame.bytes;
    const frameHash: string = frame.hash;

    if (state.lastRequestBytes !== '' && state.lastRequestBytes !== bytes) {
      const appendOnly: boolean = bytes.indexOf(state.lastRequestBytes) === 0;
      if (!appendOnly) {
        let reason: string = explicitInvalidation;
        let cpId: string = checkpointId;
        if (reason === '' && state.pendingInvalidationReason !== '') {
          reason = state.pendingInvalidationReason;
          cpId = state.pendingInvalidationCheckpointId;
        }
        if (reason === '') {
          throw new Error('CACHE_PREFIX_BROKEN');
        }
        const inv: CacheInvalidation = new CacheInvalidation();
        inv.reason = reason;
        inv.oldHash = state.lastRequestHash;
        inv.newHash = frameHash;
        inv.checkpointId = cpId;
        inv.profileHash = profileHash;
        state.invalidations.push(inv);
        state.pendingInvalidationReason = '';
        state.pendingInvalidationCheckpointId = '';
      }
    }
    state.lastRequestBytes = bytes;
    state.lastRequestHash = frameHash;
    state.lastProfileHash = profileHash;
    return frame;
  }
}
