// ContextLoopProjection: pure, protocol-neutral adapter from kernel visible history to loop messages.
// Preserves reasoning payloads (DeepSeek reasoning_content / Anthropic signatures / Responses items),
// groups function_call items with their outputs by callUid, and exposes immutable attachment bindings
// (file_id / url / base64_fallback) without ever reading base64 from transcript storage.
// No HarmonyOS imports; the service-layer bridge converts ProjectedMessage into LoopMessage.
import {
  ContextState, ContextProfile, ContextItem, ContextAttachment, AttachmentFileBinding, HashProvider,
} from './ContextTypes.ts';
import { ContextProjection } from './ContextProjection.ts';

export class ProjectedAttachment {
  attachmentItemId: string = '';
  mode: string = ''; // file_id | url | base64_fallback
  fileId: string = '';
  url: string = '';
  contentSha256: string = '';
  name: string = '';
  mime: string = '';
  kind: string = ''; // image | file
  fileRef: string = '';
  byteLength: number = 0;
}

export class ProjectedToolCall {
  callUid: string = '';
  name: string = '';
  argsJson: string = '';
  outputText: string = '';
  outputFound: boolean = false;
  isError: boolean = false;
  outputAttachments: ProjectedAttachment[] = [];
}

export class ProjectedMessage {
  role: string = 'user'; // user | assistant
  kind: string = 'text'; // user_message | assistant_message | host_context | summary | memory | other
  text: string = '';
  sourceItemId: string = '';
  channel: string = '';
  reasoning: string = '';
  thinkingSignature: string = '';
  redactedThinking: string = '';
  reasoningItems: string = '';
  toolCalls: ProjectedToolCall[] = [];
  attachments: ProjectedAttachment[] = [];
}

export class LoopProjectionResult {
  systemPrompt: string = '';
  messages: ProjectedMessage[] = [];
}

export class ContextLoopProjection {
  private static projectAttachment(state: ContextState, attItem: ContextItem, endpointKey: string): ProjectedAttachment {
    const out: ProjectedAttachment = new ProjectedAttachment();
    const att: ContextAttachment | null = ContextProjection.findAttachment(state, attItem.itemId);
    if (att === null) {
      throw new Error('MISSING_ATTACHMENT_RECORD:' + attItem.itemId);
    }
    const binding: AttachmentFileBinding | null = ContextProjection.findBinding(state, attItem.itemId, endpointKey);
    if (binding === null) {
      throw new Error('MISSING_ATTACHMENT_BINDING:' + attItem.itemId);
    }
    out.attachmentItemId = attItem.itemId;
    out.mode = binding.mode;
    out.fileId = binding.fileId;
    out.url = binding.url;
    out.contentSha256 = binding.contentHash !== '' ? binding.contentHash : att.sha256;
    out.name = att.name;
    out.mime = att.mime;
    out.kind = att.kind;
    out.fileRef = att.fileRef;
    out.byteLength = att.byteLength;
    return out;
  }

  private static attachmentsFor(state: ContextState, byParent: Record<string, ContextItem[]>,
    parentId: string, endpointKey: string): ProjectedAttachment[] {
    const out: ProjectedAttachment[] = [];
    const list: ContextItem[] | undefined = byParent[parentId];
    if (list === undefined) {
      return out;
    }
    for (let i: number = 0; i < list.length; i++) {
      const rec: ContextAttachment | null = ContextProjection.findAttachment(state, list[i].itemId);
      if (rec === null || rec.kind !== 'image') {
        continue;
      }
      out.push(ContextLoopProjection.projectAttachment(state, list[i], endpointKey));
    }
    return out;
  }

  static project(state: ContextState, hash: HashProvider, threadId: string = ''): LoopProjectionResult {
    const res: LoopProjectionResult = new LoopProjectionResult();
    if (state.profile === null) {
      return res;
    }
    const profile: ContextProfile = state.profile;
    res.systemPrompt = profile.systemPrompt;
    const endpointKey: string = ContextProjection.endpointKey(profile, hash);
    const items: ContextItem[] = ContextProjection.visibleItems(state, threadId);

    const byParent: Record<string, ContextItem[]> = {};
    const outputs: Record<string, ContextItem> = {};
    for (let i: number = 0; i < items.length; i++) {
      const it: ContextItem = items[i];
      if (it.kind === 'attachment') {
        if (byParent[it.parentItemId] === undefined) {
          byParent[it.parentItemId] = [];
        }
        byParent[it.parentItemId].push(it);
      } else if (it.kind === 'function_call_output' && outputs[it.callUid] === undefined) {
        outputs[it.callUid] = it;
      }
    }

    const consumed: Record<string, boolean> = {};
    for (let i: number = 0; i < items.length; i++) {
      const it: ContextItem = items[i];
      if (it.kind === 'attachment' || consumed[it.itemId] === true) {
        continue;
      }
      if (it.kind === 'user_message') {
        const msg: ProjectedMessage = new ProjectedMessage();
        msg.role = 'user';
        msg.kind = 'user_message';
        msg.text = it.text;
        msg.sourceItemId = it.itemId;
        msg.attachments = ContextLoopProjection.attachmentsFor(state, byParent, it.itemId, endpointKey);
        res.messages.push(msg);
      } else if (it.kind === 'assistant_message') {
        const msg: ProjectedMessage = new ProjectedMessage();
        msg.role = 'assistant';
        msg.kind = 'assistant_message';
        msg.text = it.text;
        msg.sourceItemId = it.itemId;
        msg.reasoning = it.reasoning;
        msg.thinkingSignature = it.thinkingSignature;
        msg.redactedThinking = it.redactedThinking;
        msg.reasoningItems = it.reasoningItems;
        let j: number = i + 1;
        while (j < items.length && items[j].kind === 'function_call') {
          const callItem: ContextItem = items[j];
          consumed[callItem.itemId] = true;
          const tc: ProjectedToolCall = new ProjectedToolCall();
          tc.callUid = callItem.callUid;
          tc.name = callItem.role;
          tc.argsJson = callItem.text;
          const outItem: ContextItem | undefined = outputs[callItem.callUid];
          if (outItem !== undefined && consumed[outItem.itemId] !== true) {
            consumed[outItem.itemId] = true;
            tc.outputFound = true;
            tc.outputText = outItem.text;
            tc.isError = outItem.isError;
            tc.outputAttachments = ContextLoopProjection.attachmentsFor(state, byParent, outItem.itemId, endpointKey);
          }
          msg.toolCalls.push(tc);
          j++;
        }
        if (msg.text !== '' || msg.toolCalls.length > 0 || msg.reasoning !== '' || msg.reasoningItems !== '') {
          res.messages.push(msg);
        }
      } else if (it.kind === 'function_call' || it.kind === 'function_call_output') {
        // Orphan calls/outputs past a checkpoint boundary carry no protocol-valid partner; skip
        // rather than emitting an invalid standalone tool message.
        continue;
      } else if (it.kind === 'host_context' || it.kind === 'compaction_summary' || it.kind === 'memory_context') {
        const msg: ProjectedMessage = new ProjectedMessage();
        msg.role = 'user';
        msg.kind = it.kind;
        msg.text = it.text;
        msg.sourceItemId = it.itemId;
        msg.channel = it.channel;
        res.messages.push(msg);
      } else {
        const msg: ProjectedMessage = new ProjectedMessage();
        msg.role = it.role === 'assistant' ? 'assistant' : 'user';
        msg.kind = 'other';
        msg.text = it.text;
        msg.sourceItemId = it.itemId;
        if (msg.text !== '') {
          res.messages.push(msg);
        }
      }
    }
    return res;
  }
}
