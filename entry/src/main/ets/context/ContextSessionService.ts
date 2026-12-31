// ContextSessionService: production integration entry for ChatViewModel/AgentLoop adapters.
// Every command runs through ContextActor (SQL/RDB transaction + ledger idempotency + recovery),
// while kernel behavior stays in ContextKernel/ContextStateOps. No HarmonyOS imports here.
import { ContextState, ContextProfile, ContextItem, HashProvider } from './ContextTypes';
import { ContextActor, CommandOutcome } from './ContextActor';
import { ContextKernel, CompleteResponse, SummaryResponse, KernelResult } from './ContextKernel';
import { ContextStateOps } from './ContextStateOps';
import { ContextFork } from './ContextFork';
import { ContextDeliveryOps } from './ContextDeliveryOps';
import { ContextProjection } from './ContextProjection';
import { ContextLegacyIngest, LegacyMessageView, LegacyBinarySink } from './ContextLegacyIngest';

function encodeKernel(res: KernelResult): string {
  const uids: string[] = [];
  for (let i: number = 0; i < res.callUids.length; i++) {
    uids.push('"' + res.callUids[i] + '"');
  }
  return '{"ok":' + (res.ok ? 'true' : 'false') + ',"status":"' + res.status + '","code":"' + res.code +
    '","attemptId":"' + res.attemptId + '","checkpointId":"' + res.checkpointId +
    '","batchId":"' + res.batchId + '","callUids":[' + uids.join(',') + ']}';
}

export class ContextSessionService {
  private actor: ContextActor;
  private hash: HashProvider;
  private profile: ContextProfile | null = null;

  constructor(actor: ContextActor, hash: HashProvider, profile: ContextProfile | null = null) {
    this.actor = actor;
    this.hash = hash;
    this.profile = profile;
  }

  getState(): ContextState {
    return this.actor.state;
  }

  // Idempotent session initialization (profile + T1 thread).
  initSession(txnId: string, profile: ContextProfile): CommandOutcome {
    const o: CommandOutcome = this.actor.submit(txnId, 'init_session', (st: ContextState): string => {
      if (st.threads.length === 0) {
        const fresh: ContextState = ContextStateOps.newState(profile, this.hash);
        st.profile = fresh.profile;
        st.threads = fresh.threads;
        st.activeThreadId = fresh.activeThreadId;
        st.nextSeq = fresh.nextSeq;
        st.nextItemNum = fresh.nextItemNum;
        st.nextCheckpointNum = fresh.nextCheckpointNum;
        st.nextInputNum = fresh.nextInputNum;
        st.nextInputOrder = fresh.nextInputOrder;
        st.lastProfileHash = fresh.lastProfileHash;
      } else {
        st.profile = profile;
      }
      return '{"ok":true}';
    });
    this.profile = profile;
    return o;
  }

  // Profile/model/protocol switch: explicit prefix invalidation is recorded inside the next kernel transaction.
  updateProfile(txnId: string, profile: ContextProfile): CommandOutcome {
    return this.actor.submit(txnId, 'update_profile', (st: ContextState): string => {
      const oldHash: string = ContextProjection.profileHash(st.profile, this.hash);
      const newHash: string = ContextProjection.profileHash(profile, this.hash);
      const changed: boolean = oldHash !== newHash;
      st.profile = profile;
      if (changed && st.lastRequestBytes !== '') {
        st.pendingInvalidationReason = 'profile_change';
        st.pendingInvalidationCheckpointId = '';
      }
      return '{"ok":true,"changed":' + (changed ? 'true' : 'false') + '}';
    });
  }

