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
import { ContextProfile, ContextState, ContextItem, ContextAttachment, AttachmentFileBinding, HostContextSnapshot, RUNTIME_SNAPSHOT_PREFIX, PROJECT_INSTRUCTIONS_PREFIX } from './ContextTypes';
import { CompleteResponse, ToolCallRequest, SummaryResponse } from './ContextKernel';
import { FileUploadService } from '../service/FileUploadService';
import { LLMProtocol } from '../common/LLMProtocol';
import { ToolImageAttachment } from '../service/AgentLoopService';
import { Sha256HashProvider, ContextSha256 } from './ContextSha256';
import { ContextRdbDriver } from './ContextRdbDriver';
import { ContextActor, CommandOutcome } from './ContextActor';
import { ContextSessionService } from './ContextSessionService';
import { ContextProjection } from './ContextProjection';
import { BudgetLedger, BudgetEvaluation } from './ContextSummary';
import { ContextStorageGuard, StorageReport, STORAGE_BUDGET_BYTES } from './ContextStorage';
import { ContextSqlStore, ArchivePurgeResult } from './ContextSqlStore';
import {
  LegacyMessageView, LegacyAttachmentView, LegacyToolCallView, LegacyBinarySink, StoredLegacyBinary,
} from './ContextLegacyIngest';
import { ContextLoopBridge } from '../service/ContextLoopBridge';
import { LoopMessage } from '../service/AgentLoopService';

const ATTACHMENT_DIR: string = 'context_attachments';

class FileLegacyBinarySink extends LegacyBinarySink {
  private baseDir: string;
  private scope: string;

