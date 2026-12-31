// ContextSummary: free-text summary gate (Codex-style) + fixed 1M budget decision.
import { CONTEXT_BUDGET_TOKENS, AUTO_COMPACT_THRESHOLD_TOKENS, SummaryValidationInput, SummaryValidationResult } from './ContextTypes.ts';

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
