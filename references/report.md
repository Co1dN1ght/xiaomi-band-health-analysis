# 中文报告与 OfficeCLI 排错

## 先写清楚内容

用 UTF-8 Markdown 作为可编辑内容源。每个结论都可追溯到汇总键、时间范围和分母。正文用中文；字段名仅在说明口径时出现。保留有数据或对用户问题有解释价值的章节，避免长串“设备不支持”。

1. 封面：标题、统计区间、时区、覆盖天数、有效夜数、3–5 条关键发现、手环局限。不要写绝对路径、生日、账号或设备号。
2. 方法与执行摘要：来源和去重、哪些日夜被排除、主要观察、优先行动。仪表盘列“指标｜观测值和单位｜分母｜参照｜解释｜证据”。
3. 数据质量：按键报告原始行数、去重后行数、覆盖和异常；解释不完整日和目标时区。
4. 分维度解读：活动与训练、体重、心率与恢复、睡眠、节律、血氧与呼吸、压力和耳机提示。每节有核心数值、参照、可能解释和限制。给出数据支持的趋势或配对分析。
5. 健康风险与优先建议：需尽快处理、近期复核、可改善、可维持；给出观察周期、具体动作和改变建议的条件。保留关键缺项与不能下的结论。
6. 复现说明与附录：时区、有效日规则、算法、逐日表、逐夜表、字段口径。长表拆列、重复表头；较长历史按月汇总，完整明细按用户要求另附。不要在正文堆逐分钟原文。

## 可编辑 Word

使用全新私人目录。先写独立的 `cover.md` 和 `body.md`，拼接时在两者之间保留空行得到最终 Markdown。封面标题用一级，正文主章用二级、小节用三级。封面元数据每项单独成段；普通单换行在 Markdown 导入时可能合并。OfficeCLI 可直接读 `src`，避免 shell 把换行传成字面量 `\n`，或拆开带空格的值。

以下命令在放置两个源文件的目录运行。每步失败就停止；若旧文件存在，换新路径，避免在旧稿上追加。

```bash
set -e
f=report.docx
officecli create "$f"
officecli add "$f" /body --type markdown --prop src=cover.md
officecli add "$f" /body --type paragraph --prop text=目录 --prop pageBreakBefore=true --prop keepNext=true
officecli add "$f" /body --type toc --prop levels=1-2 --prop hyperlinks=true
officecli add "$f" /body --type markdown --prop src=body.md
officecli add "$f" / --type footer --prop field=page --prop align=center
officecli get "$f" /body --depth 1
```

只有长报告需要目录。定位目录后的第一个正文标题（不要误选目录中的同名条目）。将实际返回的段落路径赋给 `heading`，用 `officecli set "$f" "$heading" --prop pageBreakBefore=true --prop keepNext=true --prop keepLines=true`。需要统一格式时对已存在的 `/styles/Heading1`、`Heading2`、`Heading3` 设置 `keepNext` 和 `keepLines`。不要给所有标题强制分页。已存在页脚就编辑现有页脚，不要重复添加。

实测新建文档后直接 `officecli view "$f" text` 会看到 `Update field to see table of contents`；这本身通常还能通过 `officecli validate`，不能据此认为目录已刷新。必须在封面、分页和样式完成后刷新目录，再重新验证目录页码和正文。Linux 上仅做 `libreoffice --headless --convert-to pdf` 通常只生成预览，不会把动态目录回写到 DOCX。

## 实际遇到的问题及处理顺序

- **标题留在目录页末**：查看 `officecli get "$f" "$heading" --depth 3`。分页符若在标题文字之后，只会把正文推走；移除那个错误分页符，再设置段前分页，或把现有 break run 移至最前端。`keepNext` 单独不能抵消硬分页。路径有时是 `p[@paraId=…]` 而不是 `p[数字]`，不要用固定编号或只匹配数字的正则。
- **目录只有 Update field 或页码落后一页**：分页、封面、样式全部完成后再刷新域。Windows 有 Word 时用 `officecli refresh`。LibreOffice 可在 Writer 更新全部索引，或用 UNO 载入当前候选稿，取 `doc.getDocumentIndexes()`，对每个索引设置 `Level=2`，调用 `update()`，另存为新的 DOCX。仅转换渲染预览不保证把目录回写 Word。无法刷新时交付不含占位符的静态章节导航，明确未生成动态页码。
- **更新目录后封面摘要消失**：旧脚本曾固定读取早期源稿并覆盖改进稿。每步明确输入、输出，用上一轮成品作输入，另存版本。刷新后比对封面关键发现、正文首章和末尾附录，不能只看页数。若用了 `officecli open`，交给其他程序前先 `save` 或 `close`，避免驻留旧副本覆盖文件。
- **重复表头验证异常**：上次 LibreOffice 回存后工具对 `w:tblHeader w:val="true"` 报错。仅在相同位置出现相同报错时，在副本的 `word/document.xml` 用命名空间感知的 XML 工具移除该元素显式为真的 `w:val`，保留 `<w:tblHeader/>` 的开启语义。不要改 `false`/`0` 或其他布尔字段。重新打包保留原目录，重新验证。

## 交付前

对最终文件运行 `officecli validate` 和 `officecli view 文件名 issues`，用 `officecli view 文件名 text` 排查占位符、转义字符和漏章。首行缩进提示与结构错误不同；列表、表格和元数据不必强制缩进。用本地 Writer/Word 查看实际分页，抽看封面、目录、正文首章、跨页长表和末页。核对中文字体、分页、表头、页码和 Markdown 数值。只报告真的做过的检查。先把成品移到约定位置，再清理本次私有临时目录。
