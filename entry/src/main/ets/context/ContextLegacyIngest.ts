// ContextLegacyIngest: one-time/incremental import of legacy Conversation.messages into the v8 kernel.
// Pure logic: host supplies a binary sink for legacy inline data URLs (so base64 never enters transcript/DB).
// Preserves legacy reasoning payloads, tool-call ids/results (empty result => interrupted marker),
// attachment semantics (existing file_id reused; http URL direct; others pinned base64_fallback).
import { ContextState, ContextItem, ContextProfile, HashProvider, AttachmentFileBinding } from './ContextTypes';
import { ContextStateOps, AppendResult } from './ContextStateOps';
import { ContextProjection } from './ContextProjection';

export class LegacyAttachmentView {
  name: string = '';
  parsedText: string = '';
  type: string = 'file'; // image | file | ...
  dataUrl: string = '';
  fileId: string = '';
  fileUploadTried: boolean = false;
}

export class LegacyToolCallView {
  id: string = '';
  name: string = '';
  argsJson: string = '';
  result: string = '';
  isError: boolean = false;
}

export class LegacyMessageView {
  id: string = '';
  role: string = 'user';
  content: string = '';
  reasoning: string = '';
  thinkingSignature: string = '';
  redactedThinking: string = '';
  reasoningItems: string = '';
  attachments: LegacyAttachmentView[] = [];
  toolCalls: LegacyToolCallView[] = [];
}

export class StoredLegacyBinary {
  contentHash: string = '';
  fileRef: string = '';
  byteLength: number = 0;
}

// Host adapter writes legacy inline binary (data URL) to attachment file store and returns hash + fileRef.
export class LegacyBinarySink {
  storeDataUrl(name: string, mime: string, dataUrl: string): StoredLegacyBinary {
    throw new Error('LEGACY_BINARY_SINK_NOT_CONFIGURED');
  }
}

export class LegacyIngestResult {
  ingestedMessages: number = 0;
  skippedMessages: number = 0;
  userItems: number = 0;
  assistantItems: number = 0;
  toolCalls: number = 0;
  toolOutputs: number = 0;
  imageAttachments: number = 0;
  fileAttachments: number = 0;
  bindingsRegistered: number = 0;
  interruptedToolCalls: number = 0;
}

export class ContextLegacyIngest {
  private static mimeFromDataUrl(dataUrl: string): string {
    if (dataUrl.startsWith('data:')) {
      const semi: number = dataUrl.indexOf(';');
      if (semi > 5) {
        return dataUrl.substring(5, semi);
      }
    }
    return 'image/png';
  }

  private static isHttpUrl(value: string): boolean {
    return value.startsWith('http://') || value.startsWith('https://');
  }

  private static collectSeenRefs(state: ContextState): Record<string, boolean> {
    const seen: Record<string, boolean> = {};
    for (let i: number = 0; i < state.importedLegacyRefs.length; i++) {
      seen[state.importedLegacyRefs[i]] = true;
    }
    for (let i: number = 0; i < state.items.length; i++) {
      if (state.items[i].legacyRef !== '') {
        seen[state.items[i].legacyRef] = true;
      }
    }
    return seen;
  }

