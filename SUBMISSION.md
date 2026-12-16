# 作品提交说明：科研数据可视化 Skill（`scientific-data-visualization`）

## 一、好任务：解决什么真实问题，为什么值得做

科研数据可视化远不只是“调用绘图库画一张图”，而是横跨**数据口径核查（缺失/异常/重复/SQLite 字段）→ 统计前提与图表选型 → 视觉编码与无障碍设计 → 完整标注与独立图注 → 发表级矢量/高分辨率导出 → 图数一致性复核**的完整证据链。现有通用 Agent 与临时脚本在真实科研绘图中频繁出现以下硬伤：

1. **图型错配与视觉误导**：用仅展示均值的柱状图（dynamite plot）遮盖偏态与异常值；把无序多类别画成饼图或把密集时间序列画成并列柱；截断柱状图基线夸大差异，或对含非正值的数据强套对数轴。
2. **色盲与灰度不可读**：使用彩虹色标（`jet`/`rainbow`）制造虚假视觉边界；仅依赖颜色区分多条曲线或分组，黑白打印或红绿色觉障碍（CVD）读者完全无法分辨；超过 8 个类别仍硬塞进同一张图例。
3. **标注与图注残缺**：坐标轴漏单位、图例漏样本量 $n$、误差线不写清是 SD / SE 还是 95% CI、缺少面板编号（A/B/C）与色标范围，导致图脱离正文就看不懂。
4. **导出不可投稿且不可复算**：默认输出 72–100 dpi 低清位图、画布尺寸不合期刊栏宽、缩放到单栏后字号小到不可辨、PDF 未嵌入字体或中文出现方框乱码（`□□□`）；更关键的是缺乏“图中数值与源表一致”的机器核验，数据更新或换机重跑易出现图数脱节。

将上述发表级科研绘图规范固化为可复用、带程序化 10 项图-数一致性与色盲/灰度可读性审计的 Skill，能够直接消除反复返工与隐蔽误导，让 Agent 一次交付真正可投稿、可复跑的科研图件。

---

## 二、好作品：方案设计、关键流程、输入输出与适用边界

### 1. 架构与核心文件（纯 UTF-8 文本，运行时输出矢量+高清位图）

本 Skill 入口为 [SKILL.md](./SKILL.md)，包含 4 个核心 Python 脚本、3 份可复用配置/契约模板、1 份设计规范参考及 1 组**脱敏合成 SQLite/CSV 多面板最小示例**（提交包严格仅含纯 UTF-8 文本，无二进制图片/PDF/DB、无软链接、无凭证）：

- **`SKILL.md`**：面向 64 请求 / 900s 预算的 6 阶段执行手册（输入/SQLite/字体取证 → 声明式图件规格 → 发表级渲染 → 10 项独立图数审计 → 视觉自查与修正 → 完整溯源交付）。
- **`scripts/inspect_viz_input.py`（Phase 0 取证与智能选型器）**：
  - 生成不可变原始输入快照与 SHA-256；以严格只读模式（`?mode=ro`）探查 SQLite 表/列类型与 CSV/TSV/JSON。
  - 自动检测宽表/长表形态、缺失率、完全重复行、高基数分类列、中文字符及本机已安装的 CJK/Latin 字体列表。
  - 按“数据类型 × 分析目的”自动推荐适配图型并显式给出被拒绝的反模式理由。
- **`scripts/viz_engine.py`（Phase 2 发表级多面板绘图与图注引擎）**：
  - **期刊规格预设（`templates/journal_presets.json`）**：内置 Nature（单栏 89 mm / 双栏 183 mm）、Science（85 / 175 mm）、IEEE（88.9 / 181.6 mm）、ACS（82.5 mm, 600 dpi）及通用报告物理尺寸，强制最小字号 ≥ 7 pt、线宽 ≥ 0.6 pt、`pdf.fonttype = 42`（TrueType 字体嵌入）、`svg.fonttype = 'none'`、`axes.unicode_minus = False`，遇中文标签自动绑定探测到的 CJK 字体。
  - **6 类核心科研图型 + 宽表自动 `melt`**：`group_distribution`（箱线 + 原始抖动散点 + 均值及显式 95% CI / SD / SE 误差线 + 组样本量 $n$ + Kruskal-Wallis/Mann-Whitney 统计标注，小样本 $n<4$ 自动切换纯散点条带）、`scatter_regression`（颜色+形状双编码散点 + OLS 拟合线 + 95% 置信带 + $r/\rho/R^2/p$ + 对数轴非正值保护）、`correlation_heatmap`（对称 `RdBu_r` `[-1, 1]` + 自适应黑白对比度数值标签 + 带标题色标）、`time_series`（颜色+点型+线型三编码 + 不确定性阴影带）、`bar_comparison`（严格零基线 + 误差线 + 填充纹理）与 `stacked_composition`（100% 堆叠比例柱 + 精确分母 $n$ + 纹理双编码 + 外置图例无遮挡）。
  - **无障碍与异常防护**：内置 Okabe-Ito 与 Paul Tol Muted 色盲安全配色；自动拦截并替换 `jet`/`rainbow` 等违禁色标；高基数分类（`> max_categories`）自动归并尾部为 `Other (k)`；同步生成 Rec.709 亮度灰度预览图 `*_grayscale_preview.png`、逐元素溯源清单 `figure_manifest.json` 及可脱离正文独立阅读的 `captions.md`。
