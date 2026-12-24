// WorkSkillService: 工作模式的「技能」注册、加载与资源释放（v2）
// 技能 = rawfile/skills/<id>/ 下的标准 Agent Skill（SKILL.md + references/scripts/assets）。
// 元数据由 tooling/skills.py 从 frontmatter 生成到 SkillCatalog.ts，不再手写巨型注册表；
// 系统提示词只注入紧凑目录，模型通过 list_skills / load_skill 按需加载正文，
// 需要运行随包脚本时用 extract_skill_assets 释放到工作区 .skills/<id>/。
import { common } from '@kit.AbilityKit';
import { fileIo } from '@kit.CoreFileKit';
import { util } from '@kit.ArkTS';
import { Constants } from '../common/Constants';
import { ToolRegistry, SkillMeta, SkillFileMeta } from '../common/ToolRegistry';
import { SkillDirectoryFormatter } from '../common/SkillDirectoryFormatter';
import { SKILL_CATALOG, SkillCatalogEntry, SkillCatalogFile } from '../common/SkillCatalog';

export class WorkSkillService {
  // 技能是否已同步进 ToolRegistry(skill 作为首类插件)
  private static skillsSynced: boolean = false;

  private static ensureToolSkills(): void {
    if (WorkSkillService.skillsSynced) {
      return;
    }
    for (let i: number = 0; i < SKILL_CATALOG.length; i++) {
      let c: SkillCatalogEntry = SKILL_CATALOG[i];
      let meta: SkillMeta = new SkillMeta();
      meta.id = c.id;
      meta.name = c.name;
      meta.description = c.description;
      for (let f: number = 0; f < c.files.length; f++) {
        let cf: SkillCatalogFile = c.files[f];
        let fm: SkillFileMeta = new SkillFileMeta();
        fm.file = cf.file;
        fm.desc = cf.desc;
        meta.files.push(fm);
      }
      ToolRegistry.registerSkill(meta);
    }
    WorkSkillService.skillsSynced = true;
  }

  static catalogEntry(id: string): SkillCatalogEntry | null {
    for (let i: number = 0; i < SKILL_CATALOG.length; i++) {
      if (SKILL_CATALOG[i].id === id) {
        return SKILL_CATALOG[i];
      }
    }
    return null;
  }

  static catalog(): SkillCatalogEntry[] {
    return SKILL_CATALOG;
  }

  // list_skills 输出: 按类别分组的紧凑技能清单(触发语义 + 资源索引)
  static listText(): string {
    WorkSkillService.ensureToolSkills();
    return SkillDirectoryFormatter.listText(SKILL_CATALOG);
  }

  // @deprecated 请使用 promptSectionWithMode(mode); 保留默认 full_index 兼容
  static promptSection(): string {
    WorkSkillService.ensureToolSkills();
    return SkillDirectoryFormatter.format(SKILL_CATALOG, SkillDirectoryFormatter.MODE_FULL_INDEX);
  }

  // 按目录模式生成技能提示词(full_index 完整目录 / trigger_only 渐进披露)
  static promptSectionWithMode(mode: string): string {
    WorkSkillService.ensureToolSkills();
    return SkillDirectoryFormatter.format(SKILL_CATALOG, mode);
  }

  // 交互模式的技能段: 仅列 interactive=true 的格式技能, 且不加载任何技能。
  static interactiveIndex(): string {
    WorkSkillService.ensureToolSkills();
    return SkillDirectoryFormatter.interactiveIndex(SKILL_CATALOG);
  }