  static ingestConversation(state: ContextState, messages: LegacyMessageView[], hash: HashProvider,
    sink: LegacyBinarySink | null): LegacyIngestResult {
    const res: LegacyIngestResult = new LegacyIngestResult();
    if (state.profile === null) {
      throw new Error('NO_PROFILE');
    }
    if (state.threads.length === 0) {
      throw new Error('NO_THREAD');
    }
    const profile: ContextProfile = state.profile;
    const endpointKey: string = ContextProjection.endpointKey(profile, hash);
    const seen: Record<string, boolean> = ContextLegacyIngest.collectSeenRefs(state);

    for (let mi: number = 0; mi < messages.length; mi++) {
      const msg: LegacyMessageView = messages[mi];
      const msgRef: string = msg.id !== '' ? 'legacy:' + msg.id : 'legacy:idx_' + mi.toString();
      if (seen[msgRef] === true) {
        res.skippedMessages++;
        continue;
      }
      if (msg.role === 'user') {
        let hasImage: boolean = false;
        for (let ai: number = 0; ai < msg.attachments.length; ai++) {
          const a: LegacyAttachmentView = msg.attachments[ai];
          if (a.type === 'image' && (a.dataUrl !== '' || a.fileId !== '')) {
            hasImage = true;
          }
        }
        if (msg.content === '' && !hasImage) {
          res.skippedMessages++;
          continue;
        }
        const uItem: ContextItem = ContextStateOps.appendUserMessage(state, msg.content);
        uItem.legacyRef = msgRef;
        res.userItems++;
        seen[msgRef] = true;
        ContextStateOps.recordLegacyIdentity(state, msgRef);
        res.ingestedMessages++;
        for (let ai: number = 0; ai < msg.attachments.length; ai++) {
          const a: LegacyAttachmentView = msg.attachments[ai];
          if (a.type !== 'image') {
            // Legacy text extraction already lives inside content; keep metadata only, no media binding.
            const fItem: ContextItem = ContextStateOps.appendAttachment(state, uItem.itemId, 'user_message', ai,
              a.name, 'text/plain', 'file', 'legacy', hash.sha256Hex(a.parsedText), a.parsedText.length, '');
            fItem.legacyRef = msgRef + ':att:' + ai.toString();
            fItem.parsedText = a.parsedText;
            res.fileAttachments++;
            continue;
          }
          if (a.dataUrl === '' && a.fileId === '') {
            continue;
          }
          let mime: string = ContextLegacyIngest.mimeFromDataUrl(a.dataUrl);
          let contentHash: string = '';
          let fileRef: string = '';
          let byteLength: number = 0;
          let mode: string = '';
          let bindingFileId: string = '';
          let bindingUrl: string = '';
          if (a.fileId !== '') {
            mode = 'file_id';
            bindingFileId = a.fileId;
            if (a.dataUrl.startsWith('data:') && sink !== null) {
              const storedLegacy: StoredLegacyBinary = sink.storeDataUrl(a.name, mime, a.dataUrl);
              contentHash = storedLegacy.contentHash;
              fileRef = storedLegacy.fileRef;
              byteLength = storedLegacy.byteLength;
            } else {
              contentHash = hash.sha256Hex(a.dataUrl !== '' ? a.dataUrl : 'file_id:' + a.fileId);
              fileRef = '';
            }
          } else if (ContextLegacyIngest.isHttpUrl(a.dataUrl)) {
            mode = 'url';
            bindingUrl = a.dataUrl;
            contentHash = hash.sha256Hex(a.dataUrl);
            fileRef = '';
          } else if (a.dataUrl.startsWith('data:')) {
            mode = 'base64_fallback';
            if (sink === null) {
              throw new Error('MISSING_LEGACY_BINARY_SINK:' + msgRef);
            }
            const stored: StoredLegacyBinary = sink.storeDataUrl(a.name, mime, a.dataUrl);
            contentHash = stored.contentHash;
            fileRef = stored.fileRef;
            byteLength = stored.byteLength;
          } else {
            // Unknown non-file reference: skip rather than fabricate a binding.
            continue;
          }
          const attItem: ContextItem = ContextStateOps.appendAttachment(state, uItem.itemId, 'user_message', ai,
            a.name, mime, 'image', 'legacy', contentHash, byteLength, fileRef);
          attItem.legacyRef = msgRef + ':att:' + ai.toString();
          ContextStateOps.registerAttachmentBinding(state, attItem.itemId, endpointKey, mode,
            bindingFileId, bindingUrl, contentHash, 'legacy_ingest');
          res.imageAttachments++;
          res.bindingsRegistered++;
        }
      } else if (msg.role === 'assistant') {
        const hasCalls: boolean = msg.toolCalls.length > 0;
        if (msg.content === '' && !hasCalls && msg.reasoning === '') {
          res.skippedMessages++;
          continue;
        }
        const aItem: ContextItem = ContextStateOps.appendAssistantMessage(state, msg.content,
          msg.reasoning, msg.thinkingSignature, msg.redactedThinking, msg.reasoningItems);
        aItem.legacyRef = msgRef;
        res.assistantItems++;
        seen[msgRef] = true;
        ContextStateOps.recordLegacyIdentity(state, msgRef);
        res.ingestedMessages++;
        if (hasCalls) {
          const batchId: string = 'legacy_' + (msg.id !== '' ? msg.id : 'idx_' + mi.toString());
          const callUids: string[] = [];
          const outTexts: string[] = [];
          const outErrors: boolean[] = [];
          for (let ci: number = 0; ci < msg.toolCalls.length; ci++) {
            const tc: LegacyToolCallView = msg.toolCalls[ci];
            const fallbackUid: string = batchId + ':' + ci.toString();
            const callUid: string = tc.id !== '' ? tc.id : fallbackUid;
            const callItem: ContextItem = ContextStateOps.appendToolCall(state, batchId, ci, tc.name,
              tc.argsJson, callUid);
            callItem.legacyRef = msgRef + ':call:' + ci.toString();
            callUids.push(callUid);
            if (tc.result === '') {
              outTexts.push('(执行被中断, 无结果)');
              outErrors.push(true);
              res.interruptedToolCalls++;
            } else {
              outTexts.push(tc.result);
              outErrors.push(tc.isError);
            }
            res.toolCalls++;
          }
          for (let ci: number = 0; ci < callUids.length; ci++) {
            const outItem: ContextItem = ContextStateOps.appendToolOutput(state, callUids[ci], outTexts[ci], outErrors[ci]);
            outItem.legacyRef = msgRef + ':out:' + ci.toString();
            res.toolOutputs++;
          }
        }
      } else {
        res.skippedMessages++;
      }
    }
    return res;
  }
}
