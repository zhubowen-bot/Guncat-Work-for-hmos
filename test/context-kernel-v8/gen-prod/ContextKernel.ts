// ContextKernel: production pure state machine for turn attempts, tool batches, two-phase compaction
// (free-text summary basic gate), usage accounting, and explicit cache-prefix invalidation handoff.
// Storage/actor/network are adapters outside this file; no HarmonyOS imports.
import {
  ContextState, ContextItem, ContextThreadState, OutboundAttempt, ToolCallState, ToolBatchState,
  ContextUsageRecord, ContextEvent, HashProvider, SummaryValidationInput,
} from './ContextTypes.ts';
import { ContextProjection, RequestFrame } from './ContextProjection.ts';
import { ContextStateOps } from './ContextStateOps.ts';
import { ContextDeliveryOps } from './ContextDeliveryOps.ts';
import { ContextDigest } from './ContextDigest.ts';
import { SummaryGate, FixedBudget, BudgetDecision } from './ContextSummary.ts';
import { CONTEXT_BUDGET_TOKENS, SummaryValidationResult } from './ContextTypes.ts';

export class ToolCallRequest {
  name: string = '';
  argsJson: string = '{}';
}

export class CompleteResponse {
  text: string = '';
  complete: boolean = true;
  finishReason: string = 'stop';
  toolCalls: ToolCallRequest[] = [];
  promptTokens: number = 0;
  completionTokens: number = 0;
  responseHash: string = '';
  reasoning: string = '';
  thinkingSignature: string = '';
  redactedThinking: string = '';
  reasoningItems: string = '';
  // Optional: legacy conversation message ref this turn corresponds to (idempotent import dedupe).
  legacyRef: string = '';
}

export class SummaryResponse {
  summaryText: string = '';
  complete: boolean = true;
  finishReason: string = 'stop';
  estimatedOutputTokens: number = 0;
  maxOutputTokens: number = 32768;
  promptTokens: number = 0;
  completionTokens: number = 0;
  responseHash: string = '';
  hasToolCalls: boolean = false;
}

export class KernelResult {
  ok: boolean = false;
  status: string = '';
  code: string = '';
  attemptId: string = '';
  checkpointId: string = '';
  batchId: string = '';
  callUids: string[] = [];
}

export class ContextKernel {
  private state: ContextState;
  private hash: HashProvider;

  constructor(state: ContextState, hash: HashProvider) {
    this.state = state;
    this.hash = hash;
  }

  getState(): ContextState {
    return this.state;
  }

  private findAttempt(attemptId: string): OutboundAttempt | null {
    for (let i: number = 0; i < this.state.attempts.length; i++) {
      if (this.state.attempts[i].attemptId === attemptId) {
        return this.state.attempts[i];
      }
    }
    return null;
  }

  private findBatch(batchId: string): ToolBatchState | null {
    for (let i: number = 0; i < this.state.toolBatches.length; i++) {
      if (this.state.toolBatches[i].batchId === batchId) {
        return this.state.toolBatches[i];
      }
    }
    return null;
  }

  private hasNonTerminalTurnAttempt(): boolean {
    for (let i: number = 0; i < this.state.attempts.length; i++) {
      const a: OutboundAttempt = this.state.attempts[i];
      if (a.kind === 'turn' && (a.state === 'prepared' || a.state === 'armed' || a.state === 'delivery_unknown' || a.state === 'cancelled_unknown')) {
        return true;
      }
    }
    return false;
  }

  private hasActiveCompactionAttempt(): boolean {
    for (let i: number = 0; i < this.state.attempts.length; i++) {
      const a: OutboundAttempt = this.state.attempts[i];
      if (a.kind === 'compaction' && (a.state === 'prepared' || a.state === 'armed')) {
        return true;
      }
    }
    return false;
  }

  private hasOpenToolBatch(): boolean {
    for (let i: number = 0; i < this.state.toolBatches.length; i++) {
      if (this.state.toolBatches[i].state === 'open') {
        return true;
      }
    }
    return false;
  }

