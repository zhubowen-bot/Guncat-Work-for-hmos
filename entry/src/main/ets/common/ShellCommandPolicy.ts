// ShellCommandPolicy: 判断一条 shell 命令是否「只读」(纯逻辑, 无 HarmonyOS 依赖)
// 对齐 Codex 的只读/写入命令分类思路: 只有能静态确认不写文件、不改状态的命令子集
// 才允许和同类只读工具并发执行; 任何不确定的语法(重定向、命令替换、变量展开、
// 分号/&&/||/后台、子 shell、未列入白名单的命令)一律按写入处理, 交给调度器串行执行。
// 保守优先: 误判为写入只是慢一点; 误判为只读会破坏工具执行顺序。
export class ShellCommandPolicy {
  // 无条件视为只读的命令(不含能写文件的选项; 见下方逐个命令的额外约束)。
  private static readonly SAFE_COMMANDS: string[] = [
    'ls', 'cat', 'head', 'tail', 'wc', 'stat', 'file', 'du', 'df', 'pwd',
    'echo', 'printf', 'uname', 'id', 'whoami', 'basename', 'dirname',
    'realpath', 'readlink', 'md5sum', 'sha1sum', 'sha256sum', 'sha512sum',
    'od', 'hexdump', 'strings', 'nl', 'cut', 'tr', 'fold', 'column', 'rev',
    'seq', 'which', 'test', '[', 'true', 'false', 'bc', 'comm', 'cmp', 'diff',
    'expand', 'unexpand', 'fmt', 'base64', 'paste', 'join', 'grep', 'egrep',
    'fgrep', 'ps', 'free', 'getconf', 'iconv', 'expr', 'tree'
  ];

  // git 的只读子命令(其余子命令一律按写入处理)。
  private static readonly GIT_READONLY_SUBCOMMANDS: string[] = [
    'status', 'log', 'diff', 'show', 'blame', 'rev-parse', 'ls-files', 'ls-tree',
    'cat-file', 'describe', 'shortlog', 'grep', 'reflog', 'whatchanged',
    'merge-base', 'name-rev', 'check-ignore'
  ];

  static isReadOnly(command: string): boolean {
    if (command === null || command === undefined || command.trim() === '') {
      return false;
    }
    let stages: string[][] | null = ShellCommandPolicy.splitPipeline(command.trim());
    if (stages === null || stages.length === 0) {
      return false;
    }
    for (let i: number = 0; i < stages.length; i++) {
      if (!ShellCommandPolicy.stageReadOnly(stages[i])) {
        return false;
      }
    }
    return true;
  }

  // 把命令行切成若干管道段(每段是已去引号的词)。任何 shell 控制语法返回 null。
  private static splitPipeline(command: string): string[][] | null {
    let stages: string[][] = [];
    let words: string[] = [];
    let word: string = '';
    let hasWord: boolean = false;
    let quote: string = '';
    for (let i: number = 0; i < command.length; i++) {
      let ch: string = command.charAt(i);
      if (quote === '\'') {
        if (ch === '\'') {
          quote = '';
        } else {
          word += ch;
          hasWord = true;
        }
        continue;
      }
      if (quote === '"') {
        if (ch === '"') {
          quote = '';
          continue;
        }
        // 双引号里的 $ 与反引号仍会展开/执行, 无法静态确认只读。
        if (ch === '$' || ch === '`') {
          return null;
        }
        word += ch;
        hasWord = true;
        continue;
      }
      if (ch === '\'') {
        quote = '\'';
        hasWord = true;
        continue;
      }
      if (ch === '"') {
        quote = '"';
        hasWord = true;
        continue;
      }
      if (ch === '\n' || ch === '\r' || ch === ';' || ch === '&' || ch === '>' || ch === '<' ||
        ch === '(' || ch === ')' || ch === '{' || ch === '}' || ch === '`' || ch === '$' ||
        ch === '\\') {
        return null;
      }
      if (ch === '|') {
        if (hasWord) {
          words.push(word);
          word = '';
          hasWord = false;
        }
        if (words.length === 0) {
          return null;
        }
        stages.push(words);
        words = [];
        continue;
      }
      if (ch === ' ' || ch === '\t') {
        if (hasWord) {
          words.push(word);
          word = '';
          hasWord = false;
        }
        continue;
      }
      word += ch;
      hasWord = true;
    }
    if (quote !== '') {
      return null;
    }
    if (hasWord) {
      words.push(word);
    }
    if (words.length === 0) {
      return null;
    }
    stages.push(words);
    return stages;
  }

