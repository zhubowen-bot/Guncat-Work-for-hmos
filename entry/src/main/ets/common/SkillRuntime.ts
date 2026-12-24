// SkillRuntime: Skills v2 运行时纯逻辑（无 HarmonyOS 依赖，可在 Node harness 直接测试）
// 负责 id 归一、目录查找、资源白名单/文本判定、资源索引拼装、结果预算与安全释放路径。
import { Constants } from './Constants';
import { SkillCatalogEntry, SkillCatalogFile } from './SkillCatalog';

export class SkillFileResolution {
  target: string = '';
  allowed: boolean = false;
  binary: boolean = false;
  desc: string = '';
  error: string = '';
}

export class SkillRuntime {
  static normalizeId(raw: string): string {
    return raw.trim().toLowerCase();
  }

  static findEntry(catalog: SkillCatalogEntry[], rawId: string): SkillCatalogEntry | null {
    let id: string = SkillRuntime.normalizeId(rawId);
    for (let i: number = 0; i < catalog.length; i++) {
      if (catalog[i].id === id) {
        return catalog[i];
      }
    }
    return null;
  }

  static catalogIds(catalog: SkillCatalogEntry[]): string[] {
    let ids: string[] = [];
    for (let i: number = 0; i < catalog.length; i++) {
      ids.push(catalog[i].id);
    }
    return ids;
  }

  static normalizeFilePath(file: string): string {
    let t: string = file.trim().replace(/\\/g, '/');
    while (t.startsWith('./')) {
      t = t.substring(2);
    }
    return t;
  }

  // 可按文本 load_skill 的资源类型；二进制/模板资产必须先 extract_skill_assets。
  static isTextFile(path: string): boolean {
    let lower: string = path.toLowerCase();
    let exts: string[] = ['.md', '.txt', '.py', '.sh', '.json', '.yaml', '.yml', '.csv', '.tsv',
      '.html', '.htm', '.css', '.js', '.mjs', '.cjs', '.ts', '.jsx', '.tsx', '.tex', '.xml',
      '.svg', '.toml', '.ini', '.cfg', '.sql', '.r', '.jinja', '.j2'];
    for (let i: number = 0; i < exts.length; i++) {
      if (lower.endsWith(exts[i])) {
        return true;
      }
    }
    return false;
  }

  // 解析 load_skill 的 file 参数：只允许 SKILL.md 或 catalog 登记的路径；不读磁盘。
  static resolveFile(entry: SkillCatalogEntry, file: string): SkillFileResolution {
    let res: SkillFileResolution = new SkillFileResolution();
    let target: string = SkillRuntime.normalizeFilePath(file);
    if (target === '') {
      target = 'SKILL.md';
    }
    res.target = target;
    if (target === 'SKILL.md') {
      res.allowed = true;
      return res;
    }
    for (let i: number = 0; i < entry.files.length; i++) {
      if (entry.files[i].file === target) {
        res.allowed = true;
        res.desc = entry.files[i].desc;
        res.binary = !SkillRuntime.isTextFile(target);
        return res;
      }
    }
    let names: string[] = ['SKILL.md'];
    for (let i: number = 0; i < entry.files.length; i++) {
      names.push(entry.files[i].file);
    }
    res.error = 'ERROR: 技能 ' + entry.id + ' 没有 "' + file + '"。可用文件: ' + names.join(' / ');
    return res;
  }

  // 技能结果预算：仅 load_skill 使用技能专用上限；其余工具沿用通用上限。
  static resultLimit(toolName: string): number {
    if (toolName === 'load_skill') {
      return Constants.WORK_SKILL_RESULT_MAX_CHARS;
    }
    return Constants.WORK_RESULT_MAX_CHARS;
  }

  static resourceIndexText(entry: SkillCatalogEntry): string {
    let out: string = '\n\n---\n本技能随包资源（' + entry.files.length + ' 个；读取用 load_skill(name, file)，运行脚本/用模板先 extract_skill_assets(name)）：\n';
    for (let i: number = 0; i < entry.files.length; i++) {
      out += '- ' + entry.files[i].file + ' — ' + entry.files[i].desc + '\n';
    }
    return out;
  }

  static loadFooter(entry: SkillCatalogEntry, res: SkillFileResolution): string {
    if (res.target === 'SKILL.md') {
      return SkillRuntime.resourceIndexText(entry);
    }
    if (res.desc !== '') {
      return '\n\n---\n资源: ' + res.target + ' — ' + res.desc;
    }
    return '';
  }

  static isSafeResourceRel(path: string): boolean {
    if (path === '' || path.startsWith('/') || path.indexOf('\\') !== -1) {
      return false;
    }
    let parts: string[] = path.split('/');
    for (let i: number = 0; i < parts.length; i++) {
      if (parts[i] === '' || parts[i] === '.' || parts[i] === '..') {
        return false;
      }
    }
    return true;
  }

  // extract_skill_assets 的目标相对路径：仅从已校验目录取 id/file，再拒绝异常相对路径。
  static extractRelPath(id: string, file: string): string {
    let safeId: string = SkillRuntime.normalizeId(id);
    if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(safeId) || !SkillRuntime.isSafeResourceRel(file)) {
      return '';
    }
    return '.skills/' + safeId + '/' + file;
  }
}