  private activeThread(): ContextThreadState {
    return ContextStateOps.activeThread(this.state);
  }

  // Materialize all accepted inputs (texts provided by host payload resolver), build request frame, create turn attempt.
  prepareTurn(inputTexts: Record<string, string>): KernelResult {
    const res: KernelResult = new KernelResult();
    if (this.state.profile === null) {
      res.code = 'NO_PROFILE';
      return res;
    }
    if (this.hasNonTerminalTurnAttempt() || this.hasActiveCompactionAttempt() || this.hasOpenToolBatch()) {
      res.code = 'BLOCKED_IN_FLIGHT';
      return res;
    }
    // Materialize accepted inputs in acceptance order.
    const accepted: string[] = [];
    for (let i: number = 0; i < this.state.inputs.length; i++) {
      const inp = this.state.inputs[i];
      if (inp.state === 'accepted') {
        accepted.push(inp.inputId);
      }
    }
    for (let i: number = 0; i < accepted.length; i++) {
      const inputId: string = accepted[i];
      const text: string = inputTexts[inputId] !== undefined ? inputTexts[inputId] : '';
      ContextDeliveryOps.materializeInput(this.state, inputId, text);
    }
    // Active run bootstrap.
    if (this.state.activeRunId === '') {
      this.state.runGeneration++;
      this.state.activeRunId = 'run_' + this.state.runGeneration.toString();
      this.state.compactionsInRun = 0;
    }
    let frame: RequestFrame;
    try {
      frame = ContextProjection.buildRequestFrame(this.state, this.hash);
    } catch (e) {
      res.code = 'CACHE_OR_PROJECTION_ERROR';
      return res;
    }
    const estimate: number = Math.ceil(frame.bytes.length / 4);
    const budget: BudgetDecision = FixedBudget.decide(estimate, CONTEXT_BUDGET_TOKENS);
    if (!budget.ok) {
      res.code = budget.code;
      return res;
    }
    const t: ContextThreadState = this.activeThread();
    const a: OutboundAttempt = new OutboundAttempt();
    a.attemptId = 'at_' + this.state.nextAttemptNum.toString();
    this.state.nextAttemptNum++;
    a.kind = 'turn';
    a.state = 'prepared';
    a.threadId = this.state.activeThreadId;
    a.baseGeneration = t.generation;
    a.baseHeadSequence = t.headSequence;
    a.baseCheckpointId = t.currentCheckpointId;
    a.requestDigest = frame.hash;
    a.requestBytesHash = frame.hash;
    a.estimatedTokens = estimate;
    this.state.attempts.push(a);
    const vis: ContextItem[] = ContextProjection.visibleItems(this.state);
    const coveredItems: string[] = [];
    for (let i: number = 0; i < vis.length; i++) {
      coveredItems.push(vis[i].itemId);
    }
    a.coveredItemIds = coveredItems;
    const coveredInputs: string[] = [];
    for (let i: number = 0; i < this.state.inputs.length; i++) {
      const inp = this.state.inputs[i];
      if (inp.state === 'materialized' && inp.materializedThreadId === this.state.activeThreadId &&
        ContextProjection.deliveryState(this.state, this.state.activeThreadId, inp.materializedItemId) === 'pending') {
        coveredInputs.push(inp.inputId);
      }
    }
    a.coveredInputIds = coveredInputs;
    res.ok = true;
    res.status = 'TURN_PLAN';
    res.attemptId = a.attemptId;
    return res;
  }