  // Legacy history import runs in a single actor transaction so partial imports never become visible.
  ingestConversation(txnId: string, messages: LegacyMessageView[], sink: LegacyBinarySink | null): CommandOutcome {
    return this.actor.submit(txnId, 'ingest_legacy', (st: ContextState): string => {
      const r = ContextLegacyIngest.ingestConversation(st, messages, this.hash, sink);
      return '{"ok":true,"ingestedMessages":' + r.ingestedMessages.toString() +
        ',"skippedMessages":' + r.skippedMessages.toString() +
        ',"userItems":' + r.userItems.toString() +
        ',"assistantItems":' + r.assistantItems.toString() +
        ',"toolCalls":' + r.toolCalls.toString() +
        ',"toolOutputs":' + r.toolOutputs.toString() +
        ',"imageAttachments":' + r.imageAttachments.toString() +
        ',"fileAttachments":' + r.fileAttachments.toString() +
        ',"bindingsRegistered":' + r.bindingsRegistered.toString() +
        ',"interruptedToolCalls":' + r.interruptedToolCalls.toString() + '}';
    });
  }

  private kernel(st: ContextState): ContextKernel {
    return new ContextKernel(st, this.hash);
  }

  private run(txnId: string, commandType: string, fn: (st: ContextState, kernel: ContextKernel) => KernelResult): CommandOutcome {
    return this.actor.submit(txnId, commandType, (st: ContextState): string => {
      const k: ContextKernel = this.kernel(st);
      const r: KernelResult = fn(st, k);
      return encodeKernel(r);
    });
  }

  acceptInput(txnId: string, clientMessageId: string, payloadRef: string): CommandOutcome {
    return this.actor.submit(txnId, 'accept_input', (st: ContextState): string => {
      const existing = ContextDeliveryOps.findInputByClientId(st, clientMessageId);
      const inp = ContextDeliveryOps.acceptInput(st, clientMessageId, payloadRef);
      return '{"ok":true,"inputId":"' + inp.inputId + '","replayed":' + (existing !== null ? 'true' : 'false') + '}';
    });
  }

  failInput(txnId: string, inputId: string): CommandOutcome {
    return this.actor.submit(txnId, 'fail_input', (st: ContextState): string => {
      try {
        ContextDeliveryOps.cancelInput(st, inputId);
        return '{"ok":true}';
      } catch (e) {
        return '{"ok":false,"code":"' + (e as Error).message + '"}';
      }
    });
  }

  // Host/harness-injected user-role message (steer injection, repeat reminder, etc.) appended at tail.
  recordUserMessage(txnId: string, text: string, source: string, legacyRef: string = ''): CommandOutcome {
    return this.actor.submit(txnId, 'record_user_message', (st: ContextState): string => {
      const it: ContextItem = ContextStateOps.appendUserMessage(st, text, source, legacyRef);
      ContextStateOps.recordLegacyIdentity(st, legacyRef);
      return '{"ok":true,"itemId":"' + it.itemId + '"}';
    });
  }

  // Tool output image attachment: records binary pointer/hash + immutable binding on the output item.
  recordToolImage(txnId: string, callUid: string, name: string, mime: string, mode: string,
    fileId: string, url: string, contentHash: string, byteLength: number, fileRef: string,
    endpointKeyOverride: string = ''): CommandOutcome {
    return this.actor.submit(txnId, 'record_tool_image', (st: ContextState): string => {
      let outItem: ContextItem | null = null;
      for (let i: number = 0; i < st.items.length; i++) {
        const it: ContextItem = st.items[i];
        if (it.kind === 'function_call_output' && it.callUid === callUid) {
          outItem = it;
        }
      }
      if (outItem === null) {
        return '{"ok":false,"code":"OUTPUT_ITEM_NOT_FOUND"}';
      }
      const out: ContextItem = outItem;
      let ordinal: number = 0;
      for (let i: number = 0; i < st.items.length; i++) {
        const it: ContextItem = st.items[i];
        if (it.kind === 'attachment' && it.parentItemId === out.itemId) {
          ordinal++;
        }
      }
      const attItem: ContextItem = ContextStateOps.appendAttachment(st, out.itemId, 'tool_output', ordinal, name, mime,
        'image', 'tool_image', contentHash, byteLength, fileRef);
      const endpointKey: string = endpointKeyOverride !== '' ? endpointKeyOverride :
        ContextProjection.endpointKey(st.profile, this.hash);
      ContextStateOps.registerAttachmentBinding(st, attItem.itemId, endpointKey, mode, fileId, url, contentHash, txnId);
      return '{"ok":true,"attachmentItemId":"' + attItem.itemId + '"}';
    });
  }

