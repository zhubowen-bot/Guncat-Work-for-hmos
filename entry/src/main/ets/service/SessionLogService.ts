// SessionLogService: 工作模式会话事件日志(对齐 DeepSeek Harness 的 append-only session log)
// 每个会话一个 JSONL 文件: <filesDir>/sessions/<convId>.jsonl, 首行 header, 其余为事件。
// "进入模型请求的都要留痕" —— 事件在写盘后才有资格进入后续请求, 崩溃后可据日志恢复/审计;
// session_search 工具据此检索历史。轻量追加写, 与 Preferences 会话存档( UI 状态)互补。
import { fileIo } from '@kit.CoreFileKit';
import { common } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { Constants } from '../common/Constants';
import { OrphanSweep } from '../common/OrphanSweep';

export class SessionLogService {
  private static openFiles: Map<string, fileIo.File> = new Map();
  // 打开顺序, 用于把常驻句柄限制在上限内。旧实现每个会话一个句柄且只在删除会话时
  // 关闭, 用户浏览/切换几十个会话后 fd 会一直涨。
  private static openOrder: string[] = [];
  private static readonly MAX_OPEN_FILES: number = 8;
  private static readonly READ_CHUNK_BYTES: number = 64 * 1024;
  private static lastWriteError: string = '';

  static getLastWriteError(): string {
    return SessionLogService.lastWriteError;
  }

  private static closeOldest(): void {
    if (SessionLogService.openOrder.length === 0) {
      return;
    }
    const oldest: string = SessionLogService.openOrder.shift() as string;
    const file: fileIo.File | undefined = SessionLogService.openFiles.get(oldest);
    if (file !== undefined) {
      try {
        fileIo.closeSync(file);
      } catch (e) {
        // ignore
      }
      SessionLogService.openFiles.delete(oldest);
    }
  }

  private static filePath(context: common.UIAbilityContext, convId: string): string {
    let safe: string = SessionLogService.logName(convId);
    return context.filesDir + '/' + Constants.WORK_SESSIONS_DIR + '/' + safe + '.jsonl';
  }

  // 追加一条事件(JSON 对象序列化为单行); 写入失败静默(日志不能拖垮主流程)
  static append(context: common.UIAbilityContext, convId: string,
    type: string, payload: Record<string, Object>): void {
    try {
      let abs: string = SessionLogService.filePath(context, convId);
      let file: fileIo.File | undefined = SessionLogService.openFiles.get(convId);
      if (file === undefined) {
        let dir: string = context.filesDir + '/' + Constants.WORK_SESSIONS_DIR;
        if (!fileIo.accessSync(dir)) {
          fileIo.mkdirSync(dir, true);
        }
        while (SessionLogService.openOrder.length >= SessionLogService.MAX_OPEN_FILES) {
          SessionLogService.closeOldest();
        }
        // 只有真正的新文件才写 header。LRU 关闭后重开同一个日志时再写一次
        // 会把 session header 插到 JSONL 中间, 解析方会以为这是新会话。
        let headerNeeded: boolean = false;
        try {
          headerNeeded = !fileIo.accessSync(abs) || fileIo.statSync(abs).size === 0;
        } catch (e) {
          headerNeeded = true;
        }
        file = fileIo.openSync(abs,
          fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.APPEND);
        SessionLogService.openFiles.set(convId, file);
        SessionLogService.openOrder.push(convId);
        if (headerNeeded) {
          let header: Record<string, Object> = {
            'type': 'session',
            'version': 1,
            'id': convId,
            'createdAt': Date.now()
          };
          SessionLogService.writeLine(file, header);
        }
      }
      let event: Record<string, Object> = { 'type': type, 'ts': Date.now() };
      let keys: string[] = Object.keys(payload);
      for (let i: number = 0; i < keys.length; i++) {
        event[keys[i]] = payload[keys[i]];
      }
      SessionLogService.writeLine(file, event);
      SessionLogService.lastWriteError = '';
    } catch (e) {
      // 日志失败不影响主流程
      let err: Error = e as Error;
      let msg: string = err.message !== undefined && err.message !== '' ?
        err.message : String(e);
      SessionLogService.lastWriteError = msg === '' ? 'append failed' : msg;
    }
  }

  private static writeLine(file: fileIo.File, obj: Record<string, Object>): void {
    // 直接写 string, 省掉 TextEncoder + ArrayBuffer 的整份复制(日志每步都在写)
    fileIo.writeSync(file.fd, JSON.stringify(obj) + '\n');
  }