  armAttempt(attemptId: string, actualEstimatedPromptTokens: number): KernelResult {
    const res: KernelResult = new KernelResult();
    const a: OutboundAttempt | null = this.findAttempt(attemptId);
    if (a === null) {
      res.code = 'NOT_FOUND';
      return res;
    }
    if (a.state !== 'prepared') {
      res.code = 'NOT_PREPARED';
      return res;
    }
    const t: ContextThreadState | null = ContextProjection.findThread(this.state, a.threadId);
    if (t === null || this.state.activeThreadId !== a.threadId || t.status !== 'active') {
      res.code = 'STALE_PLAN';
      return res;
    }
    if (a.baseGeneration !== t.generation || a.baseHeadSequence !== t.headSequence || a.baseCheckpointId !== t.currentCheckpointId) {
      res.code = 'STALE_PLAN';
      return res;
    }
    const est: number = actualEstimatedPromptTokens > 0 ? actualEstimatedPromptTokens : a.estimatedTokens;
    const d: BudgetDecision = FixedBudget.decide(est, CONTEXT_BUDGET_TOKENS);
    if (!d.ok) {
      res.code = d.code;
      return res;
    }
    a.estimatedTokens = est;
    a.state = 'armed';
    res.ok = true;
    res.status = 'ARMED';
    res.attemptId = a.attemptId;
    return res;
  }

  completeTurn(attemptId: string, response: CompleteResponse): KernelResult {
    const res: KernelResult = new KernelResult();
    const a: OutboundAttempt | null = this.findAttempt(attemptId);
    if (a === null || a.kind !== 'turn') {
      res.code = 'NOT_FOUND';
      return res;
    }
    if (a.state !== 'armed') {
      res.code = 'NOT_ARMED';
      return res;
    }
    const t: ContextThreadState | null = ContextProjection.findThread(this.state, a.threadId);
    if (t === null || t.generation !== a.baseGeneration || t.headSequence !== a.baseHeadSequence || t.currentCheckpointId !== a.baseCheckpointId) {
      res.code = 'STALE_PLAN';
      return res;
    }
    if (response.complete !== true) {
      a.state = 'failed_response';
      a.errorCode = 'incomplete_response';
      a.responseHash = response.responseHash;
      res.code = 'INCOMPLETE_RESPONSE';
      return res;
    }
    const assistant: ContextItem = ContextStateOps.appendAssistantMessage(this.state, response.text, response.reasoning, response.thinkingSignature, response.redactedThinking, response.reasoningItems);
    const legacyRef: string = response.legacyRef !== undefined && response.legacyRef !== null ? response.legacyRef : '';
    if (legacyRef !== '') {
      assistant.legacyRef = legacyRef;
    }
    a.state = 'finished';
    a.responseHash = response.responseHash;
    this.recordUsage(a, response.promptTokens, response.completionTokens);
    if (response.toolCalls.length === 0) {
      this.state.activeRunId = '';
      ContextDeliveryOps.markSampled(this.state, a.coveredInputIds);
      const ev: ContextEvent = new ContextEvent();
      ev.eventType = 'run_completed';
      ev.payloadJson = '{"attemptId":"' + a.attemptId + '","assistantItemId":"' + assistant.itemId + '"}';
      this.state.events.push(ev);
      res.status = 'RUN_COMPLETED';
    } else {
      const batch: ToolBatchState = new ToolBatchState();
      batch.batchId = 'tb_' + this.state.nextBatchNum.toString();
      this.state.nextBatchNum++;
      batch.threadId = this.state.activeThreadId;
      batch.state = 'open';
      batch.legacyRefBase = response.legacyRef !== undefined && response.legacyRef !== null ? response.legacyRef : '';
      for (let i: number = 0; i < response.toolCalls.length; i++) {
        const tc: ToolCallRequest = response.toolCalls[i];
        const callItem: ContextItem = ContextStateOps.appendToolCall(this.state, batch.batchId, i, tc.name, tc.argsJson);
        if (legacyRef !== '') {
          callItem.legacyRef = legacyRef + ':call:' + i.toString();
        }
        const cs: ToolCallState = new ToolCallState();
        cs.callUid = batch.batchId + ':' + i.toString();
        cs.batchId = batch.batchId;
        cs.ordinal = i;
        cs.toolName = tc.name;
        cs.state = 'pending';
        cs.itemId = callItem.itemId;
        batch.calls.push(cs);
      }
      this.state.toolBatches.push(batch);
      res.status = 'TOOL_CALLS_PENDING';
      res.batchId = batch.batchId;
      for (let i: number = 0; i < batch.calls.length; i++) {
        res.callUids.push(batch.calls[i].callUid);
      }
    }
    res.ok = true;
    res.status = res.status !== '' ? res.status : 'TURN_COMPLETED';
    res.attemptId = a.attemptId;
    return res;
  }

