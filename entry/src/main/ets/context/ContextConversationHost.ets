// ContextConversationHost: HarmonyOS-side per-conversation kernel host.
// Owns the RDB-backed ContextSessionService, imports legacy Conversation.messages once (idempotently),
// stores legacy inline binaries in filesDir (never base64 in SQL/transcript), and rebuilds LoopMessage[].
import { common } from '@kit.AbilityKit';
import { fileIo } from '@kit.CoreFileKit';
import { ApiConfig } from '../model/ApiConfig';
import { Conversation } from '../model/Conversation';
import { Message } from '../model/Message';
import { Attachment } from '../model/Attachment';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { arrayBufferToBase64, dataUrlToArrayBuffer } from '../common/Utils';
import { ContextProfile, ContextState, ContextAttachment } from './ContextTypes';
import { Sha256HashProvider, ContextSha256 } from './ContextSha256';
import { ContextRdbDriver } from './ContextRdbDriver';
import { ContextActor, CommandOutcome } from './ContextActor';
import { ContextSessionService } from './ContextSessionService';
import { ContextProjection } from './ContextProjection';
import {
  LegacyMessageView, LegacyAttachmentView, LegacyToolCallView, LegacyBinarySink, StoredLegacyBinary,
} from './ContextLegacyIngest';
import { ContextLoopBridge } from '../service/ContextLoopBridge';
import { LoopMessage } from '../service/AgentLoopService';

const ATTACHMENT_DIR: string = 'context_attachments';

class FileLegacyBinarySink extends LegacyBinarySink {
  private baseDir: string;

  constructor(baseDir: string) {
    super();
    this.baseDir = baseDir;
  }

  private ensureDir(dir: string): void {
    try {
      if (!fileIo.accessSync(dir)) {
        fileIo.mkdirSync(dir, true);
      }
    } catch (e) {
      try {
        fileIo.mkdirSync(dir, true);
      } catch (e2) {
        throw new Error('ATTACHMENT_STORE_DIR_FAILED:' + dir);
      }
    }
  }

  private fileExists(abs: string): boolean {
    try {
      return fileIo.accessSync(abs);
    } catch (e) {
      return false;
    }
  }

  storeDataUrl(name: string, mime: string, dataUrl: string): StoredLegacyBinary {
    const buf: ArrayBuffer | null = dataUrlToArrayBuffer(dataUrl);
    if (buf === null) {
      throw new Error('INVALID_LEGACY_DATA_URL:' + name);
    }
    const bytes: Uint8Array = new Uint8Array(buf);
    const contentHash: string = ContextSha256.hexOfBytes(bytes);
    const dir: string = this.baseDir + '/' + ATTACHMENT_DIR;
    this.ensureDir(dir);
    const rel: string = contentHash + '.bin';
    const abs: string = dir + '/' + rel;
    if (!this.fileExists(abs)) {
      const file: fileIo.File = fileIo.openSync(abs,
        fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
      try {
        fileIo.writeSync(file.fd, buf);
      } finally {
        fileIo.closeSync(file.fd);
      }
    }
    const out: StoredLegacyBinary = new StoredLegacyBinary();
    out.contentHash = contentHash;
    out.fileRef = ATTACHMENT_DIR + '/' + rel;
    out.byteLength = bytes.byteLength;
    return out;
  }
}

export class ContextConversationHost {
  private context: common.UIAbilityContext;
  private convId: string;
  private safeConvId: string;
  private apiConfig: ApiConfig;
  private hash: Sha256HashProvider;
  private driver: ContextRdbDriver;
  private actor: ContextActor;
  service: ContextSessionService;
  profile: ContextProfile;
  private txnSeq: number = 0;

  constructor(context: common.UIAbilityContext, convId: string, apiConfig: ApiConfig, profile: ContextProfile) {
    this.context = context;
    this.convId = convId;
    this.safeConvId = convId.replace(/[^A-Za-z0-9_]/g, '_');
    this.apiConfig = apiConfig;
    this.profile = profile;
    this.hash = new Sha256HashProvider();
    const dbName: string = 'guncat_ctx_' + this.safeConvId;
    this.driver = new ContextRdbDriver(context, dbName);
    this.actor = new ContextActor(this.driver, this.hash, 1);
    this.service = new ContextSessionService(this.actor, this.hash, profile);
    const initOut: CommandOutcome = this.service.initSession('init:' + this.safeConvId, profile);
    if (!initOut.ok) {
      throw new Error('CONTEXT_INIT_FAILED:' + initOut.message);
    }
    this.syncProfile(profile);
  }

  nextTxn(prefix: string): string {
    this.txnSeq++;
    return this.safeConvId + ':' + prefix + ':' + this.txnSeq.toString() + ':' + Date.now().toString();
  }

