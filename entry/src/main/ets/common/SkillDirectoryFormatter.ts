// SkillDirectoryFormatter: 技能目录提示词格式化(纯逻辑, 无 HarmonyOS 依赖)
// 支持两种目录模式:
//   full_index   → 按类别分组的紧凑清单(id + 触发语义)直接进系统提示词(默认)
//   trigger_only → 只保留一句触发提示, 模型经 list_skills 自行发现
// 设计原则: 技能是增强而非枷锁。目录只负责让模型知道"有什么、何时用", 不强制命中即加载;
// 详细工作流/脚本/验收在 SKILL.md 与 references 中按需读取。
import { SkillCatalogEntry } from './SkillCatalog';

export class SkillDirectoryFormatter {
  static readonly MODE_FULL_INDEX: string = 'full_index';
  static readonly MODE_TRIGGER_ONLY: string = 'trigger_only';

  static categoryLabel(category: string): string {
    if (category === 'office') return '办公文档';
    if (category === 'data') return '数据与可视化';
    if (category === 'research') return '研究与情报';
    if (category === 'academic') return '学术';
    if (category === 'legal') return '法律合规';
    if (category === 'writing') return '内容与营销';
    if (category === 'design') return '设计与前端';
    if (category === 'business') return '商业与职场';
    if (category === 'engineering') return '工程与 AI';
    if (category === 'meta') return '元技能';
    return category;
  }

  // 技能使用方式: 明确"何时值得读、怎么读、如何用脚本", 避免旧版"未加载即违规"的形式主义。
  static skillUsagePolicy(): string {
    return '## 技能使用方式\n' +
      '- 下面是随包技能目录（专家工作流 + 脚本 + 验收标准）。任务命中某项时，先 load_skill(id) 读正文，再按其中流程执行；需要细节时按正文指引读取对应 reference。\n' +
      '- 技能是增强而非枷锁：命中时优先遵循其中的硬约束、专业步骤和验收清单；技能没覆盖的边界用你的判断补齐，并在交付中说明。不要为了"走过场"加载无关技能，也不要凭"我本来就会"跳过能明显提升质量的技能。\n' +
      '- 需要运行技能自带脚本或使用随包模板时，先 extract_skill_assets(id) 把资源释放到工作区 .skills/<id>/，再用 shell/run_python 运行；不要凭记忆猜脚本参数，先看 --help 或源码。\n' +
      '- 技能正文优先于通用做法，但不覆盖用户本次的明确要求；发现技能与当前环境冲突时，说明限制并选择可行的替代路径。\n';
  }

  // list_skills 输出: 按类别分组的紧凑清单(触发语义)。资源索引在 load_skill 时随正文附带。
  static listText(list: SkillCatalogEntry[]): string {
    if (list.length === 0) {
      return '(当前没有可用技能)';
    }
    let out: string = '可用技能（用 load_skill(id) 读正文；load_skill(id, file) 读资源；extract_skill_assets(id) 释放脚本/模板）：\n';
    out += SkillDirectoryFormatter.skillUsagePolicy();
    let lastCat: string = '';
    for (let i: number = 0; i < list.length; i++) {
      let s: SkillCatalogEntry = list[i];
      if (s.category !== lastCat) {
        lastCat = s.category;
        out += '\n## ' + SkillDirectoryFormatter.categoryLabel(s.category) + '（' + s.category + '）\n';
      }
      out += '- ' + s.id + ' — ' + s.description + (s.files.length > 0 ? '〔资源 ' + s.files.length + ' 个〕' : '') + '\n';
    }
    return out;
  }

  // 完整目录: 按类别分组, 每个技能一行。40+ 个技能约 6-8k 字符, 适配 1M 上下文模型,
  // 不再用"命中必加载"的口号制造机械工具调用。
  static fullIndex(list: SkillCatalogEntry[]): string {
    if (list.length === 0) {
      return '';
    }
    let out: string = '# 技能库（按需加载的专家工作流）\n';
    out += SkillDirectoryFormatter.skillUsagePolicy();
    let lastCat: string = '';
    for (let i: number = 0; i < list.length; i++) {
      let s: SkillCatalogEntry = list[i];
      if (s.category !== lastCat) {
        lastCat = s.category;
        out += '\n## ' + SkillDirectoryFormatter.categoryLabel(s.category) + '（' + s.category + '）\n';
      }
      out += '- ' + s.id + ' — ' + s.description + '\n';
    }
    return out;
  }

  // 触发提示: 渐进披露, 不列清单; 模型需要时经 list_skills 查看
  static triggerOnly(): string {
    return '# 技能库（按需加载的专家工作流）\n' +
      SkillDirectoryFormatter.skillUsagePolicy() +
      '系统内置多领域技能（办公文档/数据/研究/学术/法律/内容/设计/工程等）。不确定某项任务是否有专门技能时，' +
      '先 list_skills 查看目录，再 load_skill 加载适用技能后按其方法论执行。\n';
  }

  // ===== 交互模式: 极小技能索引 =====
  // 交互模式默认不加载技能；只有用户明确要导出文件时才加载对应格式技能。
  static readonly INTERACTIVE_SKILL_IDS: string[] = ['docx', 'xlsx', 'ppt', 'svg'];

  static interactiveIndex(list: SkillCatalogEntry[]): string {
    let out: string = '# 技能库（默认一个都不加载）\n' +
      '交互模式的产出是界面，做界面不需要任何技能。只有用户明确要产出 Word / Excel / PPT / SVG 文件时才 load_skill 对应技能 —— ' +
      '然后直接产出，不要走技能里的前置提问或完整自检报告。\n';
    for (let i: number = 0; i < list.length; i++) {
      let s: SkillCatalogEntry = list[i];
      if (s.interactive || SkillDirectoryFormatter.INTERACTIVE_SKILL_IDS.indexOf(s.id) !== -1) {
        out += '- ' + s.id + ' — ' + s.name + '\n';
      }
    }
    out += '其余技能（研究 / 写作 / 法律 / 数据 / 工程 …）在交互模式下一律不用；也不要为了"看看有什么技能"去 list_skills。';
    return out;
  }

  static format(list: SkillCatalogEntry[], mode: string): string {
    if (mode === SkillDirectoryFormatter.MODE_TRIGGER_ONLY) {
      return SkillDirectoryFormatter.triggerOnly();
    }
    return SkillDirectoryFormatter.fullIndex(list);
  }
}