  private recordUsage(a: OutboundAttempt, promptTokens: number, completionTokens: number): void {
    const u: ContextUsageRecord = new ContextUsageRecord();
    u.attemptId = a.attemptId;
    u.provider = this.state.profile.provider;
    u.model = this.state.profile.model;
    u.promptTokens = promptTokens;
    u.completionTokens = completionTokens;
    this.state.usageRecords.push(u);
  }

  beginToolExecution(batchId: string, callUid: string): KernelResult {
    const res: KernelResult = new KernelResult();
    const batch: ToolBatchState | null = this.findBatch(batchId);
    if (batch === null || batch.state !== 'open') {
      res.code = 'BATCH_NOT_OPEN';
      return res;
    }
    for (let i: number = 0; i < batch.calls.length; i++) {
      const c: ToolCallState = batch.calls[i];
      if (c.callUid === callUid) {
        if (c.state !== 'pending') {
          res.code = 'CALL_NOT_PENDING';
          return res;
        }
        c.state = 'executing';
        res.ok = true;
        return res;
      }
    }
    res.code = 'CALL_NOT_FOUND';
    return res;
  }

  recordToolResult(batchId: string, callUid: string, outputText: string, isError: boolean = false): KernelResult {
    const res: KernelResult = new KernelResult();
    const batch: ToolBatchState | null = this.findBatch(batchId);
    if (batch === null || batch.state !== 'open') {
      res.code = 'BATCH_NOT_OPEN';
      return res;
    }
    let target: ToolCallState | null = null;
    for (let i: number = 0; i < batch.calls.length; i++) {
      if (batch.calls[i].callUid === callUid) {
        target = batch.calls[i];
        break;
      }
    }
    if (target === null || target.state !== 'executing') {
      res.code = 'CALL_NOT_EXECUTING';
      return res;
    }
    target.state = 'completed';
    target.resultText = outputText;
    target.isError = isError;
    // Seal when all calls terminal (completed|aborted|unknown).
    let allTerminal: boolean = true;
    for (let i: number = 0; i < batch.calls.length; i++) {
      const s: string = batch.calls[i].state;
      if (s === 'pending' || s === 'executing') {
        allTerminal = false;
        break;
      }
    }
    if (allTerminal) {
      for (let i: number = 0; i < batch.calls.length; i++) {
        const c: ToolCallState = batch.calls[i];
        const outText: string = c.state === 'completed' ? c.resultText : 'aborted';
        const outItem: ContextItem = ContextStateOps.appendToolOutput(this.state, c.callUid, outText, c.state === 'completed' ? c.isError : false);
        if (batch.legacyRefBase !== '') {
          outItem.legacyRef = batch.legacyRefBase + ':out:' + c.ordinal.toString();
        }
        batch.outputItemIds.push(outItem.itemId);
      }
      batch.state = 'sealed';
      res.status = 'TOOL_BATCH_SEALED';
    }
    res.ok = true;
    return res;
  }

  // Request failed / cancelled / overflow before any response was accepted: release the non-terminal
  // attempt so the next prepareTurn can plan again. History is untouched.
  failAttempt(attemptId: string, errorCode: string): KernelResult {
    const res: KernelResult = new KernelResult();
    const a: OutboundAttempt | null = this.findAttempt(attemptId);
    if (a === null) {
      res.code = 'NOT_FOUND';
      return res;
    }
    if (a.state !== 'prepared' && a.state !== 'armed') {
      res.code = 'NOT_TERMINAL';
      return res;
    }
    a.state = 'failed_request';
    a.errorCode = errorCode !== '' ? errorCode : 'request_failed';
    res.ok = true;
    res.status = 'ATTEMPT_FAILED';
    res.attemptId = attemptId;
    return res;
  }