  // Bind an existing attachment to the current profile endpoint (immutable per endpoint; model switch on
  // the same endpoint reuses the binding, endpoint/protocol change registers a new one).
  bindAttachmentForCurrentEndpoint(txnId: string, attachmentItemId: string, mode: string, fileId: string,
    url: string, contentHash: string): CommandOutcome {
    return this.actor.submit(txnId, 'bind_attachment', (st: ContextState): string => {
      const endpointKey: string = ContextProjection.endpointKey(st.profile, this.hash);
      ContextStateOps.registerAttachmentBinding(st, attachmentItemId, endpointKey, mode, fileId, url, contentHash, txnId);
      return '{"ok":true,"attachmentItemId":"' + attachmentItemId + '"}';
    });
  }

  // Register binding under an explicit endpoint key captured before an async upload (guards against
  // profile/account changes while the upload promise is in flight).
  bindAttachmentForEndpoint(txnId: string, attachmentItemId: string, endpointKey: string, mode: string,
    fileId: string, url: string, contentHash: string): CommandOutcome {
    return this.actor.submit(txnId, 'bind_attachment', (st: ContextState): string => {
      ContextStateOps.registerAttachmentBinding(st, attachmentItemId, endpointKey, mode, fileId, url, contentHash, txnId);
      return '{"ok":true,"attachmentItemId":"' + attachmentItemId + '"}';
    });
  }

  // Explicit user pin of a user_message or ask_user_question answer text (never auto-extracted).
  pinItem(txnId: string, sourceKind: string, sourceItemId: string, sourceMessageId: string, text: string): CommandOutcome {
    return this.actor.submit(txnId, 'pin_item', (st: ContextState): string => {
      const pin = ContextStateOps.addPin(st, sourceKind, sourceItemId, sourceMessageId, text);
      return '{"ok":true,"pinId":"' + pin.pinId + '"}';
    });
  }

  unpinItem(txnId: string, pinId: string): CommandOutcome {
    return this.actor.submit(txnId, 'unpin_item', (st: ContextState): string => {
      try {
        const pin = ContextStateOps.unpin(st, pinId);
        return '{"ok":true,"pinId":"' + pin.pinId + '"}';
      } catch (e) {
        return '{"ok":false,"code":"' + (e as Error).message + '"}';
      }
    });
  }

  prepareTurn(txnId: string, inputTexts: Record<string, string>): CommandOutcome {
    return this.run(txnId, 'prepare_turn', (st: ContextState, k: ContextKernel): KernelResult => k.prepareTurn(inputTexts));
  }

  // Live loop fast path: plan a turn and arm it in one actor transaction/fsync. The intermediate
  // "prepared" state is not externally observable (all validation happens in the same command); a
  // crash still recovers an armed attempt conservatively as failed_request.
  prepareTurnAndArm(txnId: string, inputTexts: Record<string, string>): CommandOutcome {
    return this.actor.submit(txnId, 'prepare_turn', (st: ContextState): string => {
      const k: ContextKernel = this.kernel(st);
      const prep: KernelResult = k.prepareTurn(inputTexts);
      if (!prep.ok) {
        return encodeKernel(prep);
      }
      const arm: KernelResult = k.armAttempt(prep.attemptId, 0);
      if (!arm.ok) {
        k.failAttempt(prep.attemptId, arm.code !== '' ? arm.code : 'ARM_FAILED');
        return encodeKernel(arm);
      }
      return encodeKernel(arm);
    });
  }

  armAttempt(txnId: string, attemptId: string, actualTokens: number): CommandOutcome {
    return this.run(txnId, 'arm_attempt', (st: ContextState, k: ContextKernel): KernelResult => k.armAttempt(attemptId, actualTokens));
  }

