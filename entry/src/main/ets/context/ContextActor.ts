// ContextActor: single-writer transactional command wrapper around ContextSqlStore + kernel state.
// Ledger idempotency + commit-unknown reconciliation; platform code calls this through ContextRdbDriver.
import { ContextState, HashProvider } from './ContextTypes';
import { SqlDriver, ContextSqlStore, LedgerEntry } from './ContextSqlStore';
import { ContextDigest } from './ContextDigest';
import { ContextStateOps } from './ContextStateOps';
import { ContextStorageGuard, StorageReport, STORAGE_BUDGET_BYTES } from './ContextStorage';

export class CommandOutcome {
  ok: boolean = false;
  replayed: boolean = false;
  committed: boolean = true;
  txnId: string = '';
  message: string = '';
  resultJson: string = '';
}

export class ContextActor {
  private driver: SqlDriver;
  private hash: HashProvider;
  private epoch: number;
  private storageBudgetBytes: number;
  private externalBytesProvider: (() => number) | null;
  state: ContextState;

  constructor(driver: SqlDriver, hash: HashProvider, epoch: number = 1, storageBudgetBytes: number = 0,
    externalBytesProvider: (() => number) | null = null) {
    this.driver = driver;
    this.hash = hash;
    this.epoch = epoch;
    this.storageBudgetBytes = storageBudgetBytes > 0 ? storageBudgetBytes : STORAGE_BUDGET_BYTES;
    this.externalBytesProvider = externalBytesProvider;
    ContextSqlStore.init(driver);
    this.state = ContextSqlStore.loadState(driver);
  }

  getEpoch(): number {
    return this.epoch;
  }

  reload(): void {
    this.state = ContextSqlStore.loadState(this.driver);
  }

  // Submit a mutation; idempotent by txnId; if commit throws, reconcile with ledger:
  // - ledger exists committed: state committed, return committed outcome (lost response);
  // - ledger absent: rollback/reload old state, return failure.
  // Hard read-only allows only maintenance/reducing commands: compaction lifecycle, in-flight tool
  // sealing, cancellation/failure recovery and unpinning; new turns/inputs/ingestion/fork are rejected.
  private static isAllowedAtHardLimit(commandType: string): boolean {
    return commandType === 'record_compaction' || commandType === 'request_compaction' ||
      commandType === 'arm_attempt' || commandType === 'fail_attempt' || commandType === 'abort_tool_batch' ||
      commandType === 'record_tool' || commandType === 'begin_tool' || commandType === 'record_tool_image' ||
      commandType === 'recover_after_restart' || commandType === 'update_profile' || commandType === 'unpin_item' ||
      commandType === 'complete_turn';
  }

  private externalBytes(): number {
    if (this.externalBytesProvider === null) {
      return 0;
    }
    try {
      const n: number = this.externalBytesProvider();
      return n > 0 ? n : 0;
    } catch (e) {
      return 0;
    }
  }

  storageReport(): StorageReport {
    return ContextStorageGuard.evaluate(this.state, this.externalBytes(), this.storageBudgetBytes);
  }

  submit(txnId: string, commandType: string, mutate: (state: ContextState) => string): CommandOutcome {
    const out: CommandOutcome = new CommandOutcome();
    out.txnId = txnId;
    const existing: LedgerEntry | null = ContextSqlStore.lookupLedger(this.driver, txnId);
    if (existing !== null) {
      out.ok = true;
      out.replayed = true;
      out.resultJson = existing.resultJson;
      this.reload();
      return out;
    }
    // Mutate the live state in place: the SQL transaction is the rollback authority, and on any
    // failure we reload the committed state from the database. This avoids O(state size) deep copies
    // per command during long runs (raw items are archived out on compaction).
    // Only commands that can add new data need the hard-limit gate. Maintenance/tool lifecycle
    // commands are always allowed at the hard limit and previously paid a full-state storage scan
    // (including an attachment directory walk) on every single tool begin/record.
    if (!ContextActor.isAllowedAtHardLimit(commandType)) {
      const storage: StorageReport = ContextStorageGuard.evaluate(this.state, this.externalBytes(), this.storageBudgetBytes);
      if (storage.level === 'hard_readonly') {
        out.ok = false;
        out.committed = false;
        out.message = 'STORAGE_HARD_LIMIT_READONLY';
        return out;
      }
    }
    const working: ContextState = this.state;
    let resultJson: string = '{}';
    try {
      resultJson = mutate(working);
    } catch (e) {
      this.reload();
      out.ok = false;
      out.committed = false;
      out.message = (e as Error).message !== undefined ? (e as Error).message : 'MUTATION_FAILED';
      return out;
    }
    const postDigest: string = ContextDigest.stateDigest(working, this.hash);
    try {
      ContextSqlStore.commitState(this.driver, working, txnId, commandType, this.epoch, this.hash, postDigest, resultJson);
      working.pendingArchivedItems = [];
      working.pendingImportedLegacyRefs = [];
      working.dirtyItemIds = [];
      working.dirtyAttemptIds = [];
      working.dirtyBatchIds = [];
      working.dirtyBudgetIds = [];
      out.ok = true;
      out.committed = true;
      out.resultJson = resultJson;
      return out;
    } catch (e) {
      const led: LedgerEntry | null = ContextSqlStore.lookupLedger(this.driver, txnId);
      if (led !== null) {
        // commit succeeded but response was lost; reload committed state and report committed
        this.reload();
        out.ok = true;
        out.committed = true;
        out.replayed = true;
        out.resultJson = led.resultJson;
        return out;
      }
      this.reload();
      out.ok = false;
      out.committed = false;
      out.message = (e as Error).message !== undefined ? (e as Error).message : 'COMMIT_FAILED';
      return out;
    }
  }
}
