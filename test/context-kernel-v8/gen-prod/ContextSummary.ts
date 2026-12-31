// ContextSummary: free-text summary gate (Codex-style) + fixed 1M budget decision.
import { CONTEXT_BUDGET_TOKENS, AUTO_COMPACT_THRESHOLD_TOKENS, SummaryValidationInput, SummaryValidationResult, BudgetLedgerEntry } from './ContextTypes.ts';

export class SummaryGate {
  // Basic checks only. Deliberately NO sections/markers/citations/alias/structure checks.
  static validateBasic(input: SummaryValidationInput): SummaryValidationResult {
    const r: SummaryValidationResult = new SummaryValidationResult();
    if (input.complete !== true) {
      r.reason = 'incomplete_response';
      return r;
    }
    const fr: string = (input.finishReason || '').trim().toLowerCase();
    if (!(fr === 'stop' || fr === 'end_turn' || fr === 'completed')) {
      r.reason = 'invalid_finish';
      return r;
    }
    if (input.hasToolCalls || input.toolCallCount > 0) {
      r.reason = 'tool_calls_in_summary';
      return r;
    }
    if (typeof input.text !== 'string' || input.text.trim() === '') {
      r.reason = 'empty_summary';
      return r;
    }
    const maxOut: number = input.maxOutputTokens > 0 ? input.maxOutputTokens : 32768;
    if (input.estimatedOutputTokens > maxOut) {
      r.reason = 'too_long';
      return r;
    }
    r.ok = true;
    return r;
  }
}

export class BudgetDecision {
  ok: boolean = false;
  needsCompact: boolean = false;
  code: string = '';
}

export class FixedBudget {
  static supportsModelWindow(contextWindowTokens: number): boolean {
    return contextWindowTokens >= CONTEXT_BUDGET_TOKENS;
  }

  static decide(estimatedTokens: number, contextWindowTokens: number = CONTEXT_BUDGET_TOKENS): BudgetDecision {
    const d: BudgetDecision = new BudgetDecision();
    if (!FixedBudget.supportsModelWindow(contextWindowTokens)) {
      d.code = 'UNSUPPORTED_SMALL_WINDOW_MODEL';
      return d;
    }
    if (estimatedTokens > contextWindowTokens) {
      d.code = 'BLOCKED_CONTEXT_CAPACITY';
      return d;
    }
    d.ok = true;
    d.needsCompact = estimatedTokens > AUTO_COMPACT_THRESHOLD_TOKENS;
    return d;
  }
}


// Evaluated budget result (raw + calibrated estimate, fixed policy thresholds).
export class BudgetEvaluation {
  rawEstimateTokens: number = 0;
  calibratedEstimateTokens: number = 0;
  effectiveEstimateTokens: number = 0; // conservative: max(raw, calibrated)
  calibrationRatio: number = 1;
  thresholdTokens: number = AUTO_COMPACT_THRESHOLD_TOKENS;
  hardLimitTokens: number = CONTEXT_BUDGET_TOKENS;
  needsCompact: boolean = false;
  overHard: boolean = false;
  supported: boolean = true;
  code: string = '';
  ok: boolean = true;
}

// Fixed 1M / 850k budget policy with conservative calibration from the last real provider usage.
// If provider usage shows the frame estimate underestimates tokens, the ratio scales it up;
// if it overestimates, we keep the raw estimate (never under-count the window).
export class BudgetLedger {
  static latestCalibrationRatio(entries: BudgetLedgerEntry[]): number {
    for (let i: number = entries.length - 1; i >= 0; i--) {
      const e: BudgetLedgerEntry = entries[i];
      if (e.kind === 'turn' && e.providerPromptTokens > 0 && e.rawEstimateTokens > 0) {
        let ratio: number = e.providerPromptTokens / e.rawEstimateTokens;
        if (ratio < 1) {
          return 1;
        }
        if (ratio < 0.25) {
          return 0.25;
        }
        if (ratio > 4) {
          return 4;
        }
        return ratio;
      }
    }
    return 1;
  }

  static evaluate(rawEstimateTokens: number, entries: BudgetLedgerEntry[], contextWindowTokens: number = CONTEXT_BUDGET_TOKENS): BudgetEvaluation {
    const out: BudgetEvaluation = new BudgetEvaluation();
    out.rawEstimateTokens = rawEstimateTokens;
    const ratio: number = BudgetLedger.latestCalibrationRatio(entries);
    out.calibrationRatio = ratio;
    out.calibratedEstimateTokens = Math.ceil(rawEstimateTokens * ratio);
    out.effectiveEstimateTokens = out.calibratedEstimateTokens > rawEstimateTokens ?
      out.calibratedEstimateTokens : rawEstimateTokens;
    out.thresholdTokens = AUTO_COMPACT_THRESHOLD_TOKENS;
    out.hardLimitTokens = contextWindowTokens;
    out.supported = FixedBudget.supportsModelWindow(contextWindowTokens);
    if (!out.supported) {
      out.ok = false;
      out.code = 'UNSUPPORTED_SMALL_WINDOW_MODEL';
      return out;
    }
    if (out.effectiveEstimateTokens > contextWindowTokens) {
      out.ok = false;
      out.overHard = true;
      out.code = 'BLOCKED_CONTEXT_CAPACITY';
      return out;
    }
    out.ok = true;
    out.needsCompact = out.effectiveEstimateTokens > AUTO_COMPACT_THRESHOLD_TOKENS;
    out.code = out.needsCompact ? 'needs_compact' : 'ok';
    return out;
  }
}


// Policy for overflow fallback on summary INPUT ONLY (never mutates kernel history):
// system messages and explicit protected context (pinned constraints / prior summary / host aggregate)
// are never dropped; oldest unprotected messages are selected first in a chunk per retry.
export class SummaryInputTrim {
  static selectDropIndices(protectedFlags: boolean[], systemFlags: boolean[], fraction: number = 0.2): number[] {
    const candidates: number[] = [];
    for (let i: number = 0; i < protectedFlags.length; i++) {
      const sys: boolean = i < systemFlags.length ? systemFlags[i] : false;
      if (!sys && protectedFlags[i] !== true) {
        candidates.push(i);
      }
    }
    if (candidates.length === 0) {
      return [];
    }
    let drop: number = Math.floor(candidates.length * fraction);
    if (drop < 1) {
      drop = 1;
    }
    if (drop > candidates.length) {
      drop = candidates.length;
    }
    const out: number[] = [];
    for (let i: number = 0; i < drop; i++) {
      out.push(candidates[i]);
    }
    return out;
  }
}