  // 读取指定会话的日志全文(会话日志检索工具用); 分块流式解码 UTF-8, 不截断
  static readAll(context: common.UIAbilityContext, convId: string): string {
    try {
      let abs: string = SessionLogService.filePath(context, convId);
      if (!fileIo.accessSync(abs)) {
        return '';
      }
      let stat: fileIo.Stat = fileIo.statSync(abs);
      if (stat.size <= 0) {
        return '';
      }
      let size: number = stat.size;
      let buffer: ArrayBuffer = new ArrayBuffer(
        Math.min(SessionLogService.READ_CHUNK_BYTES, size));
      let file: fileIo.File = fileIo.openSync(abs, fileIo.OpenMode.READ_ONLY);
      try {
        let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
        let chunks: string[] = [];
        let pos: number = 0;
        let atStart: boolean = true;
        while (pos < size) {
          let want: number = Math.min(buffer.byteLength, size - pos);
          let readLen: number = fileIo.readSync(file.fd, buffer, { offset: pos, length: want });
          if (readLen <= 0) {
            throw new Error('会话日志读取不完整');
          }
          let part: string = decoder.decodeToString(
            new Uint8Array(buffer, 0, readLen), { stream: true });
          if (atStart && part.length > 0) {
            atStart = false;
            if (part.charCodeAt(0) === 0xFEFF) {
              part = part.substring(1);
            }
          }
          if (part !== '') {
            chunks.push(part);
          }
          pos += readLen;
        }
        let tail: string = decoder.decodeToString(new Uint8Array(0), { stream: false });
        if (tail !== '') {
          if (atStart && tail.charCodeAt(0) === 0xFEFF) {
            tail = tail.substring(1);
          }
          if (tail !== '') {
            chunks.push(tail);
          }
        }
        if (pos < size) {
          return '';
        }
        return chunks.join('');
      } finally {
        fileIo.closeSync(file.fd);
      }
    } catch (e) {
      return '';
    }
  }

  // 会话关闭/删除时释放句柄并可选删除日志
  static close(context: common.UIAbilityContext, convId: string, deleteLog: boolean): void {
    let file: fileIo.File | undefined = SessionLogService.openFiles.get(convId);
    if (file !== undefined) {
      try {
        fileIo.closeSync(file);
      } catch (e) {
        // ignore
      }
      SessionLogService.openFiles.delete(convId);
      const at: number = SessionLogService.openOrder.indexOf(convId);
      if (at >= 0) {
        SessionLogService.openOrder.splice(at, 1);
      }
    }
    if (deleteLog) {
      try {
        let abs: string = SessionLogService.filePath(context, convId);
        if (fileIo.accessSync(abs)) {
          fileIo.unlinkSync(abs);
        }
      } catch (e) {
        // ignore
      }
    }
  }

  // 会话 id 在磁盘上的文件名(不含 .jsonl); 启动清扫按同一口径换算存活会话
  static logName(convId: string): string {
    return convId.replace(/[^A-Za-z0-9_-]/g, '_');
  }

  // 启动清扫: 删掉没有对应会话的事件日志(与工作区同一口径, 见 WorkFileService.gcOrphanWorkspaces)。
  // 返回删掉的份数; 单个失败只跳过。
  static gcOrphans(context: common.UIAbilityContext, liveConvIds: string[]): number {
    let dir: string = context.filesDir + '/' + Constants.WORK_SESSIONS_DIR;
    if (!fileIo.accessSync(dir)) {
      return 0;
    }
    let names: string[] = [];
    try {
      names = fileIo.listFileSync(dir);
    } catch (e) {
      return 0;
    }
    let ids: string[] = [];
    for (let i: number = 0; i < names.length; i++) {
      let name: string = names[i];
      if (!name.endsWith('.jsonl')) {
        continue;
      }
      ids.push(name.substring(0, name.length - '.jsonl'.length));
    }
    let live: string[] = [];
    for (let i: number = 0; i < liveConvIds.length; i++) {
      live.push(SessionLogService.logName(liveConvIds[i]));
    }
    let orphans: string[] = OrphanSweep.orphans(ids, live);
    let removed: number = 0;
    for (let i: number = 0; i < orphans.length; i++) {
      let abs: string = dir + '/' + orphans[i] + '.jsonl';
      // 先把可能还开着的句柄关掉(孤儿不该有, 但崩溃恢复后可能残留)
      let file: fileIo.File | undefined = SessionLogService.openFiles.get(orphans[i]);
      if (file !== undefined) {
        try {
          fileIo.closeSync(file);
        } catch (e) {
          // ignore
        }
        SessionLogService.openFiles.delete(orphans[i]);
      }
      try {
        if (fileIo.accessSync(abs)) {
          fileIo.unlinkSync(abs);
          removed++;
        }
      } catch (e) {
        // 单个失败不影响其它
      }
    }
    return removed;
  }
}