  // 内部: 技能文件是否是可按文本加载的资源类型
  private static isTextFile(path: string): boolean {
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

  private static ensureDirRecursive(dir: string): void {
    if (fileIo.accessSync(dir)) {
      return;
    }
    let parent: string = '';
    let idx: number = dir.lastIndexOf('/');
    if (idx > 0) {
      parent = dir.substring(0, idx);
    }
    if (parent !== '' && !fileIo.accessSync(parent)) {
      WorkSkillService.ensureDirRecursive(parent);
    }
    fileIo.mkdirSync(dir, true);
  }

  private static async writeRawToFile(context: common.UIAbilityContext, rawPath: string, absPath: string): Promise<void> {
    let raw: Uint8Array = await context.resourceManager.getRawFileContent(rawPath);
    let parent: string = absPath.substring(0, absPath.lastIndexOf('/'));
    WorkSkillService.ensureDirRecursive(parent);
    let file: fileIo.File = fileIo.openSync(absPath,
      fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
    try {
      let buffer: ArrayBuffer = raw.buffer as ArrayBuffer;
      if (raw.byteOffset !== 0 || raw.byteLength !== buffer.byteLength) {
        buffer = raw.slice().buffer as ArrayBuffer;
      }
      fileIo.writeSync(file.fd, buffer);
    } finally {
      fileIo.closeSync(file);
    }
  }

  // load_skill: 读取技能文档。只允许 SKILL.md 与 catalog 登记过的文本资源（防路径探测）。
  static async load(context: common.UIAbilityContext, skillId: string, file: string): Promise<string> {
    WorkSkillService.ensureToolSkills();
    let id: string = skillId.trim().toLowerCase();
    let entry: SkillCatalogEntry | null = WorkSkillService.catalogEntry(id);
    if (entry === null) {
      let ids: string[] = [];
      for (let i: number = 0; i < SKILL_CATALOG.length; i++) {
        ids.push(SKILL_CATALOG[i].id);
      }
      return 'ERROR: 未知技能 "' + skillId + '"。可用技能: ' + ids.join(' / ');
    }
    let target: string = file.trim().replace(/\\/g, '/');
    if (target === '') {
      target = 'SKILL.md';
    }
    let allowed: boolean = target === 'SKILL.md';
    let desc: string = '';
    for (let i: number = 0; i < entry.files.length; i++) {
      if (entry.files[i].file === target) {
        allowed = true;
        desc = entry.files[i].desc;
        break;
      }
    }
    if (!allowed) {
      let names: string[] = ['SKILL.md'];
      for (let i: number = 0; i < entry.files.length; i++) {
        names.push(entry.files[i].file);
      }
      return 'ERROR: 技能 ' + entry.id + ' 没有 "' + file + '"。可用文件: ' + names.join(' / ');
    }
    let rawPath: string = 'skills/' + entry.id + '/' + target;
    if (!WorkSkillService.isTextFile(target)) {
      return 'ERROR: 技能资源 ' + target + ' 是二进制/不可按文本加载；请先调用 extract_skill_assets("' +
        entry.id + '") 释放到工作区 .skills/' + entry.id + '/ 后直接读取/运行。';
    }
    try {
      let raw: Uint8Array = await context.resourceManager.getRawFileContent(rawPath);
      let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
      let text: string = decoder.decodeToString(raw, { stream: false });
      if (text.trim() === '') {
        return 'ERROR: 技能文件为空: ' + rawPath;
      }
      if (text.length > Constants.WORK_SKILL_MAX_CHARS) {
        text = text.substring(0, Constants.WORK_SKILL_MAX_CHARS) + '\n...(过长已截断)';
      }
      let out: string = '【技能 ' + entry.id + ' · ' + target + '】\n' + text;
      if (target === 'SKILL.md') {
        out += '\n\n---\n本技能随包资源（' + entry.files.length + ' 个；读取用 load_skill(name, file)，运行脚本/用模板先 extract_skill_assets(name)）：\n';
        for (let i: number = 0; i < entry.files.length; i++) {
          out += '- ' + entry.files[i].file + ' — ' + entry.files[i].desc + '\n';
        }
      } else if (desc !== '') {
        out += '\n\n---\n资源: ' + target + ' — ' + desc;
      }
      return out;
    } catch (e) {
      let msg: string = e instanceof Error ? (e as Error).message : String(e);
      return 'ERROR: 技能文件加载失败(' + msg + '): ' + rawPath;
    }
  }

  // extract_skill_assets: 把技能的随包资源释放到工作区 .skills/<id>/，供 shell / run_python 直接运行脚本。
  // 幂等：每次覆盖同名文件（技能升级后重跑即可拿到最新脚本）。仅允许 catalog 中登记的技能与文件。
  static async extract(context: common.UIAbilityContext, skillId: string, root: string): Promise<string> {
    WorkSkillService.ensureToolSkills();
    let id: string = skillId.trim().toLowerCase();
    let entry: SkillCatalogEntry | null = WorkSkillService.catalogEntry(id);
    if (entry === null) {
      return 'ERROR: 未知技能 "' + skillId + '"，可用 extract_skill_assets 的技能见 list_skills。';
    }
    if (entry.files.length === 0) {
      return '【技能 ' + entry.id + '】是纯指导型技能，没有脚本或资产需要释放；按 SKILL.md 的流程直接用现有工具执行即可。';
    }
    let destRel: string = '.skills/' + entry.id;
    let destAbs: string = root + '/' + destRel;
    let copied: string[] = [];
    try {
      WorkSkillService.ensureDirRecursive(destAbs);
      for (let i: number = 0; i < entry.files.length; i++) {
        let rel: string = entry.files[i].file;
        let rawPath: string = 'skills/' + entry.id + '/' + rel;
        await WorkSkillService.writeRawToFile(context, rawPath, destAbs + '/' + rel);
        copied.push(rel);
      }
    } catch (e) {
      let msg: string = e instanceof Error ? (e as Error).message : String(e);
      return 'ERROR: 释放技能资源失败(' + msg + '): ' + entry.id;
    }
    let out: string = '【技能资源已释放】' + entry.id + ' → ' + destRel + '/（' + copied.length + ' 个文件，已覆盖旧版本）\n';
    for (let i: number = 0; i < copied.length; i++) {
      out += '- ' + destRel + '/' + copied[i] + '\n';
    }
    out += '运行方式：shell 里直接 python3 ' + destRel + '/scripts/<脚本> --help；run_python 里工作目录即工作区，可用相对路径。' +
      '若脚本需要以技能目录为工作目录（读取相对路径的模板/包），先进入 ' + destRel + '（或把其加入 sys.path）。';
    return out;
  }
}
