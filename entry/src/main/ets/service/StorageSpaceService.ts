import { common } from '@kit.AbilityKit';
import { fileIo, storageStatistics } from '@kit.CoreFileKit';

export class StorageSnapshot {
  total: number = 0;
  free: number = 0;
  app: number = 0;
  installation: number = 0;
  cache: number = 0;
  data: number = 0;
  workspace: number = -1;
  history: number = -1;
  runtime: number = -1;
}

export class StorageSpaceService {
  static async scanSummary(): Promise<StorageSnapshot> {
    let stats: storageStatistics.BundleStats = await storageStatistics.getCurrentBundleStats();
    let result: StorageSnapshot = new StorageSnapshot();
    result.total = await storageStatistics.getTotalSize();
    result.free = await storageStatistics.getFreeSize();
    result.installation = stats.appSize;
    result.cache = stats.cacheSize;
    result.data = stats.dataSize;
    result.app = stats.appSize + stats.cacheSize + stats.dataSize;
    return result;
  }
  static async scanDetails(ctx: common.UIAbilityContext): Promise<StorageSnapshot> {
    let result: StorageSnapshot = new StorageSnapshot();
    result.workspace = await StorageSpaceService.measure(ctx.filesDir + '/workspaces');
    let archive: number = await StorageSpaceService.measure(ctx.filesDir + '/guncat_conversations.json');
    let backup: number = await StorageSpaceService.measure(ctx.filesDir + '/guncat_conversations.json.bak');
    let temp: number = await StorageSpaceService.measure(ctx.filesDir + '/guncat_conversations.json.tmp');
    let logs: number = await StorageSpaceService.measure(ctx.filesDir + '/sessions');
    result.history = archive < 0 || backup < 0 || temp < 0 || logs < 0 ? -1 : archive + backup + temp + logs;
    result.runtime = await StorageSpaceService.measure(ctx.filesDir + '/python');
    return result;
  }
  // 逐目录异步遍历且不跟随软链接；读取出错时显示不可用，不伪造 0。
  static async measure(path: string): Promise<number> {
    try {
      if (!await fileIo.access(path)) { return 0; }
      let pending: string[] = [path];
      let total: number = 0;
      while (pending.length > 0) {
        let current: string = pending.pop() as string;
        let info: fileIo.Stat = await fileIo.lstat(current);
        if (info.isSymbolicLink()) { total += info.size; continue; }
        if (info.isDirectory()) {
          let names: string[] = await fileIo.listFile(current);
          for (let i: number = 0; i < names.length; i++) { pending.push(current + '/' + names[i]); }
        } else { total += info.size; }
      }
      return total;
    } catch (e) { return -1; }
  }
  static async clearCache(ctx: common.UIAbilityContext): Promise<boolean> {
    // 活跃任务可能使用缓存中的临时文件，由调用方先判断是否正在运行。
    try {
      let names: string[] = await fileIo.listFile(ctx.cacheDir);
      for (let i: number = 0; i < names.length; i++) {
        await StorageSpaceService.remove(ctx.cacheDir + '/' + names[i]);
      }
      return true;
    } catch (e) { return false; }
  }
  private static async remove(path: string): Promise<void> {
    let stat: fileIo.Stat = await fileIo.lstat(path);
    if (stat.isDirectory() && !stat.isSymbolicLink()) {
      let names: string[] = await fileIo.listFile(path);
      for (let i: number = 0; i < names.length; i++) { await StorageSpaceService.remove(path + '/' + names[i]); }
      await fileIo.rmdir(path);
    } else { await fileIo.unlink(path); }
  }
  static size(bytes: number): string {
    if (bytes < 0) { return '暂不可用'; }
    if (bytes < 1024) { return bytes.toString() + ' B'; }
    let value: number = bytes;
    let units: string[] = ['B', 'KB', 'MB', 'GB', 'TB'];
    let unit: number = 0;
    while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
    return value.toFixed(value >= 100 ? 0 : 1) + ' ' + units[unit];
  }
  static percent(part: number, total: number): string {
    if (part < 0 || total <= 0) { return '—'; }
    let percent: number = part / total * 100;
    return percent > 0 && percent < 0.1 ? '<0.1%' : percent.toFixed(1) + '%';
  }
}
