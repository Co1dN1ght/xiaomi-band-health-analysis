# 从 mihealth-api 的 SQLite 提取

## 先看结构，不写数据库

这是 [mihealth-api](https://github.com/Aaron-gx/mihealth-api) 的归档，不是小米 App 的任意内部数据库。使用 Python `sqlite3` 的 `Path.resolve(strict=True).as_uri() + '?mode=ro'` 和 `uri=True`。一个读事务内比较原始与去重数据。不要实例化可能建表或重建索引的 Store。复制热库时应使用 SQLite 一致性备份，不能漏掉正在写的 WAL。

```sql
PRAGMA table_info(dedup);
SELECT family,key,count(*),count(DISTINCT sid),min(ts),max(ts)
FROM records GROUP BY family,key;
SELECT family,key,count(*),min(ts),max(ts)
FROM dedup GROUP BY family,key;
SELECT zone_name,zone_offset,count(*) FROM dedup GROUP BY 1,2;
```

`records` 按 family、key、sid、ts 保留多个来源。`dedup` 是物化表，按 family、key、ts 取一条，优先非空且数值较大的 `num`，并列按 rowid；`v_dedup` 是对应视图。手环和手机会同时报步数、热量、站立或强度，直接求和会偏高。此规则也可能偏向较大的读数，不等于医学质量筛选。去重后仍可能有不同时间戳覆盖同一个时间段。原表只用于口径核查，不把两表拼起来。若原表有某键而去重表没有，提示归档未完成，勿现场改库。

`ts` 是 Unix **秒**，接口参数可能是毫秒。`value` 是 JSON 字符串；按 family 和 key 分派，再解码。不要依赖 `num` 读取睡眠。SQL 使用参数绑定。若字段不符，只检查少量样本的字段名、类型及单位；不要输出设备标识、个人资料或整段原文。脚本仅支持这里列出的口径。`coverage` 统计有记录的日期，包括无效记录；有效分母另看 `summary.n`、`excluded` 等。空对象、无有效样本和零值分开。

## 窗口规则

- 本地自然日用指定 IANA 时区的相邻两个午夜构成左闭右开区间，分别转秒；不要假定夏令时日都是 86400 秒。按最早、最晚记录检查边界天，也检查中间断戴。不能写死示例日期，也不能机械去头尾。
- 脚本把有心率记录的本地小时数 ≥20 当作日覆盖代理 `coverage_proxy`，并非佩戴满 20 小时的证明。抽样很稀时核对 `heart_rate_n` 和时段，以更保守的口径重算。`daily` 保留不足日；日均和趋势只用覆盖代理合格且该指标存在的日，体重与睡眠另算。没有心率时仍可报告已记录的活动量及日期，不能声称全天均值。日历跨度含中间缺失日。全天数、有效指标天数和有效夜数分别报告。
- 脚本输出全库汇总。限定窗口时从 `daily` 的 ISO 日期和 `nights` 的醒来日筛选，运动按记录日，目标单列 UTC；不用全库 `summary`。按日期排序、过滤缺失后调用 `scripts/metrics.py` 的 `describe(xs)`、`trend(xs)`（至少 10 点）、`paired(日期字典, 日期字典)`。心率节律需用同一范围重新取 `fitness/heart_rate`，按本地日和小时求均值后传 `rhythm({(日期字符串,小时):均值})`。夜间血氧按各日样本数加权，低值分子和分母分别求和。周比较区分完整周和部分周。

## 对照表

|表中 family/key|取值与易错处|
|---|---|
|fitness/steps、calories|`steps`、`calories` 是时段增量，分别按天加总，单位步、kcal。不要取最新值当日累计，不重复加入运动记录。|
|fitness/heart_rate|`bpm` 或 `heart_rate`，单位次/分。日均按读数，节律按等权小时均值。白天 [10,17)、夜间 [2,6)。|
|fitness/spo2|`spo2` 百分数；夜间 [0,7)，报告 `<90`、`<94` 的读数数目、总读数和涉及日期。固定夜间不一定在睡觉。读数占比不是低氧时间占比。|
|fitness/stress、headset|`stress` 或 `stress_value` 为设备分数；`high` 是音量事件布尔值，不是分贝。|
|fitness/valid_stand|`[start_time,end_time)` 覆盖的本地小时取并集，跨日拆开，整点结束不多计下一小时。表示发生过站立的小时数，不是实际站立时长。|
|fitness/intensity|事件数。旧流程把每条近似为一分钟；只有核实采样间隔、强度定义、无重叠后才可换算，不直接作中高强度运动分钟。|
|fitness/weight|`weight` 按该导出约定为 kg，先确认量级与单位。一天多条取中位数。个人资料不在该键时不猜身高、年龄。|
|sport/运动类型|例如 `outdoor_running`。记录次数，`duration` 秒、`distance` 米，异常单位先核实。训练可能和日步数重叠。|
|goal/goal 或 fitness/goal|`goal_items[].field` 的 1、2、4 为步数、热量、活动分钟；`achieved_value` 对 `target_value`，只用正目标。按来源分开，同日多版本先比 `date_time` 和实际生效版本。`utc_date` 取 ts 的 UTC 日，核对是否和 `date_time` 一致；UTC 零点不是本地零点。|

`stand_goal` 如果一直为零而 `valid_stand` 有值，`stand_conflict` 提醒核查两段时间是否重叠。冲突时不报站立零达标；优先给有效站立小时。若某列长期为 0，先核查其是否实际上未同步。

## 睡眠是一段记录里的分期数组

`fitness/sleep.value.items` 不是独立的逐分钟行。按 `start_time` 排序，计算 `end_time - start_time` 秒。此导出中 2 深睡、3 浅睡、4 REM、5 清醒。版本更换时用设备汇总字段交叉核对；发现新代码不可猜。`is_uncomplete`、无分段、非法区间、重叠、未知分期和睡眠不足 60 分钟分开计为排除项，不作为零睡眠。短睡可能是午睡。主睡眠默认按醒来日取最长段，分段睡眠和轮班人群须回看其余段，不能把最长段等同全天总睡眠。

- 睡眠秒数 = 深 + 浅 + REM。各阶段除以睡眠秒数，清醒另报。效率 = 睡眠 / (睡眠 + 清醒)，只有分段覆盖完整边界才给出。`bounds_from_items` 为真表示用分段代替了无效的 `bedtime`、`device_wake_up_time`，效率仅为分段内估计。`gap_min` 非零时不可补成清醒。
- 用带时区的就寝与醒来时间算中点。普通夜间作息可按中午切日，把 23:30、00:30 映射为 −0.5、+0.5 小时，再取中位数并还原到 24 小时制。不要把跨午夜的就寝均值算到中午。
- `avg_hr`、`avg_hrv`、`avg_breath`、`avg_spo2`、`min_spo2` 是整段汇总。与定时读数比较时先对齐窗口，最低值不一致可以来自采样频率或过滤规则。不能把两个来源当作两晚。

## 统计解释

`trends` 用考虑并列值和连续性修正的 Mann–Kendall 近似双侧检验，S 的正负表示方向，p 不是效应大小。`d_late_minus_early` 为后半减前半除以合并标准差，奇数点去中间一点。至少 14 个有效点时按日或夜独立重采样 1000 次估计均值 95% 区间（种子 42）；强自相关会使区间偏窄。`correlations` 只按共同日期配对，至少 10 对且两列均有变化才给 Pearson r。同醒来日步数与睡眠不能解释为因果。多项探索注意偶然显著。比较“是否改善”时不能只报前后均值：有至少 10 个完整日就同时给出趋势方向、效应量和不确定性，并标明数据窗口；不要把 14 天窗口的观察写成长期趋势。

`hr_rhythm` 固定窗口比使用有值小时，先看是否覆盖相近日期。最长连续、每天 24 个小时都有数据、至少 7 天才拟合 24 小时正弦和余弦，输出中线、振幅、峰时和 R²，以及日间稳定性 IS 和日内变异性 IV。无变异或缺口过大时略去，不能补零拼接。不用分钟心率伪造逐搏间期。任何零分母、常量序列、空分组都应写“无法估计”。