  getState(): ContextState {
    return this.service.getState();
  }

  // Profile hash is immutable per endpoint/model/prompt/tools; change records explicit 'profile_change'
  // invalidation when a previous request frame exists.
  syncProfile(profile: ContextProfile): CommandOutcome {
    this.profile = profile;
    this.apiConfig = this.apiConfig;
    return this.service.updateProfile(this.nextTxn('profile'), profile);
  }

  getApiConfig(): ApiConfig {
    return this.apiConfig;
  }

  private static attachmentView(att: Attachment): LegacyAttachmentView {
    const view: LegacyAttachmentView = new LegacyAttachmentView();
    view.name = att.name;
    view.parsedText = att.parsedText;
    view.type = att.type;
    view.dataUrl = att.dataUrl;
    view.fileId = att.fileId;
    view.fileUploadTried = att.fileUploadTried;
    return view;
  }

  private static toolCallView(call: ToolCallRecord): LegacyToolCallView {
    const view: LegacyToolCallView = new LegacyToolCallView();
    view.id = call.id;
    view.name = call.name;
    view.argsJson = call.argsJson;
    view.result = call.result;
    view.isError = call.isError;
    return view;
  }

  static toLegacyMessages(messages: Message[]): LegacyMessageView[] {
    const out: LegacyMessageView[] = [];
    for (let i: number = 0; i < messages.length; i++) {
      const m: Message = messages[i];
      const v: LegacyMessageView = new LegacyMessageView();
      v.id = m.id;
      v.role = m.role;
      v.content = m.content;
      v.reasoning = m.reasoning;
      v.thinkingSignature = m.thinkingSignature;
      v.redactedThinking = m.redactedThinking;
      v.reasoningItems = m.reasoningItems;
      for (let a: number = 0; a < m.attachments.length; a++) {
        v.attachments.push(ContextConversationHost.attachmentView(m.attachments[a]));
      }
      for (let c: number = 0; c < m.toolCalls.length; c++) {
        v.toolCalls.push(ContextConversationHost.toolCallView(m.toolCalls[c]));
      }
      out.push(v);
    }
    return out;
  }

  // Idempotent: only messages/changes not yet present in kernel state are imported.
  ingestConversation(conv: Conversation): CommandOutcome {
    const views: LegacyMessageView[] = ContextConversationHost.toLegacyMessages(conv.messages);
    const sink: FileLegacyBinarySink = new FileLegacyBinarySink(this.context.filesDir);
    const out: CommandOutcome = this.service.ingestConversation(this.nextTxn('ingest'), views, sink);
    if (!out.ok) {
      throw new Error('LEGACY_INGEST_FAILED:' + out.message);
    }
    return out;
  }

  private readAttachmentDataUrl(attachmentItemId: string, contentSha256: string, fileRef: string): string {
    if (fileRef === '') {
      return '';
    }
    const abs: string = this.context.filesDir + '/' + fileRef;
    let exists: boolean = false;
    try {
      exists = fileIo.accessSync(abs);
    } catch (e) {
      exists = false;
    }
    if (!exists) {
      return '';
    }
    let mime: string = 'image/png';
    const atts: ContextAttachment[] = this.service.getState().attachments;
    for (let i: number = 0; i < atts.length; i++) {
      if (atts[i].attachmentItemId === attachmentItemId && atts[i].mime !== '') {
        mime = atts[i].mime;
        break;
      }
    }
    const size: number = fileIo.statSync(abs).size;
    const file: fileIo.File = fileIo.openSync(abs, fileIo.OpenMode.READ_ONLY);
    let buf: ArrayBuffer = new ArrayBuffer(size);
    try {
      if (size > 0) {
        fileIo.readSync(file.fd, buf, { offset: 0 });
      }
    } finally {
      fileIo.closeSync(file.fd);
    }
    return 'data:' + mime + ';base64,' + arrayBufferToBase64(buf);
  }

  // Import pending legacy messages then build the model-visible LoopMessage[] from kernel projection.
  buildLoopMessages(conv: Conversation): LoopMessage[] {
    this.ingestConversation(conv);
    const self: ContextConversationHost = this;
    const resolver = (attachmentItemId: string, contentSha256: string, fileRef: string): string => {
      return self.readAttachmentDataUrl(attachmentItemId, contentSha256, fileRef);
    };
    return ContextLoopBridge.buildLoopMessages(this.service.getState(), this.hash,
      this.service.getState().activeThreadId, resolver);
  }

  appendHostContext(channel: string, rawText: string): CommandOutcome {
    return this.service.appendHostContext(this.nextTxn('host'), channel, rawText);
  }

  requestFrameJson(): string {
    return this.service.requestFrameJson();
  }

  requestFrameHash(): string {
    return this.service.requestFrameHash();
  }
}