  // Cancel in-flight tool execution: remaining calls become aborted, all calls seal with outputs,
  // and the active run closes conservatively (no partial tool batch keeps the state machine blocked).
  abortToolBatch(batchId: string, reasonText: string = ''): KernelResult {
    const res: KernelResult = new KernelResult();
    const batch: ToolBatchState | null = this.findBatch(batchId);
    if (batch === null) {
      res.code = 'BATCH_NOT_FOUND';
      return res;
    }
    if (batch.state !== 'open') {
      res.ok = true;
      res.status = 'TOOL_BATCH_SEALED';
      res.batchId = batchId;
      return res;
    }
    const reason: string = reasonText !== '' ? reasonText : '(执行被取消, 无结果)';
    for (let i: number = 0; i < batch.calls.length; i++) {
      const c: ToolCallState = batch.calls[i];
      if (c.state === 'completed') {
        continue;
      }
      c.state = 'aborted';
      c.resultText = reason;
      c.isError = true;
    }
    for (let i: number = 0; i < batch.calls.length; i++) {
      const c: ToolCallState = batch.calls[i];
      const text: string = c.state === 'completed' ? c.resultText : reason;
      const outItem: ContextItem = ContextStateOps.appendToolOutput(this.state, c.callUid, text, c.state === 'completed' ? c.isError : true);
      if (batch.legacyRefBase !== '') {
        outItem.legacyRef = batch.legacyRefBase + ':out:' + c.ordinal.toString();
      }
      batch.outputItemIds.push(outItem.itemId);
    }
    batch.state = 'sealed';
    res.ok = true;
    res.status = 'TOOL_BATCH_SEALED';
    res.batchId = batchId;
    return res;
  }

  // Process-restart recovery: stale non-terminal attempts are abandoned without touching history;
  // open tool batches seal conservatively (completed calls keep results; in-flight/unknown calls
  // get an explicit unknown-output marker) so no protocol-orphan tool call or blocking batch remains.
  recoverOnOpen(): KernelResult {
    const res: KernelResult = new KernelResult();
    let repaired: number = 0;
    for (let i: number = 0; i < this.state.attempts.length; i++) {
      const a: OutboundAttempt = this.state.attempts[i];
      if (a.kind === 'turn' && (a.state === 'prepared' || a.state === 'armed' ||
        a.state === 'delivery_unknown' || a.state === 'cancelled_unknown')) {
        a.state = 'failed_request';
        a.errorCode = 'recovered_after_restart';
        repaired++;
      } else if (a.kind === 'compaction' && (a.state === 'prepared' || a.state === 'armed')) {
        a.state = 'failed_validation';
        a.errorCode = 'recovered_after_restart';
        repaired++;
      }
    }
    for (let i: number = 0; i < this.state.toolBatches.length; i++) {
      const b: ToolBatchState = this.state.toolBatches[i];
      if (b.state !== 'open') {
        continue;
      }
      for (let k: number = 0; k < b.calls.length; k++) {
        const c: ToolCallState = b.calls[k];
        if (c.state !== 'completed') {
          c.state = 'unknown';
          c.resultText = '(执行结果未知: 进程中断)';
          c.isError = true;
        }
      }
      for (let k: number = 0; k < b.calls.length; k++) {
        const c: ToolCallState = b.calls[k];
        const outItem: ContextItem = ContextStateOps.appendToolOutput(this.state, c.callUid, c.resultText, c.isError);
        if (b.legacyRefBase !== '') {
          outItem.legacyRef = b.legacyRefBase + ':out:' + c.ordinal.toString();
        }
        b.outputItemIds.push(outItem.itemId);
      }
      b.state = 'sealed';
      repaired++;
    }
    if (repaired > 0) {
      this.state.activeRunId = '';
      const ev: ContextEvent = new ContextEvent();
      ev.eventType = 'recovered_after_restart';
      ev.payloadJson = '{"repaired":' + repaired.toString() + '}';
      this.state.events.push(ev);
      res.status = 'RECOVERED';
    } else {
      res.status = 'CLEAN';
    }
    res.ok = true;
    return res;
  }