  constructor(baseDir: string, scope: string = '') {
    super();
    this.baseDir = baseDir;
    this.scope = scope;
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

  // Atomic content-addressed write: write to a sibling temp file, fsync/close, then rename over the
  // final name. An existing final file is reused only when its size matches the expected byte length;
  // a killed/partial previous write can never be trusted as valid.
  storeBytes(name: string, buf: ArrayBuffer): StoredLegacyBinary {
    const bytes: Uint8Array = new Uint8Array(buf);
    const contentHash: string = ContextSha256.hexOfBytes(bytes);
    const dir: string = this.baseDir + '/' + ATTACHMENT_DIR + (this.scope !== '' ? '/' + this.scope : '');
    this.ensureDir(dir);
    const rel: string = contentHash + '.bin';
    const abs: string = dir + '/' + rel;
    let validExisting: boolean = false;
    if (this.fileExists(abs)) {
      try {
        validExisting = fileIo.statSync(abs).size === bytes.byteLength;
      } catch (e) {
        validExisting = false;
      }
    }
    if (!validExisting) {
      const tmpAbs: string = abs + '.tmp.' + Date.now().toString() + '.' +
        Math.floor(Math.random() * 1000000).toString();
      let fd: number = -1;
      let published: boolean = false;
      try {
        const file: fileIo.File = fileIo.openSync(tmpAbs,
          fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
        fd = file.fd;
        if (bytes.byteLength > 0) {
          fileIo.writeSync(fd, buf);
        }
        fileIo.closeSync(fd);
        fd = -1;
        if (fileIo.statSync(tmpAbs).size !== bytes.byteLength) {
          throw new Error('ATTACHMENT_WRITE_SHORT:' + name);
        }
        try {
          if (this.fileExists(abs)) {
            fileIo.unlinkSync(abs);
          }
        } catch (e) {
          // an unremovable stale target will be surfaced by rename below
        }
        fileIo.renameSync(tmpAbs, abs);
        published = true;
      } catch (e) {
        if (fd >= 0) {
          try {
            fileIo.closeSync(fd);
          } catch (closeErr) {
            // best-effort close before cleanup
          }
        }
        throw e as Error;
      } finally {
        if (!published) {
          try {
            if (this.fileExists(tmpAbs)) {
              fileIo.unlinkSync(tmpAbs);
            }
          } catch (cleanupErr) {
            // orphan temp file is harmless and never referenced
          }
        }
      }
    }
    const out: StoredLegacyBinary = new StoredLegacyBinary();
    out.contentHash = contentHash;
    out.fileRef = ATTACHMENT_DIR + '/' + (this.scope !== '' ? this.scope + '/' : '') + rel;
    out.byteLength = bytes.byteLength;
    return out;
  }

  storeDataUrl(name: string, mime: string, dataUrl: string): StoredLegacyBinary {
    const buf: ArrayBuffer | null = dataUrlToArrayBuffer(dataUrl);
    if (buf === null) {
      throw new Error('INVALID_LEGACY_DATA_URL:' + name);
    }
    return this.storeBytes(name, buf);
  }
}

export class HostBudget {
  rawEstimateTokens: number = 0;
  calibratedEstimateTokens: number = 0;
  effectiveEstimateTokens: number = 0;
  calibrationRatio: number = 1;
  thresholdTokens: number = 0;
  hardLimitTokens: number = 0;
  needsCompact: boolean = false;
  overHard: boolean = false;
  supported: boolean = true;
  code: string = '';
}

export class HostPlan {
  ok: boolean = false;
  code: string = '';
  status: string = '';
  attemptId: string = '';
  batchId: string = '';
  callUids: string[] = [];
  checkpointId: string = '';
  pinId: string = '';
  appended: boolean = false;
  changed: boolean = false;
  ingestedMessages: number = 0;
  skippedMessages: number = 0;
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
  // Attachment-directory totals require fileIo.statSync per file; cache and invalidate only when
  // binaries actually change instead of walking the directory on every kernel command.
  private attachmentBytesCache: number = -1;

  constructor(context: common.UIAbilityContext, convId: string, apiConfig: ApiConfig, profile: ContextProfile) {
    this.context = context;
    this.convId = convId;
    this.safeConvId = convId.replace(/[^A-Za-z0-9_]/g, '_');
    this.apiConfig = apiConfig;
    this.profile = profile;
    this.hash = new Sha256HashProvider();
    const dbName: string = 'guncat_ctx_' + this.safeConvId;
    this.driver = new ContextRdbDriver(context, dbName);
    const externalBytesFn = (): number => {
      return this.attachmentStoreBytes();
    };
    this.actor = new ContextActor(this.driver, this.hash, 1, 0, externalBytesFn);
    this.service = new ContextSessionService(this.actor, this.hash, profile);
    // Existing session: avoid a redundant init transaction (and digest/SQL sync on UI thread).
    if (this.service.getState().threads.length === 0) {
      const initOut: CommandOutcome = this.service.initSession('init:' + this.safeConvId, profile);
      if (!initOut.ok) {
        throw new Error('CONTEXT_INIT_FAILED:' + initOut.message);
      }
    }
    this.syncProfile(profile);
    this.recoverStaleStateIfNeeded();
  }

  private recoverStaleStateIfNeeded(): void {
    const st: ContextState = this.service.getState();
    let stale: boolean = false;
    for (let i: number = 0; i < st.attempts.length; i++) {
      const s: string = st.attempts[i].state;
      if (s === 'prepared' || s === 'armed' || s === 'delivery_unknown' || s === 'cancelled_unknown') {
        stale = true;
        break;
      }
    }
    if (!stale) {
      for (let i: number = 0; i < st.toolBatches.length; i++) {
        if (st.toolBatches[i].state === 'open') {
          stale = true;
          break;
        }
      }
    }
    if (stale) {
      const out: CommandOutcome = this.service.recoverAfterRestart(this.nextTxn('recover'));
      if (!out.ok) {
        throw new Error('CONTEXT_RECOVERY_FAILED:' + out.message);
      }
    }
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
    // No-op profile sync was issuing a full actor transaction every time the host refreshed config.
    const current: ContextProfile = this.service.getState().profile;
    if (JSON.stringify(current) === JSON.stringify(profile)) {
      const unchanged: CommandOutcome = new CommandOutcome();
      unchanged.ok = true;
      unchanged.committed = false;
      return unchanged;
    }
    return this.service.updateProfile(this.nextTxn('profile'), profile);
  }

  updateConfig(apiConfig: ApiConfig, profile: ContextProfile): void {
    this.apiConfig = apiConfig;
    this.syncProfile(profile);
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
    const sink: FileLegacyBinarySink = new FileLegacyBinarySink(this.context.filesDir, this.safeConvId);
    const out: CommandOutcome = this.service.ingestConversation(this.nextTxn('ingest'), views, sink);
    this.attachmentBytesCache = -1;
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

  // Build model-visible LoopMessage[] purely from kernel state (no conv.messages ingestion).
  // Used inside a live run where steer/user inputs are recorded explicitly at safe boundaries.
  projectLoopMessages(): LoopMessage[] {
    const self: ContextConversationHost = this;
    const resolver = (attachmentItemId: string, contentSha256: string, fileRef: string): string => {
      return self.readAttachmentDataUrl(attachmentItemId, contentSha256, fileRef);
    };
    return ContextLoopBridge.buildLoopMessages(this.service.getState(), this.hash,
      this.service.getState().activeThreadId, resolver);
  }

  // Import pending legacy messages then build the model-visible LoopMessage[] from kernel projection.
  buildLoopMessages(conv: Conversation): LoopMessage[] {
    this.ingestConversation(conv);
    return this.projectLoopMessages();
  }

  private static parsePlan(out: CommandOutcome): HostPlan {
    const plan: HostPlan = new HostPlan();
    plan.ok = out.ok;
    plan.code = out.ok ? '' : out.message;
    if (out.resultJson === '') {
      return plan;
    }
    try {
      const obj: Record<string, Object> = JSON.parse(out.resultJson) as Record<string, Object>;
      if (obj['ok'] !== undefined) {
        plan.ok = obj['ok'] as boolean;
      }
      if (obj['code'] !== undefined) {
        plan.code = obj['code'] as string;
      }
      if (obj['status'] !== undefined) {
        plan.status = obj['status'] as string;
      }
      if (obj['attemptId'] !== undefined) {
        plan.attemptId = obj['attemptId'] as string;
      }
      if (obj['batchId'] !== undefined) {
        plan.batchId = obj['batchId'] as string;
      }
      if (obj['checkpointId'] !== undefined) {
        plan.checkpointId = obj['checkpointId'] as string;
      }
      if (obj['pinId'] !== undefined) {
        plan.pinId = obj['pinId'] as string;
      }
      if (obj['appended'] !== undefined) {
        plan.appended = obj['appended'] as boolean;
      }
      if (obj['changed'] !== undefined) {
        plan.changed = obj['changed'] as boolean;
      }
      if (obj['ingestedMessages'] !== undefined) {
        plan.ingestedMessages = Number(obj['ingestedMessages']);
      }
      if (obj['skippedMessages'] !== undefined) {
        plan.skippedMessages = Number(obj['skippedMessages']);
      }
      if (obj['callUids'] !== undefined) {
        const arr: Object[] = obj['callUids'] as Object[];
        for (let i: number = 0; i < arr.length; i++) {
          plan.callUids.push(arr[i] as string);
        }
      }
    } catch (e) {
      plan.ok = false;
      plan.code = 'RESULT_PARSE_FAILED';
    }
    return plan;
  }

  // Explicit user pins only (UI action); never auto-extracted from history.
  pinItem(sourceKind: string, sourceItemId: string, sourceMessageId: string, text: string): HostPlan {
    return ContextConversationHost.parsePlan(this.service.pinItem(this.nextTxn('pin'), sourceKind, sourceItemId, sourceMessageId, text));
  }

  unpinItem(pinId: string): HostPlan {
    return ContextConversationHost.parsePlan(this.service.unpinItem(this.nextTxn('unpin'), pinId));
  }

  // Pure kernel budget evaluation on the composed request frame (no state mutation).
  budgetDecision(): HostBudget {
    const out: HostBudget = new HostBudget();
    const state: ContextState = this.service.getState();
    const frame = ContextProjection.composeFrame(state, this.hash, false);
    const raw: number = Math.ceil(frame.bytes.length / 4);
    const evaluation: BudgetEvaluation = BudgetLedger.evaluate(raw, state.budgetLedger);
    out.rawEstimateTokens = evaluation.rawEstimateTokens;
    out.calibratedEstimateTokens = evaluation.calibratedEstimateTokens;
    out.effectiveEstimateTokens = evaluation.effectiveEstimateTokens;
    out.calibrationRatio = evaluation.calibrationRatio;
    out.thresholdTokens = evaluation.thresholdTokens;
    out.hardLimitTokens = evaluation.hardLimitTokens;
    out.needsCompact = evaluation.needsCompact;
    out.overHard = evaluation.overHard;
    out.supported = evaluation.supported;
    out.code = evaluation.code;
    return out;
  }

  private findAnyBinding(state: ContextState, attachmentItemId: string): AttachmentFileBinding | null {
    for (let i: number = 0; i < state.bindings.length; i++) {
      if (state.bindings[i].attachmentItemId === attachmentItemId) {
        return state.bindings[i];
      }
    }
    return null;
  }

  private readAttachmentBytes(fileRef: string): ArrayBuffer | null {
    if (fileRef === '') {
      return null;
    }
    const abs: string = this.context.filesDir + '/' + fileRef;
    try {
      if (!fileIo.accessSync(abs)) {
        return null;
      }
      const size: number = fileIo.statSync(abs).size;
      const buf: ArrayBuffer = new ArrayBuffer(size);
      const file: fileIo.File = fileIo.openSync(abs, fileIo.OpenMode.READ_ONLY);
      try {
        if (size > 0) {
          fileIo.readSync(file.fd, buf, { offset: 0 });
        }
      } finally {
        fileIo.closeSync(file.fd);
      }
      return buf;
    } catch (e) {
      return null;
    }
  }

  // Endpoint/protocol switch: register new immutable bindings for visible image attachments lacking a
  // binding under the current endpointKey. URL bindings are reused; stored binaries are uploaded once
  // for Files API endpoints or pinned to base64_fallback; missing binary fails loudly (no silent loss).
  async ensureEndpointBindings(): Promise<HostPlan> {
    const okPlan: HostPlan = new HostPlan();
    okPlan.ok = true;
    // Capture the endpoint + upload config per pass. Async uploads must bind under the endpoint they
    // were uploaded for, never under a profile the user switched to while the promise was in flight.
    // If the active endpoint changed mid-pass, loop again to produce bindings for the new endpoint.
    for (let pass: number = 0; pass < 4; pass++) {
      const state: ContextState = this.service.getState();
      const endpointKey: string = ContextProjection.endpointKey(state.profile, this.hash);
      const uploadConfig: ApiConfig = this.apiConfig;
      const items: ContextItem[] = ContextProjection.visibleItems(state, state.activeThreadId);
      for (let i: number = 0; i < items.length; i++) {
        const it: ContextItem = items[i];
        if (it.kind !== 'attachment') {
          continue;
        }
        const rec: ContextAttachment | null = ContextProjection.findAttachment(state, it.itemId);
        if (rec === null || rec.kind !== 'image') {
          continue;
        }
        if (ContextProjection.findBinding(state, it.itemId, endpointKey) !== null) {
          continue;
        }
        const old: AttachmentFileBinding | null = this.findAnyBinding(state, it.itemId);
        if (old !== null && old.mode === 'url' && old.url !== '') {
          const rUrl: CommandOutcome = this.service.bindAttachmentForEndpoint(this.nextTxn('bind'),
            it.itemId, endpointKey, 'url', '', old.url, old.contentHash);
          if (!rUrl.ok) {
            const failUrl: HostPlan = new HostPlan();
            failUrl.ok = false;
            failUrl.code = 'BIND_URL_FAILED:' + rUrl.message;
            return failUrl;
          }
          continue;
        }
        const raw: ArrayBuffer | null = this.readAttachmentBytes(rec.fileRef);
        if (raw === null) {
          const failBin: HostPlan = new HostPlan();
          failBin.ok = false;
          failBin.code = 'ATTACHMENT_REBIND_BINARY_MISSING:' + it.itemId;
          return failBin;
        }
        const rawBuf: ArrayBuffer = raw;
        const bytes: Uint8Array = new Uint8Array(rawBuf);
        const mime: string = rec.mime !== '' ? rec.mime : 'image/png';
        const name: string = rec.name !== '' ? rec.name : 'image';
        const contentHash: string = rec.sha256 !== '' ? rec.sha256 : ContextSha256.hexOfBytes(bytes);
        let mode: string = 'base64_fallback';
        let fileId: string = '';
        if (LLMProtocol.supportsFilesApi(uploadConfig.baseUrl)) {
          try {
            const uploaded: string = await FileUploadService.uploadFile(uploadConfig, name, mime, rawBuf);
            if (uploaded !== '') {
              mode = 'file_id';
              fileId = uploaded;
            }
          } catch (e) {
            mode = 'base64_fallback';
          }
        }
        const rBind: CommandOutcome = this.service.bindAttachmentForEndpoint(this.nextTxn('bind'),
          it.itemId, endpointKey, mode, fileId, '', contentHash);
        if (!rBind.ok) {
          const failBind: HostPlan = new HostPlan();
          failBind.ok = false;
          failBind.code = 'BIND_ATTACHMENT_FAILED:' + rBind.message;
          return failBind;
        }
      }
      const afterState: ContextState = this.service.getState();
      const afterKey: string = ContextProjection.endpointKey(afterState.profile, this.hash);
      if (afterKey === endpointKey) {
        return okPlan;
      }
    }
    const failSwitch: HostPlan = new HostPlan();
    failSwitch.ok = false;
    failSwitch.code = 'ENDPOINT_CHANGED_DURING_ATTACHMENT_BINDING';
    return failSwitch;
  }

  // Scope-contained attachment GC: delete binary files in this conversation's attachment store that
  // are no longer referenced by active items or remaining archived evidence. Only called on explicit purge.
  private gcScopedAttachmentFiles(): number {
    const st: ContextState = this.service.getState();
    const alive: Record<string, boolean> = {};
    for (let i: number = 0; i < st.items.length; i++) {
      if (st.items[i].kind === 'attachment') {
        alive[st.items[i].itemId] = true;
      }
    }
    const archivedItems: ContextItem[] = ContextSqlStore.loadAllArchivedItems(this.driver);
    for (let i: number = 0; i < archivedItems.length; i++) {
      if (archivedItems[i].kind === 'attachment') {
        alive[archivedItems[i].itemId] = true;
      }
    }
    const referenced: Record<string, boolean> = {};
    for (let i: number = 0; i < st.attachments.length; i++) {
      const att: ContextAttachment = st.attachments[i];
      if (alive[att.attachmentItemId] === true && att.fileRef !== '') {
        referenced[att.fileRef] = true;
      }
    }
    const dir: string = this.context.filesDir + '/' + ATTACHMENT_DIR + '/' + this.safeConvId;
    let removed: number = 0;
    try {
      if (!fileIo.accessSync(dir)) {
        return 0;
      }
      const names: string[] = fileIo.listFileSync(dir);
      for (let i: number = 0; i < names.length; i++) {
        const fileRef: string = ATTACHMENT_DIR + '/' + this.safeConvId + '/' + names[i];
        if (referenced[fileRef] === true) {
          continue;
        }
        try {
          fileIo.unlinkSync(dir + '/' + names[i]);
          removed++;
        } catch (e) {
          // keep conservative: an unremovable file is not counted as freed
        }
      }
    } catch (e) {
      // directory absent/unreadable -> nothing to GC
    }
    return removed;
  }

  // Explicit user-initiated archive purge (raw/full evidence is never deleted automatically).
  // Keeps newest keepLatest archived items; reloads actor state so archive counters/bytes/quota update;
  // also removes conversation-scoped attachment binaries no longer referenced by active or archived items.
  purgeArchivedEvidence(keepLatest: number): ArchivePurgeResult {
    const res: ArchivePurgeResult = ContextSqlStore.purgeArchivedItems(this.driver, keepLatest);
    this.actor.reload();
    res.removedAttachmentFiles = this.gcScopedAttachmentFiles();
    this.attachmentBytesCache = -1;
    return res;
  }

  private static deleteDirRecursive(abs: string): void {
    try {
      if (!fileIo.accessSync(abs)) {
        return;
      }
      const stat: fileIo.Stat = fileIo.statSync(abs);
      if (stat.isDirectory()) {
        const names: string[] = fileIo.listFileSync(abs);
        for (let i: number = 0; i < names.length; i++) {
          ContextConversationHost.deleteDirRecursive(abs + '/' + names[i]);
        }
        fileIo.rmdirSync(abs);
      } else {
        fileIo.unlinkSync(abs);
      }
    } catch (e) {
      // best-effort cleanup; deletion paths are idempotent
    }
  }

  private deleteAttachmentDir(): void {
    ContextConversationHost.deleteDirRecursive(
      this.context.filesDir + '/' + ATTACHMENT_DIR + '/' + this.safeConvId);
  }

  // Close the RDB handle and, when deleting the conversation, remove its database + scoped binaries.
  async dispose(deleteStore: boolean): Promise<void> {
    try {
      await this.driver.close();
    } catch (e) {
      // already closed
    }
    if (deleteStore) {
      try {
        await ContextRdbDriver.deleteDatabase(this.context, this.driver.getDbName());
      } catch (e) {
        // database may already be gone
      }
      this.deleteAttachmentDir();
    }
  }

  static disposeConversationStore(context: common.UIAbilityContext, convId: string): void {
    const safe: string = convId.replace(/[^A-Za-z0-9_]/g, '_');
    ContextConversationHost.deleteDirRecursive(context.filesDir + '/' + ATTACHMENT_DIR + '/' + safe);
    ContextRdbDriver.deleteDatabase(context, 'guncat_ctx_' + safe).catch((e: Error): void => {
      // absent database (never opened) is fine
    });
  }

  // Fork from the active thread after the visible item carrying this legacy transcript ref.
  // Used by regenerate to drop the old assistant/tool suffix from the model-visible branch while
  // retaining T1 archived evidence. Returns ok=false when the boundary is no longer visible.
  forkAfterLegacyRef(legacyRef: string): HostPlan {
    const st: ContextState = this.service.getState();
    const visible: ContextItem[] = ContextProjection.visibleItems(st, st.activeThreadId);
    let boundaryItemId: string = '';
    for (let i: number = visible.length - 1; i >= 0; i--) {
      if (visible[i].legacyRef === legacyRef) {
        boundaryItemId = visible[i].itemId;
        break;
      }
    }
    if (boundaryItemId === '') {
      const missing: HostPlan = new HostPlan();
      missing.ok = false;
      missing.code = 'FORK_BOUNDARY_NOT_VISIBLE';
      return missing;
    }
    return ContextConversationHost.parsePlan(this.service.forkThread(
      this.nextTxn('fork'), st.activeThreadId, boundaryItemId, 'after_item'));
  }

  // Total storage report: kernel logical state + external attachment binary store files.
  private attachmentStoreBytes(): number {
    if (this.attachmentBytesCache >= 0) {
      return this.attachmentBytesCache;
    }
    const dir: string = this.context.filesDir + '/' + ATTACHMENT_DIR + '/' + this.safeConvId;
    let total: number = 0;
    try {
      if (!fileIo.accessSync(dir)) {
        this.attachmentBytesCache = 0;
        return 0;
      }
      const names: string[] = fileIo.listFileSync(dir);
      for (let i: number = 0; i < names.length; i++) {
        try {
          const abs: string = dir + '/' + names[i];
          const st: fileIo.Stat = fileIo.statSync(abs);
          if (st.isFile()) {
            total += st.size;
          }
        } catch (e) {
          // skip unreadable entry; accounting must not throw
        }
      }
    } catch (e) {
      // dir absent/unreadable: 0 external bytes
    }
    this.attachmentBytesCache = total;
    return total;
  }

  storageReport(): StorageReport {
    this.attachmentBytesCache = -1;
    return ContextStorageGuard.evaluate(this.service.getState(), this.attachmentStoreBytes(), STORAGE_BUDGET_BYTES);
  }

  async prepareTurn(): Promise<HostPlan> {
    const bound: HostPlan = await this.ensureEndpointBindings();
    if (!bound.ok) {
      return bound;
    }
    // The actor's prepare_turn gate enforces STORAGE_HARD_LIMIT_READONLY inside the same
    // transaction; avoid a duplicate full-state + attachment-directory scan here.
    return ContextConversationHost.parsePlan(this.service.prepareTurn(this.nextTxn('prep'), {}));
  }

  // One-transaction prepare+arm for the active driver loop (endpoint bindings still resolved first).
  async prepareTurnAndArm(): Promise<HostPlan> {
    const bound: HostPlan = await this.ensureEndpointBindings();
    if (!bound.ok) {
      return bound;
    }
    return ContextConversationHost.parsePlan(this.service.prepareTurnAndArm(this.nextTxn('prep'), {}));
  }

  armAttempt(attemptId: string): HostPlan {
    return ContextConversationHost.parsePlan(this.service.armAttempt(this.nextTxn('arm'), attemptId, 0));
  }

  failAttempt(attemptId: string, errorCode: string): HostPlan {
    return ContextConversationHost.parsePlan(this.service.failAttempt(this.nextTxn('fail'), attemptId, errorCode));
  }

  completeTurn(attemptId: string, text: string, reasoning: string, thinkingSignature: string,
    redactedThinking: string, reasoningItems: string, toolCalls: ToolCallRecord[], finishReason: string,
    complete: boolean, promptTokens: number, completionTokens: number, legacyMessageId: string): HostPlan {
    const resp: CompleteResponse = new CompleteResponse();
    resp.text = text;
    resp.complete = complete;
    resp.finishReason = finishReason;
    resp.reasoning = reasoning;
    resp.thinkingSignature = thinkingSignature;
    resp.redactedThinking = redactedThinking;
    resp.reasoningItems = reasoningItems;
    resp.promptTokens = promptTokens;
    resp.completionTokens = completionTokens;
    resp.legacyRef = legacyMessageId !== '' ? 'legacy:' + legacyMessageId : '';
    for (let i: number = 0; i < toolCalls.length; i++) {
      const tc: ToolCallRequest = new ToolCallRequest();
      tc.name = toolCalls[i].name;
      tc.argsJson = toolCalls[i].argsJson;
      resp.toolCalls.push(tc);
    }
    resp.responseHash = this.hash.sha256Hex(legacyMessageId + ':' + finishReason + ':' + text + ':' + toolCalls.length.toString());
    return ContextConversationHost.parsePlan(this.service.completeTurn(this.nextTxn('turn'), attemptId, resp));
  }

  beginTool(batchId: string, callUid: string): HostPlan {
    return ContextConversationHost.parsePlan(this.service.beginToolExecution(this.nextTxn('toolb'), batchId, callUid));
  }

  recordToolResult(batchId: string, callUid: string, outputText: string, isError: boolean): HostPlan {
    return ContextConversationHost.parsePlan(this.service.recordToolResult(this.nextTxn('toolr'), batchId, callUid, outputText, isError));
  }

  // One-transaction tool completion (pending -> completed/sealed) for the live UI loop; keeps the
  // per-tool result durable immediately without a separate begin-tool commit on the UI thread.
  recordToolOutcome(batchId: string, callUid: string, outputText: string, isError: boolean): HostPlan {
    return ContextConversationHost.parsePlan(this.service.recordToolOutcome(this.nextTxn('toolr'), batchId, callUid, outputText, isError));
  }

  abortToolBatch(batchId: string, reason: string): HostPlan {
    return ContextConversationHost.parsePlan(this.service.abortToolBatch(this.nextTxn('toolabort'), batchId, reason));
  }

  recordUserMessage(text: string, source: string, legacyMessageId: string = ''): HostPlan {
    const legacyRef: string = legacyMessageId !== '' ? 'legacy:' + legacyMessageId : '';
    return ContextConversationHost.parsePlan(this.service.recordUserMessage(this.nextTxn('usermsg'), text, source, legacyRef));
  }

  requestCompaction(): HostPlan {
    return ContextConversationHost.parsePlan(this.service.requestCompaction(this.nextTxn('creq')));
  }

  recordCompactionResult(attemptId: string, summaryText: string, complete: boolean, finishReason: string,
    estimatedOutputTokens: number, maxOutputTokens: number, promptTokens: number, completionTokens: number,
    hasToolCalls: boolean, responseHash: string, pinnedText: string, trigger: string = 'auto',
    durationMs: number = 0, droppedSummaryMessages: number = 0): HostPlan {
    const resp: SummaryResponse = new SummaryResponse();
    resp.summaryText = summaryText;
    resp.complete = complete;
    resp.finishReason = finishReason;
    resp.estimatedOutputTokens = estimatedOutputTokens;
    resp.maxOutputTokens = maxOutputTokens;
    resp.promptTokens = promptTokens;
    resp.completionTokens = completionTokens;
    resp.hasToolCalls = hasToolCalls;
    resp.responseHash = responseHash !== '' ? responseHash : this.hash.sha256Hex(summaryText);
    return ContextConversationHost.parsePlan(this.service.recordCompactionResult(this.nextTxn('cres'), attemptId, resp, pinnedText, trigger, durationMs, droppedSummaryMessages));
  }

  // Bind + record one tool-returned image attached to its function_call_output.
  // DeepSeek official: upload once through Files API -> file_id; public URL direct; otherwise
  // store raw bytes as a file and pin immutable base64_fallback (no base64 kept in DB/transcript).
  async recordToolImage(callUid: string, att: ToolImageAttachment): Promise<HostPlan> {
    if (!att.hasImage()) {
      const skipped: HostPlan = new HostPlan();
      skipped.ok = true;
      skipped.code = 'NO_IMAGE';
      return skipped;
    }
    // Capture endpoint + upload config before any await so an in-flight upload can never bind its
    // file_id/fallback to a different endpoint/account selected while the request was pending.
    const endpointKey: string = ContextProjection.endpointKey(this.service.getState().profile, this.hash);
    const uploadConfig: ApiConfig = this.apiConfig;
    let mode: string = '';
    let fileId: string = '';
    let url: string = '';
    let contentHash: string = '';
    let fileRef: string = '';
    let byteLength: number = 0;
    const name: string = att.imageName !== '' ? att.imageName : 'tool-image';
    const mime: string = att.imageMime !== '' ? att.imageMime : 'image/jpeg';
    if (att.imageFileId !== '') {
      mode = 'file_id';
      fileId = att.imageFileId;
      contentHash = this.hash.sha256Hex('file_id:' + fileId);
    } else if (att.imageUrl !== '') {
      mode = 'url';
      url = att.imageUrl;
      contentHash = this.hash.sha256Hex(url);
    } else {
      let raw: ArrayBuffer | null = att.imageBytes;
      if (raw === null && att.imageDataUrl !== '') {
        raw = dataUrlToArrayBuffer(att.imageDataUrl);
      }
      if (raw === null) {
        const bad: HostPlan = new HostPlan();
        bad.ok = false;
        bad.code = 'NO_IMAGE_BYTES';
        return bad;
      }
      const rawBuf: ArrayBuffer = raw;
      const bytes: Uint8Array = new Uint8Array(rawBuf);
      // Always keep binary in the attachment store (not base64 in DB) so endpoint switches can rebind.
      // Write bytes directly: no base64 encode -> decode round trip in the hot tool-image path.
      const sink: FileLegacyBinarySink = new FileLegacyBinarySink(this.context.filesDir, this.safeConvId);
      const stored: StoredLegacyBinary = sink.storeBytes(name, rawBuf);
      contentHash = stored.contentHash;
      fileRef = stored.fileRef;
      byteLength = stored.byteLength;
      this.attachmentBytesCache = -1;
      if (LLMProtocol.supportsFilesApi(uploadConfig.baseUrl)) {
        try {
          const uploaded: string = await FileUploadService.uploadFile(uploadConfig, name, mime, rawBuf);
          if (uploaded !== '') {
            mode = 'file_id';
            fileId = uploaded;
          }
        } catch (e) {
          mode = '';
        }
      }
      if (mode === '') {
        mode = 'base64_fallback';
      } else {
        contentHash = ContextSha256.hexOfBytes(bytes);
      }
    }
    return ContextConversationHost.parsePlan(this.service.recordToolImage(this.nextTxn('toolimg'), callUid, name, mime,
      mode, fileId, url, contentHash, byteLength, fileRef, endpointKey));
  }

  // Host snapshot/project instructions: caller passes the legacy rendered text; kernel owns the
  // canonical label/suffix and appends only when the content hash changes (at history tail).
  appendHostSnapshot(channel: string, rawText: string): HostPlan {
    let body: string = rawText;
    if (channel === 'project_instructions' && body.startsWith(PROJECT_INSTRUCTIONS_PREFIX)) {
      body = body.substring(PROJECT_INSTRUCTIONS_PREFIX.length);
    } else if (channel === 'runtime' && body.startsWith(RUNTIME_SNAPSHOT_PREFIX)) {
      body = body.substring(RUNTIME_SNAPSHOT_PREFIX.length);
    }
    // Skip the actor transaction entirely when the snapshot content is unchanged (the common case
    // on every tool step); previously even a no-op append committed a full state/SQL transaction.
    const contentHash: string = this.hash.sha256Hex(body);
    const snapshots: HostContextSnapshot[] = this.service.getState().hostSnapshots;
    for (let i: number = 0; i < snapshots.length; i++) {
      if (snapshots[i].channel === channel && snapshots[i].contentHash === contentHash) {
        const unchanged: HostPlan = new HostPlan();
        unchanged.ok = true;
        unchanged.appended = false;
        return unchanged;
      }
    }
    return ContextConversationHost.parsePlan(this.service.appendHostContext(this.nextTxn('host'), channel, body));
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