  completeTurn(txnId: string, attemptId: string, response: CompleteResponse): CommandOutcome {
    return this.run(txnId, 'complete_turn', (st: ContextState, k: ContextKernel): KernelResult => k.completeTurn(attemptId, response));
  }

  beginToolExecution(txnId: string, batchId: string, callUid: string): CommandOutcome {
    return this.run(txnId, 'begin_tool', (st: ContextState, k: ContextKernel): KernelResult => k.beginToolExecution(batchId, callUid));
  }

  recordToolResult(txnId: string, batchId: string, callUid: string, outputText: string, isError: boolean = false): CommandOutcome {
    return this.run(txnId, 'record_tool', (st: ContextState, k: ContextKernel): KernelResult => k.recordToolResult(batchId, callUid, outputText, isError));
  }

  // Fast path for the UI loop: a tool call may go pending -> completed in one transaction when the
  // result is ready. A crash during execution leaves the call pending, which recovery still maps
  // to the same conservative unknown result; no separate begin-tool commit/fsync is needed.
  recordToolOutcome(txnId: string, batchId: string, callUid: string, outputText: string,
    isError: boolean = false): CommandOutcome {
    return this.run(txnId, 'record_tool', (st: ContextState, k: ContextKernel): KernelResult =>
      k.recordToolResult(batchId, callUid, outputText, isError, true));
  }

  failAttempt(txnId: string, attemptId: string, errorCode: string): CommandOutcome {
    return this.run(txnId, 'fail_attempt', (st: ContextState, k: ContextKernel): KernelResult => k.failAttempt(attemptId, errorCode));
  }

  abortToolBatch(txnId: string, batchId: string, reasonText: string = ''): CommandOutcome {
    return this.run(txnId, 'abort_tool_batch', (st: ContextState, k: ContextKernel): KernelResult => k.abortToolBatch(batchId, reasonText));
  }

  recoverAfterRestart(txnId: string): CommandOutcome {
    return this.run(txnId, 'recover_after_restart', (st: ContextState, k: ContextKernel): KernelResult => k.recoverOnOpen());
  }

  requestCompaction(txnId: string): CommandOutcome {
    return this.run(txnId, 'request_compaction', (st: ContextState, k: ContextKernel): KernelResult => k.requestCompaction());
  }

  recordCompactionResult(txnId: string, attemptId: string, resp: SummaryResponse, pinnedText: string = '',
    trigger: string = 'auto', durationMs: number = 0, droppedSummaryMessages: number = 0): CommandOutcome {
    return this.run(txnId, 'record_compaction', (st: ContextState, k: ContextKernel): KernelResult => k.recordCompactionResult(attemptId, resp, pinnedText, trigger, durationMs, droppedSummaryMessages));
  }

  appendHostContext(txnId: string, channel: string, text: string): CommandOutcome {
    return this.actor.submit(txnId, 'append_host_context', (st: ContextState): string => {
      const res = ContextStateOps.appendHostContextIfChanged(st, channel, text, this.hash);
      return '{"ok":true,"appended":' + (res.appended ? 'true' : 'false') + '}';
    });
  }

  forkThread(txnId: string, fromThreadId: string, boundaryItemId: string, mode: string): CommandOutcome {
    return this.actor.submit(txnId, 'fork_thread', (st: ContextState): string => {
      const r = ContextFork.forkThread(st, fromThreadId, boundaryItemId, mode, this.hash);
      return '{"ok":true,"threadId":"' + r.threadId + '","checkpointId":"' + r.checkpointId + '"}';
    });
  }

  requestFrameJson(explicitInvalidation: string = '', checkpointId: string = ''): string {
    const frame = ContextProjection.buildRequestFrame(this.actor.state, this.hash, explicitInvalidation, checkpointId);
    return frame.bytes;
  }

  requestFrameHash(explicitInvalidation: string = '', checkpointId: string = ''): string {
    return ContextProjection.buildRequestFrame(this.actor.state, this.hash, explicitInvalidation, checkpointId).hash;
  }
}