  requestCompaction(): KernelResult {
    const res: KernelResult = new KernelResult();
    if (this.hasNonTerminalTurnAttempt() || this.hasActiveCompactionAttempt() || this.hasOpenToolBatch()) {
      res.code = 'BLOCKED_IN_FLIGHT';
      return res;
    }
    const t: ContextThreadState = this.activeThread();
    const a: OutboundAttempt = new OutboundAttempt();
    a.attemptId = 'at_' + this.state.nextAttemptNum.toString();
    this.state.nextAttemptNum++;
    a.kind = 'compaction';
    a.state = 'prepared';
    a.threadId = this.state.activeThreadId;
    a.baseGeneration = t.generation;
    a.baseHeadSequence = t.headSequence;
    a.baseCheckpointId = t.currentCheckpointId;
    a.requestDigest = ContextDigest.stateDigest(this.state, this.hash);
    this.state.attempts.push(a);
    if (this.state.activeRunId !== '') {
      this.state.compactionsInRun++;
    }
    res.ok = true;
    res.status = 'COMPACTION_REQUEST';
    res.attemptId = a.attemptId;
    return res;
  }

  recordCompactionResult(attemptId: string, resp: SummaryResponse, pinnedText: string = ''): KernelResult {
    const res: KernelResult = new KernelResult();
    const a: OutboundAttempt | null = this.findAttempt(attemptId);
    if (a === null || a.kind !== 'compaction') {
      res.code = 'NOT_FOUND';
      return res;
    }
    if (a.state !== 'armed') {
      res.code = 'NOT_ARMED';
      return res;
    }
    const t: ContextThreadState | null = ContextProjection.findThread(this.state, a.threadId);
    if (t === null || t.generation !== a.baseGeneration || t.headSequence !== a.baseHeadSequence || t.currentCheckpointId !== a.baseCheckpointId) {
      a.state = 'rejected';
      a.errorCode = 'STALE_PLAN';
      a.responseHash = resp.responseHash;
      res.code = 'STALE_PLAN';
      return res;
    }
    const input: SummaryValidationInput = new SummaryValidationInput();
    input.text = resp.summaryText;
    input.complete = resp.complete;
    input.finishReason = resp.finishReason;
    input.hasToolCalls = resp.hasToolCalls;
    input.estimatedOutputTokens = resp.estimatedOutputTokens;
    input.maxOutputTokens = resp.maxOutputTokens;
    const check: SummaryValidationResult = SummaryGate.validateBasic(input);
    if (!check.ok) {
      a.state = 'failed_validation';
      a.errorCode = check.reason;
      a.responseHash = resp.responseHash;
      this.recordUsage(a, resp.promptTokens, resp.completionTokens);
      res.code = check.reason;
      return res;
    }
    const cp = ContextStateOps.compactThread(this.state, resp.summaryText, pinnedText, 0);
    a.state = 'finished';
    a.summaryText = resp.summaryText;
    a.responseHash = resp.responseHash;
    this.recordUsage(a, resp.promptTokens, resp.completionTokens);
    this.state.pendingInvalidationReason = 'compaction';
    this.state.pendingInvalidationCheckpointId = cp.checkpointId;
    res.ok = true;
    res.status = 'INSTALLED';
    res.attemptId = a.attemptId;
    res.checkpointId = cp.checkpointId;
    return res;
  }
}