- **`scripts/verify_figure.py`（Phase 3 独立 10 项图-数一致性与无障碍审计器）**：
  - **V1 源表-图件样本量一致**：独立重读 `plotted_dataset.csv` 核对每个面板、每个分组的 `n` 与 `figure_manifest.json` 完全一致。
  - **V2 统计量独立重算一致**：独立复算分组均值/SD 及双变量 Pearson $r$，确保误差 `< 1e-4`。
  - **V3 坐标轴完整性与零基线检查**：确保无任何数据点被轴范围静默裁切、对数轴无非正值、柱状图基线严格 anchored at `0`。
  - **V4 标注与独立图注完备性**：核查轴标目、误差线明确定义（SD/SE/95% CI/IQR）、热图色标标题及 `captions.md`。
  - **V5 色盲与灰度可读性量化核查**：基于 Viénot (1999) 矩阵模拟红/绿/蓝色觉障碍及 Rec.709 灰度亮度差，拦截彩虹色标与纯色单编码低对比方案。
  - **V6 发表级二进制文件头校验**：用纯 Python `struct` 解析 PNG 二进制 `IHDR`/`pHYs` 块核验真实分辨率 ≥ 300 dpi，核验 PDF `%PDF-` 与 SVG `<svg` 文件头及 SHA-256。
  - **V7 期刊排版与中文字体合规**：校验最小字号 ≥ 7 pt、线宽 ≥ 0.5 pt、中文内容具备字体绑定或显式回退记录。
  - **V8 渲染位图非空白检查**：校验 PNG RGB 方差非零与文件体积合理。
  - **V9 `result.json` 输出契约与产物存在性检查**。
  - **V10 可复现清单完整性检查**（随机种子、Python/matplotlib 版本、输入与规格 SHA-256）。

### 2. 调用方式

```bash
# 1. 输入、SQLite 与字体取证及图型推荐
python3 "${SKILL_DIR}/scripts/inspect_viz_input.py" --input-dir /input --work-dir /app/work --case-json /input/case.json

# 2. 按任务要求编写 /app/work/viz_spec.json 后渲染发表级多格式图件与独立图注
python3 "${SKILL_DIR}/scripts/viz_engine.py" --spec /app/work/viz_spec.json --out-dir /app/output --work-dir /app/work

# 3. 运行 10 项独立图-数一致性与无障碍审计（全部通过后退出码为 0）
python3 "${SKILL_DIR}/scripts/verify_figure.py" --output-dir /app/output --work-dir /app/work --case-json /input/case.json --require-result-json --strict
```

### 3. 适用条件与不适用边界

- **适用场景**：数值分布比较、多组统计可视化、连续相关/回归、多变量相关热图、时间序列趋势、分类构成及期刊投稿/正式报告图件批量可复跑生成。
- **不适用范围**：实验方案设计、统计方法创新、整篇论文撰写、以及需要人工在 Illustrator/Photoshop 中进行的非数据驱动艺术精修。

---

## 三、好效果：核心增益与离线实测验证

> **诚实声明**：正式 3 个案例（UCI Concrete/Iris/Wine 快照及 SQLite 数据库）与白板对照由平台 Harbor 评测环境统一运行；以下验证仅来自本提交包自带的**脱敏合成测试集（`scripts/run_self_test.py`）**，**不代表平台正式评测分数**。

### 1. 相对基础 Agent 的核心质量提升

| 环节 | 基础 Agent 常见失误 | 本 Skill 确定性保障 |
|---|---|---|
| 图型与基线 | 画无误差线定义的均值柱、截断基线、对含 0 数据强画 log 轴 | 分布图默认箱线+散点+显式 95% CI/SD；柱状图锁死零基线；对数轴自动检测非正值 |
| 配色与可读性 | 默认高饱和色或 `jet`；仅靠颜色区分导致灰度打印糊成一片；图例遮挡柱体 | Okabe-Ito/Tol/RdBu_r + 点型/线型/纹理双编码 + 外置图例 + Viénot CVD/灰度量化核查 |
| 导出与字体 | 100 dpi 模糊 PNG、无矢量文件、中文乱码方框 | 期刊 mm 栏宽预设 + TrueType 嵌入 PDF/SVG + 300 dpi PNG + 自动 CJK 字体探测 |
| 图数一致性 | 图注手写导致样本量/统计值与源表不符，改图后忘记同步 | `verify_figure.py` 从落盘 CSV 与 PNG 二进制头独立重算校验全部 10 项不变量 |

### 2. 离线全量真实渲染测试结果（Python 3.12 + Matplotlib + SciPy + NumPy）

执行 `python3 scripts/run_self_test.py` 全部 **3 大测试组**一次性通过（`ALL_PASSED`）：

1. **SQLite 4 面板 Nature 双栏发表级端到端验证（`sqlite_4panel_end_to_end`）**：从只读 SQLite 库一次渲染 `A/B/C/D` 四联图（组分布 + 散点回归 + 相关热图 + 100% 堆叠图），实际输出 `2182 × 1877 px`、`300.0 dpi` PNG、矢量 PDF/SVG、Rec.709 灰度预览与独立图注，**10/10 项审计不变量全部 PASS**，视觉复核无遮挡、无文字重叠。
2. **宽表/中文/高基数/违禁色标/对数轴边界测试（`edge_cases_wide_cjk_highcard_log_bar`）**：自动完成宽表 `melt`、中文字体绑定、12 分类归并为 6 组（`high_cardinality_handled`）、拦截 `jet` 色标（`forbidden_colormap_replaced`）、阻断含 0 值的 log 轴（`log_scale_non_positive_guard`）与零基线柱状图防裁切，**10/10 PASS**。
3. **输出契约与篡改拦截测试（`contract_and_tamper_detection`）**：合法 `result.json` 10/10 PASS；人为篡改 `figure_manifest.json` 中的分组均值并写入 `rainbow` 色标后，`verify_figure.py` 立刻触发 `V2` 与 `V5` 精准拦截（`FAIL`）。
