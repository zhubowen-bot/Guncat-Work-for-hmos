# Skills harness

随包技能脚本的**主机侧离线回归测试**（Python `unittest`）。不依赖设备、网络、模型或真实凭据；只验证确定性脚本/解析/渲染/校验逻辑。

```bash
# 单支技能
python3 -m unittest test/skills-harness/pdf_test.py -v
# 全部
python3 -m unittest discover -s test/skills-harness -p '*_test.py'
```

依赖：Python 3.10+ 与 `pyyaml`、`pypdf`、`reportlab`、`python-docx`、`openpyxl`、`python-pptx`、`XlsxWriter`、`Pillow`、`lxml`、`numpy`、`matplotlib`（CI 的 logic job 会安装；设备端这些库均随包）。测试自身只用标准库 unittest，脚本按需导入上述库。

约定：

- 测试文件命名 `<topic>_test.py`，与技能目录 id 对应；在临时目录里生成样例输入，不写仓库工作区、不依赖本机绝对路径。
- 需要设备特性（HarmonyOS 原生、无 GUI 的特定字体、真实网络/API）的路径：在测试里跳过或只做静态核对，并在测试输出/交付报告里注明“未在设备验证”。
- 不把 `__pycache__`、`*.pyc`、测试临时输出提交入库；测试运行后可用 `find test/skills-harness entry/src/main/resources/rawfile/skills -name __pycache__ -type d -prune -exec rm -rf {} +` 清理（CI 不提交）。
- 技能目录本身的校验（frontmatter、资源登记、长度、过期工具名、catalog 同步）由 `tooling/skills.py check --strict` / `build --check` 与 `test/guncat-harness` 的 `SkillCatalog` 断言负责，不在本目录重复。
