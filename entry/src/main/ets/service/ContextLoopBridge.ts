// ContextLoopBridge: service-layer conversion from kernel loop projection to existing LoopMessage[].
// Keeps AgentLoopService protocol builders/Files API untouched; attachment bindings are projected
// as file_id / url / base64_fallback (binary fetched by host resolver, never stored in transcript).
import { LoopMessage } from './AgentLoopService';
import { ToolCallRecord } from '../model/ToolCallRecord';
import {
  ContextLoopProjection, LoopProjectionResult, ProjectedMessage, ProjectedAttachment, ProjectedToolCall,
} from '../context/ContextLoopProjection';
import { ContextState, HashProvider } from '../context/ContextTypes';
import { SummaryInputTrim } from '../context/ContextSummary';

export type ContextBinaryResolver = (attachmentItemId: string, contentSha256: string, fileRef: string) => string;

export class ContextLoopBridge {
  private static attachmentToUserImage(att: ProjectedAttachment, caption: string,
    resolver: ContextBinaryResolver | null): LoopMessage {
    if (att.mode === 'file_id') {
      return LoopMessage.userImage(caption, '', att.fileId, '', null, att.mime, att.name, true, null);
    }
    if (att.mode === 'url') {
      return LoopMessage.userImage(caption, '', '', att.url, null, att.mime, att.name, true, null);
    }
    if (att.mode === 'base64_fallback') {
      const dataUrl: string = resolver !== null ? resolver(att.attachmentItemId, att.contentSha256, att.fileRef) : '';
      if (dataUrl === '') {
        throw new Error('MISSING_ATTACHMENT_BYTES:' + att.attachmentItemId);
      }
      // imageUploadTried=true pins the fallback mode forever: never retry upload on later turns.
      return LoopMessage.userImage(caption, dataUrl, '', '', null, att.mime, att.name, true, null);
    }
    throw new Error('INVALID_ATTACHMENT_BINDING_MODE:' + att.mode);
  }

  static toLoopMessages(proj: LoopProjectionResult, resolver: ContextBinaryResolver | null): LoopMessage[] {
    const messages: LoopMessage[] = [];
    if (proj.systemPrompt !== '') {
      messages.push(LoopMessage.system(proj.systemPrompt));
    }
    for (let i: number = 0; i < proj.messages.length; i++) {
      const pm: ProjectedMessage = proj.messages[i];
      if (pm.role === 'assistant') {
        const calls: ToolCallRecord[] = [];
        for (let c: number = 0; c < pm.toolCalls.length; c++) {
          const tc: ProjectedToolCall = pm.toolCalls[c];
          const rec: ToolCallRecord = ToolCallRecord.of(tc.callUid, tc.name, tc.argsJson);
          rec.result = tc.outputFound ? tc.outputText : '[工具输出不可用]';
          rec.isError = tc.isError;
          rec.durationMs = 0;
          calls.push(rec);
        }
        const lm: LoopMessage = LoopMessage.assistant(pm.text, calls);
        lm.reasoning = pm.reasoning;
        lm.thinkingSignature = pm.thinkingSignature;
        lm.redactedThinking = pm.redactedThinking;
        lm.reasoningItems = pm.reasoningItems;
        lm.reasoningFromHistory = true;
        lm.sourceMessageId = pm.kind === 'assistant_message' ? pm.sourceItemId : '';
        messages.push(lm);
        for (let c: number = 0; c < pm.toolCalls.length; c++) {
          const tc: ProjectedToolCall = pm.toolCalls[c];
          for (let a: number = 0; a < tc.outputAttachments.length; a++) {
            const att: ProjectedAttachment = tc.outputAttachments[a];
            if (att.kind !== 'image') {
              continue;
            }
            const caption: string = '【视觉输入】工具 ' + tc.name + ' 返回了一张图片。\n' +
              '这是图片的真实像素内容(不是文字描述)。请直接分析图中元素、文字、布局与数据。';
            messages.push(ContextLoopBridge.attachmentToUserImage(att, caption, resolver));
          }
        }
      } else if (pm.kind === 'user_message') {
        const userMsg: LoopMessage = LoopMessage.user(pm.text);
        userMsg.sourceMessageId = pm.sourceItemId;
        messages.push(userMsg);
        for (let a: number = 0; a < pm.attachments.length; a++) {
          const att: ProjectedAttachment = pm.attachments[a];
          if (att.kind !== 'image') {
            continue;
          }
          const caption: string = '【用户上传的图片】' + att.name +
            '\n这是用户随本条消息发来的图片, 请结合图片内容处理当前请求。';
          messages.push(ContextLoopBridge.attachmentToUserImage(att, caption, resolver));
        }
      } else {
        // host_context / compaction_summary / memory_context / other: kernel text already carries prefix.
        const userMsg: LoopMessage = LoopMessage.user(pm.text);
        userMsg.sourceMessageId = pm.sourceItemId;
        if (pm.kind === 'host_context' || pm.kind === 'compaction_summary' || pm.kind === 'memory_context') {
          userMsg.contextProtected = true;
        }
        messages.push(userMsg);
      }
    }
    return messages;
  }

  // Trim oldest unprotected messages from the SUMMARY INPUT COPY on context overflow.
  // System + protected context (pinned memory / prior summary / host aggregate) are preserved.
  static trimOldestForSummaryOverflow(messages: LoopMessage[], fraction: number = 0.2): number {
    const protectedFlags: boolean[] = [];
    const systemFlags: boolean[] = [];
    for (let i: number = 0; i < messages.length; i++) {
      const m: LoopMessage = messages[i];
      systemFlags.push(m.role === 'system');
      protectedFlags.push(m.contextProtected === true);
    }
    const indices: number[] = SummaryInputTrim.selectDropIndices(protectedFlags, systemFlags, fraction);
    if (indices.length === 0) {
      return 0;
    }
    const drop: Record<number, boolean> = {};
    for (let i: number = 0; i < indices.length; i++) {
      drop[indices[i]] = true;
    }
    const kept: LoopMessage[] = [];
    for (let i: number = 0; i < messages.length; i++) {
      if (drop[i] !== true) {
        kept.push(messages[i]);
      }
    }
    messages.length = 0;
    for (let i: number = 0; i < kept.length; i++) {
      messages.push(kept[i]);
    }
    return indices.length;
  }

  static buildLoopMessages(state: ContextState, hash: HashProvider, threadId: string = '',
    resolver: ContextBinaryResolver | null = null): LoopMessage[] {
    return ContextLoopBridge.toLoopMessages(ContextLoopProjection.project(state, hash, threadId), resolver);
  }
}
