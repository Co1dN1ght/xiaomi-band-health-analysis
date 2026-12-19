# Xiaomi Band Health Analysis · 小米手环健康分析

把小米运动健康的本地 SQLite 归档变成一份**中文健康报告**。适合已经用 [mihealth-api](https://github.com/Aaron-gx/mihealth-api) 同步数据、想从手环记录了解自己活动和恢复情况的人。可直接问一个问题，也可以生成含逐日、逐夜附录的 Markdown 和可编辑 Word 文档。

例如：“我最近几晚血氧有低值，分别出现了几晚？和睡眠记录对得上吗？哪些情况需要复测？” 技能会区分单次读数、涉及夜数和实际低氧时长，说明设备能回答到哪一步。

## 功能

- **数据质量**：只读查询 `records` 和 `dedup`，区分多设备重复上报、未佩戴时段、空睡眠记录与目标冲突。
- **睡眠与恢复**：按醒来日合并分析，拆分深睡、浅睡、REM 与清醒，估算睡眠效率，结合夜间心率、设备 HRV、压力和血氧解读。
- **日常活动**：步数、活动热量、站立小时、强度事件、训练、运动目标、耳机提示、体重与条件具备时的 BMI。
- **趋势与节律**：按有效日夜计算趋势、前后差异、均值区间和相关性。连续小时记录足够时分析 24 小时心率节律、稳定性与碎片化。
- **健康判读**：对照适用参考范围，按 A–D 分级，分别写明建议复核的信号、可以尝试的调整及证据不足的结论。手环不能给出确诊或患病概率。

## 开始使用

将整个仓库放到支持 `SKILL.md` 的 AI 助手技能目录，或让助手直接读取本项目的 [SKILL.md](SKILL.md)。保留 `scripts/` 和 `references/` 的相对位置。无需安装上游 Apple 技能。

```bash
git clone https://github.com/Co1dN1ght/xiaomi-band-health-analysis.git
cd xiaomi-band-health-analysis
```

向助手提供本地数据库路径和报告时区，例如：

> 读取这个技能，分析 `../mihealth.db`，时区用 Asia/Shanghai。先说最值得关注的三点，再生成中文 Markdown 和 Word 报告。请写清楚有多少完整日和有效夜，证据不足的地方直接说明。

只需提取汇总时，可以独立运行 Python 3.10+ 脚本。需要 IANA 时区数据，系统缺少时可在虚拟环境安装 `tzdata`。下例把私人中间文件放在仓库外的全新目录中：

```bash
umask 077
work=$(mktemp -d)
python3 -B scripts/extract.py ../mihealth.db --tz Asia/Shanghai > "$work/summary.json"
```

已知身高可加 `--height-cm` 和厘米数。脚本只做提取与统计，**中文解读由加载技能的 AI 完成**。Word 导出需要支持 Markdown 的 OfficeCLI，动态目录和分页可由 Word 或 LibreOffice 刷新。

## 测试

仓库自带合成数据测试，不需要真实健康数据，也不会读写个人数据库。测试覆盖多来源去重、本地日边界与夏令时、跨午夜睡眠、不完整睡眠、站立小时并集、目标日期、血氧夜间窗口、缺失/坏值、小样本统计和昼夜节律。运行：

```bash
python3 -B -m unittest discover -s tests -q
```

测试使用 Python 标准库，合成数据库在系统临时目录创建并在测试后清理。

## 数据与隐私

本项目只支持上述 mihealth-api 结构的归档，不负责登录和同步。不同手环、固件或佩戴设置可能缺项。没有血压、血糖、心电或其他必要输入时不生成对应疾病分数；小米 HRV 不套用 SDNN 标准。心率覆盖是佩戴时间的代理，手环睡眠分期也有误差。

脚本在本地运行。数据库、统计 JSON 和报告都包含私人信息，请放在仓库外。若使用云端助手，先了解其数据处理方式，按需提供最少汇总，不要上传登录配置或完整原始库。

## 使用参考

- [SQLite 字段、统计与排错](references/sqlite.md)
- [健康参照、证据等级和建议](references/interpretation.md)
- [中文报告、目录和 Word 排版](references/report.md)

## 致谢与许可

特别感谢 **[labrinyang/apple-health-analysis](https://github.com/labrinyang/apple-health-analysis)**。本项目是针对小米手环的独立改编，沿用其数据质量审查、循证解读、证据分级和报告组织方法，重新实现 SQLite 提取和适用的统计分析，并针对小米设备指标调整判读边界。

感谢 [Aaron-gx/mihealth-api](https://github.com/Aaron-gx/mihealth-api) 提供本地归档结构。项目采用 [MIT 许可证](LICENSE)，保留原作者版权声明。
