// ContextActor: single-writer transactional command wrapper around ContextSqlStore + kernel state.
// Ledger idempotency + commit-unknown reconciliation; platform code calls this through ContextRdbDriver.
import { ContextState, HashProvider } from './ContextTypes.ts';
import { SqlDriver, ContextSqlStore, LedgerEntry } from './ContextSqlStore.ts';
import { ContextDigest } from './ContextDigest.ts';
import { ContextStateOps } from './ContextStateOps.ts';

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
  state: ContextState;

  constructor(driver: SqlDriver, hash: HashProvider, epoch: number = 1) {
    this.driver = driver;
    this.hash = hash;
    this.epoch = epoch;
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
    const working: ContextState = this.state;
    let resultJson: string = '{}';
    try {
      resultJson = mutate(working);
    } catch (e) {
      this.reload();
      out.ok = false;
      out.message = (e as Error).message !== undefined ? (e as Error).message : 'MUTATION_FAILED';
      return out;
    }
    const postDigest: string = ContextDigest.stateDigest(working, this.hash);
    try {
      ContextSqlStore.commitState(this.driver, working, txnId, commandType, this.epoch, this.hash, postDigest, resultJson);
      working.pendingArchivedItems = [];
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
