import { common } from '@kit.AbilityKit';
import { StorageManager } from '../data/StorageManager';

export class StorageCleanupSettings {
  static readonly ENABLED: string = 'storage_cleanup_enabled';
  static readonly DAYS: string = 'storage_cleanup_days';
  static readonly WORKSPACES: string = 'storage_cleanup_workspaces';
  static async days(ctx: common.UIAbilityContext): Promise<number> {
    let raw: string = await StorageManager.loadString(ctx, StorageCleanupSettings.DAYS, '90');
    let days: number = Number(raw);
    return days === 30 || days === 90 || days === 180 || days === 365 ? days : 90;
  }
}
