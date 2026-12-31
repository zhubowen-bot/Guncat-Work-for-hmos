// ContextStorage: pure storage accounting/quota policy for the v8 kernel.
// Default budget 256MB: soft warning at 90%, hard limit -> read-only (maintenance/compaction allowed).
// Active state, append-only archive, and audit logs are accounted conservatively in logical bytes.
import {
  ContextState, ContextItem, ContextEvent, ContextUsageRecord, OutboundAttempt,
} from './ContextTypes';

export const STORAGE_BUDGET_BYTES: number = 256 * 1024 * 1024;
export const STORAGE_SOFT_WARN_RATIO: number = 0.9;
export const KEEP_RECENT_FULL_CHECKPOINTS: number = 8;

export class StorageReport {
  totalBytes: number = 0;
  logicalStateBytes: number = 0;
  externalBytes: number = 0;
  activeItemBytes: number = 0;
  archivedBytes: number = 0;
  eventBytes: number = 0;
  auditBytes: number = 0;
  softLimitBytes: number = 0;
  hardLimitBytes: number = 0;
  level: string = 'ok'; // ok | soft_warning | hard_readonly
  archivedItemCount: number = 0;
  checkpointCount: number = 0;
}

export class ContextStorageGuard {
  // UTF-16-ish conservative text size proxy (2 bytes/code unit) + per-row overhead.
  static textBytes(text: string): number {
    return text.length * 2;
  }

  private static itemBytes(it: ContextItem): number {
    return ContextStorageGuard.textBytes(it.text) + ContextStorageGuard.textBytes(it.reasoning) +
      ContextStorageGuard.textBytes(it.reasoningItems) + ContextStorageGuard.textBytes(it.parsedText) +
      ContextStorageGuard.textBytes(it.thinkingSignature) + ContextStorageGuard.textBytes(it.redactedThinking) + 160;
  }

  static estimateStateBytes(state: ContextState): StorageReport {
    const report: StorageReport = new StorageReport();
    for (let i: number = 0; i < state.items.length; i++) {
      report.activeItemBytes += ContextStorageGuard.itemBytes(state.items[i]);
    }
    for (let i: number = 0; i < state.pendingArchivedItems.length; i++) {
      report.activeItemBytes += ContextStorageGuard.itemBytes(state.pendingArchivedItems[i]);
    }
    report.archivedBytes = state.archivedPayloadBytes * 2 + state.archivedItemCount * 64;
    report.archivedItemCount = state.archivedItemCount;
    for (let i: number = 0; i < state.events.length; i++) {
      const e: ContextEvent = state.events[i];
      report.eventBytes += ContextStorageGuard.textBytes(e.payloadJson) + 64;
    }
    for (let i: number = 0; i < state.usageRecords.length; i++) {
      const u: ContextUsageRecord = state.usageRecords[i];
      report.auditBytes += ContextStorageGuard.textBytes(u.model) + 96;
    }
    for (let i: number = 0; i < state.attempts.length; i++) {
      const a: OutboundAttempt = state.attempts[i];
      report.auditBytes += ContextStorageGuard.textBytes(a.summaryText) + ContextStorageGuard.textBytes(a.errorCode) +
        a.coveredItemIds.length * 16 + a.coveredInputIds.length * 16 + 160;
    }
    for (let i: number = 0; i < state.toolBatches.length; i++) {
      const b = state.toolBatches[i];
      report.auditBytes += 96;
      for (let k: number = 0; k < b.calls.length; k++) {
        report.auditBytes += ContextStorageGuard.textBytes(b.calls[k].resultText) + 96;
      }
    }
    for (let i: number = 0; i < state.budgetLedger.length; i++) {
      report.auditBytes += 160;
    }
    for (let i: number = 0; i < state.compactionRecords.length; i++) {
      report.auditBytes += 256;
    }
    for (let i: number = 0; i < state.hostSnapshots.length; i++) {
      report.auditBytes += ContextStorageGuard.textBytes(state.hostSnapshots[i].text) + 128;
    }
    for (let i: number = 0; i < state.pins.length; i++) {
      report.auditBytes += ContextStorageGuard.textBytes(state.pins[i].text) + 128;
    }
    report.auditBytes += state.checkpoints.length * 256 + state.threads.length * 256 +
      state.attachments.length * 160 + state.bindings.length * 160;
    report.checkpointCount = state.checkpoints.length;
    report.logicalStateBytes = report.activeItemBytes + report.archivedBytes + report.eventBytes + report.auditBytes;
    report.totalBytes = report.logicalStateBytes;
    return report;
  }

  static evaluate(state: ContextState, externalBytes: number = 0, budgetBytes: number = STORAGE_BUDGET_BYTES): StorageReport {
    const report: StorageReport = ContextStorageGuard.estimateStateBytes(state);
    const ext: number = externalBytes > 0 ? externalBytes : 0;
    report.externalBytes = ext;
    report.totalBytes = report.logicalStateBytes + ext;
    report.hardLimitBytes = budgetBytes;
    report.softLimitBytes = Math.floor(budgetBytes * STORAGE_SOFT_WARN_RATIO);
    if (report.totalBytes >= budgetBytes) {
      report.level = 'hard_readonly';
    } else if (report.totalBytes >= report.softLimitBytes) {
      report.level = 'soft_warning';
    } else {
      report.level = 'ok';
    }
    return report;
  }
}