  private static stageReadOnly(words: string[]): boolean {
    let idx: number = 0;
    // 允许前置环境变量赋值(LANG=C sort a.txt): 只影响本命令进程, 不写文件。
    while (idx < words.length && ShellCommandPolicy.isEnvAssignment(words[idx])) {
      idx++;
    }
    if (idx >= words.length) {
      return false;
    }
    let cmd: string = words[idx];
    idx++;
    if (cmd === 'command') {
      if (idx >= words.length) {
        return false;
      }
      let next: string = words[idx];
      if (next === '-v' || next === '-V') {
        return idx + 1 < words.length;
      }
      cmd = next;
      idx++;
    }
    // 带路径的命令(绝对路径、./x、../x)不参与判定。
    if (cmd === '' || cmd.indexOf('/') >= 0) {
      return false;
    }
    let args: string[] = words.slice(idx);
    if (cmd === 'sort') {
      return !ShellCommandPolicy.hasOpt(args, '-o', '--output');
    }
    if (cmd === 'uniq') {
      return ShellCommandPolicy.positionalCount(args) <= 1;
    }
    if (cmd === 'date') {
      // date 带非选项操作数可能尝试设置系统时间; 只允许 -u/-d/-r 等选项与 +格式。
      for (let i: number = 0; i < args.length; i++) {
        if (!args[i].startsWith('-') && !args[i].startsWith('+')) {
          return false;
        }
      }
      return true;
    }
    if (cmd === 'hostname') {
      // hostname 带位置参数会改主机名; 只允许查询类选项。
      for (let i: number = 0; i < args.length; i++) {
        if (!args[i].startsWith('-')) {
          return false;
        }
      }
      return true;
    }
    if (cmd === 'find') {
      return !ShellCommandPolicy.findWrites(args);
    }
    if (cmd === 'git') {
      return ShellCommandPolicy.gitReadOnly(args);
    }
    return ShellCommandPolicy.SAFE_COMMANDS.indexOf(cmd) >= 0;
  }

  private static isEnvAssignment(word: string): boolean {
    let eq: number = word.indexOf('=');
    if (eq <= 0) {
      return false;
    }
    let name: string = word.substring(0, eq);
    for (let i: number = 0; i < name.length; i++) {
      let c: string = name.charAt(i);
      let isAlpha: boolean = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c === '_';
      let isDigit: boolean = c >= '0' && c <= '9';
      if (!isAlpha && !(i > 0 && isDigit)) {
        return false;
      }
    }
    return true;
  }

  private static hasOpt(args: string[], shortOpt: string, longOpt: string): boolean {
    for (let i: number = 0; i < args.length; i++) {
      let a: string = args[i];
      if (a === shortOpt || a.startsWith(longOpt)) {
        return true;
      }
      // 组合短选项里的 -o(如 -ro out.txt)同样会写文件。
      if (shortOpt.length === 2 && a.startsWith('-') && !a.startsWith('--') &&
        a.indexOf(shortOpt.charAt(1)) > 0) {
        return true;
      }
    }
    return false;
  }

  private static positionalCount(args: string[]): number {
    let count: number = 0;
    let afterDoubleDash: boolean = false;
    for (let i: number = 0; i < args.length; i++) {
      let a: string = args[i];
      if (!afterDoubleDash && a === '--') {
        afterDoubleDash = true;
        continue;
      }
      if (!afterDoubleDash && a.startsWith('-') && a !== '-') {
        continue;
      }
      count++;
    }
    return count;
  }

  private static findWrites(args: string[]): boolean {
    const forbidden: string[] = ['-exec', '-execdir', '-ok', '-okdir', '-delete',
      '-fls', '-fprint', '-fprint0', '-fprintf'];
    for (let i: number = 0; i < args.length; i++) {
      let a: string = args[i];
      if (forbidden.indexOf(a) >= 0) {
        return true;
      }
    }
    return false;
  }

  private static gitReadOnly(args: string[]): boolean {
    let i: number = 0;
    while (i < args.length) {
      let a: string = args[i];
      if (a === '-C' || a === '--git-dir' || a === '--work-tree') {
        i += 2;
        continue;
      }
      if (a === '--no-pager' || a === '-P' || a === '--bare' || a === '--no-optional-locks' ||
        a.startsWith('--git-dir=') || a.startsWith('--work-tree=')) {
        i++;
        continue;
      }
      if (a.startsWith('-')) {
        return false;
      }
      break;
    }
    if (i >= args.length) {
      return false;
    }
    let sub: string = args[i];
    i++;
    let subArgs: string[] = args.slice(i);
    // git diff --output=<file> 会写文件, 必须排除。
    for (let k: number = 0; k < subArgs.length; k++) {
      let a: string = subArgs[k];
      if (a === '--output' || a.startsWith('--output=')) {
        return false;
      }
      if (sub === 'branch' || sub === 'tag' || sub === 'remote') {
        // 这三个子命令只有在纯选项形态(列分支/标签/远端)下才是只读。
        if (!a.startsWith('-')) {
          return false;
        }
      }
    }
    if (sub === 'branch' || sub === 'tag' || sub === 'remote') {
      return true;
    }
    return ShellCommandPolicy.GIT_READONLY_SUBCOMMANDS.indexOf(sub) >= 0;
  }
}
