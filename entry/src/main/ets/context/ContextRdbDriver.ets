// ContextRdbDriver: HarmonyOS relationalStore adapter for v8 ContextSqlStore (single-writer per session).
// Uses synchronous RDB APIs available in the local SDK: getRdbStoreSync, executeSync, querySqlSync.
import { relationalStore } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';
import { SqlDriver } from './ContextSqlStore';

export class ContextRdbDriver extends SqlDriver {
  private store: relationalStore.RdbStore;
  private dbName: string;
  private context: common.UIAbilityContext;
  private config: relationalStore.StoreConfig;

  constructor(context: common.UIAbilityContext, dbName: string) {
    super();
    this.dbName = dbName;
    this.context = context;
    const config: relationalStore.StoreConfig = {
      name: dbName,
      securityLevel: relationalStore.SecurityLevel.S1,
      encrypt: true,
    };
    this.config = config;
    this.store = relationalStore.getRdbStoreSync(context, config);
  }

  getDbName(): string {
    return this.dbName;
  }

  close(): Promise<void> {
    return this.store.close();
  }

  static async deleteDatabase(context: common.UIAbilityContext, dbName: string): Promise<void> {
    const config: relationalStore.StoreConfig = {
      name: dbName,
      securityLevel: relationalStore.SecurityLevel.S1,
      encrypt: true,
    };
    await relationalStore.deleteRdbStore(context, config);
  }

  private toValueTypes(binds: Object[]): relationalStore.ValueType[] {
    const out: relationalStore.ValueType[] = [];
    for (let i: number = 0; i < binds.length; i++) {
      out.push(binds[i] as relationalStore.ValueType);
    }
    return out;
  }

  execute(sql: string, binds: Object[] = []): void {
    if (binds.length === 0) {
      this.store.executeSync(sql);
    } else {
      this.store.executeSync(sql, this.toValueTypes(binds));
    }
  }

  query(sql: string, binds: Object[] = []): Object[] {
    const rs: relationalStore.ResultSet = binds.length === 0 ?
      this.store.querySqlSync(sql) : this.store.querySqlSync(sql, this.toValueTypes(binds));
    const rows: Object[] = [];
    try {
      const cols: string[] = rs.getColumnNames();
      while (rs.goToNextRow()) {
        const rec: Record<string, Object> = {};
        for (let i: number = 0; i < cols.length; i++) {
          if (rs.isColumnNull(i)) {
            rec[cols[i]] = '';
          } else {
            rec[cols[i]] = rs.getValue(i) as Object;
          }
        }
        rows.push(rec as Object);
      }
    } finally {
      rs.close();
    }
    return rows;
  }

  begin(): void {
    this.store.beginTransaction();
  }

  commit(): void {
    this.store.commit();
  }

  rollback(): void {
    this.store.rollBack();
  }
}
