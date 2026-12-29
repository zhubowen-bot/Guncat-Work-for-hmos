import { common } from '@kit.AbilityKit';
import { fileIo } from '@kit.CoreFileKit';
import { util } from '@kit.ArkTS';
import { Conversation } from '../model/Conversation';
import { WorkFileService } from './WorkFileService';

// 独立标记先于删除存档落盘，确保重启清扫不会删除用户选择保留的工作区。
export class RetainedWorkspaces {
  private static dir(ctx: common.UIAbilityContext): string { return ctx.filesDir + '/retained_workspaces'; }
  private static path(ctx: common.UIAbilityContext, id: string): string {
    return RetainedWorkspaces.dir(ctx) + '/' + WorkFileService.workspaceDirName(id) + '.json';
  }
  static retain(ctx: common.UIAbilityContext, conv: Conversation): boolean {
    try {
      if (!fileIo.accessSync(RetainedWorkspaces.dir(ctx))) { fileIo.mkdirSync(RetainedWorkspaces.dir(ctx), true); }
      let f: fileIo.File = fileIo.openSync(RetainedWorkspaces.path(ctx, conv.id),
        fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
      try {
        let value: string = JSON.stringify({ id: conv.id, title: conv.title, mode: conv.mode, createdAt: conv.createdAt });
        let bytes: number = fileIo.writeSync(f.fd, value);
        if (bytes !== new util.TextEncoder().encodeInto(value).byteLength) { return false; }
        fileIo.fsyncSync(f.fd);
      } finally { fileIo.closeSync(f.fd); }
      return true;
    } catch (e) { return false; }
  }
  static list(ctx: common.UIAbilityContext): Conversation[] {
    let result: Conversation[] = [];
    try {
      let names: string[] = fileIo.listFileSync(RetainedWorkspaces.dir(ctx));
      for (let i: number = 0; i < names.length; i++) {
        if (!names[i].endsWith('.json')) { continue; }
        try {
          let raw: string = fileIo.readTextSync(RetainedWorkspaces.dir(ctx) + '/' + names[i]);
          let item: Conversation = Conversation.fromJson(JSON.parse(raw) as Record<string, Object>);
          if (item.id === '' || WorkFileService.workspaceDirName(item.id) + '.json' !== names[i]) {
            throw new Error('invalid retained workspace marker');
          }
          result.push(item);
        } catch (e) {
          // 即使标记内容损坏，仍保留按安全目录名访问文件的入口。
          let id: string = names[i].substring(0, names[i].length - 5);
          if (id !== '' && WorkFileService.workspaceDirName(id) === id) {
            let fallback: Conversation = new Conversation();
            fallback.id = id;
            fallback.title = '已保留的工作区';
            result.push(fallback);
          }
        }
      }
    } catch (e) {
      if (fileIo.accessSync(RetainedWorkspaces.dir(ctx))) { throw new Error('retained workspace markers unavailable'); }
    }
    return result;
  }
  // 清扫保护按标记文件名判断，标记内容损坏也不冒险删除用户文件。
  static protectedIds(ctx: common.UIAbilityContext): string[] {
    try {
      return fileIo.listFileSync(RetainedWorkspaces.dir(ctx)).filter((name: string): boolean => name.endsWith('.json'))
        .map((name: string): string => name.substring(0, name.length - 5));
    } catch (e) {
      // 无法读取保护目录时交由调用方停止孤儿清扫。
      if (fileIo.accessSync(RetainedWorkspaces.dir(ctx))) { throw new Error('retained workspace markers unavailable'); }
      return [];
    }
  }
  static forget(ctx: common.UIAbilityContext, id: string): void {
    try { fileIo.unlinkSync(RetainedWorkspaces.path(ctx, id)); } catch (e) { /* already absent */ }
  }
}
