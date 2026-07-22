<h1 align="center">⚽ football-gambling-skill</h1>

<p align="center">
  <b>市场锚定 · 数据驱动的世界杯赛事预测流水线</b><br/>
  <b>A market-anchored, data-driven World Cup match-prediction pipeline</b><br/>
  <i>Dixon-Coles + Elo · Polymarket/bookmaker money anchor · FIFA official-data tactical layer · fractional-Kelly staking with a strict no-bet rule</i>
</p>

<p align="center">
  <img alt="python" src="https://img.shields.io/badge/python-3.10%2B-blue">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="status" src="https://img.shields.io/badge/pipeline-13--stage-orange">
  <img alt="type" src="https://img.shields.io/badge/output-calibrated%20probabilities-purple">
</p>

<p align="center"><b><a href="#-中文">🇨🇳 中文</a> &nbsp;|&nbsp; <a href="#-english">🇬🇧 English</a></b></p>

---

## 🏗️ Architecture / 架构

```mermaid
flowchart TD
    A["① Snapshot<br/>odds · fixtures · team data · weather"] --> B["② Intel Agent<br/>tier news / injuries"]
    A --> C["③ Tactics Agent<br/>FIFA official data → features"]
    B --> D["④ Models Agent<br/>Dixon-Coles + Elo (logit fusion)"]
    C --> D
    D --> E["⑤ Synthesis Agent<br/>market-anchored vector"]
    E --> F["⑥ Red-Team Agent<br/>adversarial challenge"]
    F --> G["⑦ Review · ≤2 rounds"]
    G --> H["⑧ De-vig · shin method"]
    H --> I["⑨ Aggregate<br/>fused 1X2 + disagreement band"]
    I --> J["⑩ Edge · fractional Kelly<br/>strict NO-BET rule"]
    J --> K["⑪ Log vectors"]
    K --> L["⑫ Report · 7 sections"]
    L --> M["⑬ Post-match Review<br/>distil generalizable lessons"]

    MKT[("💰 Market money<br/>Polymarket / Pinnacle")] -. anchor .-> E
    MKT -. anchor .-> I

    classDef agent fill:#eef6ff,stroke:#3b82f6,color:#0b3d91;
    classDef market fill:#fff7ed,stroke:#f59e0b,color:#7c2d12;
    class B,C,D,E,F agent;
    class MKT market;
```

---

# 🇨🇳 中文

## 📌 简介

`football-gambling-skill` 是一个**可解释、可复现**的足球赛事预测流水线,产出**校准后的概率分布**(1X2 胜平负、大小球、最可能比分),并对照**去水后的市场赔率**做价值分析、分数 Kelly 下注建议与晋级情景模拟。

它不是"拍脑袋"的预测器,而是一套 13 阶段、多智能体的工作流:**统计模型给出基线 → 官方数据支撑战术判断 → 市场资金作为最终锚 → 严格的下注纪律层**。每一个数字都能追溯到模型、数据源或市场价格。

## 🎯 实战战绩(2026 世界杯淘汰赛)

> 以下均为**赛前公开预测**、可对照公开比分核验的真实结果。

### ✅ 淘汰赛胜负预测准确率:**75%(8 场命中 6 场)**

| 比赛 | 预测胜者 | 实际结果 | 命中 |
|---|---|---|---|
| 法国 vs 摩洛哥(1/4) | 🇫🇷 法国 | 法国 2-0 | ✅ |
| 西班牙 vs 比利时(1/4) | 🇪🇸 西班牙 | 西班牙 2-1 | ✅ |
| 挪威 vs 英格兰(1/4) | 🏴 英格兰 | 英格兰 2-1 | ✅ |
| 阿根廷 vs 瑞士(1/4) | 🇦🇷 阿根廷 | 阿根廷 3-1 | ✅ |
| 法国 vs 西班牙(半决赛) | 🇪🇸 西班牙 | 西班牙 2-0 | ✅ |
| **决赛 西班牙 vs 阿根廷** | 🇪🇸 **西班牙** | **西班牙 1-0** | ✅ |

### 🏆 决赛"三连中"

决赛(西班牙 vs 阿根廷)三项独立预测**全部命中**:

| 预测维度 | 赛前预测 | 结果 |
|---|---|---|
| 🏆 冠军 | **西班牙** | 西班牙夺冠 ✅ |
| 🔢 最可能比分(第 1 位) | **1-0 西班牙** | 终场 1-0 西班牙 ✅ |
| ⚽ 大小球 | **小 2.5** | 常规 0-0 / 全场 1-0 ✅ |

### 🧠 战术层的可复现洞见(部分)

- **"总进球读匹配比赛 stakes"**:高压淘汰赛 → 低分(押小);死水局(三四名决赛)→ 高分(押大)。同一周内两极验证:三四名决赛 10 球 vs 决赛 0-0/1-0。
- **控制 + 顶级防守 > 顶级攻击**:西班牙 7 战全胜、决赛零封,连续冻结法国头号攻击线与阿根廷的梅西(全场 15 次触球)。
- **CLV(击败收盘线)为真实 edge 的度量**,优于单场胜负噪音。

> ⚠️ 说明:上表为**胜负/比分/大小球的赛前预测命中**记录;所有预测均在开赛前发布,可对照公开赛果核验。预测存在不确定性,过往表现不代表未来结果。

## ✨ 核心特性

- **双模型基线** — Dixon-Coles 双泊松(含低比分相关性校正 + 大小球 dispersion)与 Elo 评分,logit 空间融合。
- **市场锚定融合** — 以 shin/简单去水后的 Pinnacle & Polymarket 概率为锚,任何偏离都需 A/B 级证据支撑。
- **FIFA 官方数据战术层** — 48 队 × ~32 项指标(xG、转化率、禁区射门、头球/角球/传中、逼抢、零封…)驱动可解释的战术判断,而非叙事。
- **多智能体工作流** — 情报 / 战术 / 建模 / 综合 / 红队 五个角色,红队对抗式挑战后再定稿。
- **严格下注纪律** — 分数 Kelly + 上限 + **在分歧带下沿为负 edge 时强制 no-bet**;区分 edge 注与 challenge 注;逐注记录去水公允价用于 CLV。
- **晋级情景模拟** — 小组出线 / 淘汰赛对阵推演。
- **全程可追溯** — 每个概率都能回溯到模型输出、数据源或市场价格;跳过/失败的数据源在报告中显式标注,绝不编造。

## 🏗️ 流水线架构(13 阶段)

```
① 快照 snapshot ──► 抓取盘口/Pinnacle、fixture、球队数据、天气(失败即标注,不编造)
② 情报层 (Agent 2) ─► 按信源可信度分级新闻/伤停/停赛
③ 战术层 (Agent 3) ─► FIFA 官方数据 → 结构化战术特征(风格/定位球/节奏/让球)
④ 建模层 (Agent 1) ─► Dixon-Coles + Elo,带上界、可引用的小幅调整
⑤ 综合层 (Agent 4) ─► 以去水市场为锚的自有向量
⑥ 红队层 (Agent 5) ─► 对抗式挑战(伤停未定、锚点重复计数、平局低估…)
⑦ 复核 review ─────► ≤2 轮,仅事实错误强制重出
⑧ 市场去水 devig ──► shin 方法处理 Pinnacle
⑨ 聚合 aggregate ──► 融合 1X2 + 分歧带
⑩ 价值 edge ───────► 分数 Kelly，尊重 no-bet
⑪ 记录 log ────────► 各智能体 + 最终向量入库
⑫ 报告 report ─────► 7 段式:赛况/新闻/市场/天气/概率/价值/免责
⑬ 复盘 review ─────► 赛后过程 vs 战术读,沉淀可泛化教训
```

## 🚀 安装

```bash
git clone https://github.com/<your-name>/football-gambling-skill.git
cd football-gambling-skill

# 依赖(需要 numpy / scipy)
pip install -r requirements.txt

# 配置 API 密钥
cp .env.example .env
#   编辑 .env 填入你自己的 key(The Odds API / balldontlie / football-data 等)
set -a; source .env; set +a
```

> 需要 Python 3.10+;建模脚本依赖 `numpy` / `scipy`。所有密钥经环境变量读取,**仓库内无任何硬编码密钥**。

## 📖 使用示例

```bash
# 单模型预测(Dixon-Coles)
python scripts/dixon_coles.py predict --params params/dc_params.json --home Spain --away Argentina

# Elo 预测
python scripts/elo.py predict --ratings params/elo_ratings.json --home Spain --away Argentina

# FIFA 官方数据对位(战术层)
python scripts/fifa_fetch.py matchup --home Spain --away Argentina

# 市场资金锚(Polymarket)
python scripts/poly_lookup.py --home Spain --away Argentina --date 2026-07-19

# 赔率去水 + 价值/Kelly
python scripts/odds_utils.py devig --odds 1.65 3.9 5.5 --method shin
python scripts/kelly.py --prob 0.45 --prob-low 0.40 --odds 2.10
```

> 完整 13 阶段工作流与各智能体职责详见 [`SKILL.md`](./SKILL.md)。

## 🔌 数据源

| 层 | 数据源 | 用途 |
|---|---|---|
| 市场 | The Odds API(含 Pinnacle)、Polymarket | 去水公允价 / 资金锚 / CLV |
| 官方数据 | FIFA gameDay(公开只读) | 48 队 × ~32 项战术指标 |
| 赛程/球队 | football-data.org、balldontlie | fixture 交叉核对、标准信息 |
| 环境 | Open-Meteo | 场馆天气(按屋顶开合缩放) |
| 资金流(可选) | BetsAPI / Betfair | 高频盘口 / 订单流 |

## ⚠️ 免责声明

- 本项目输出为**概率分布与统计分析**,**仅供研究与参考,不构成投注建议**。
- 预测本质上存在不确定性;**过往命中记录不代表未来结果**。
- 涉及博彩的功能仅为**只读的价值分析与下注纪律建模**,不进行任何自动下单、不规避博彩商风控。
- 请遵守你所在司法辖区的法律;博彩有风险,量力而行,理性对待。

---

# 🇬🇧 English

## 📌 Overview

`football-gambling-skill` is an **explainable, reproducible** football match-prediction pipeline. It produces **calibrated probability distributions** (1X2, over/under totals, most-likely scorelines), then runs value analysis against **de-vigged market odds**, fractional-Kelly staking advice, and qualification-scenario simulation.

It is not a black-box guesser but a **13-stage, multi-agent workflow**: statistical models set the baseline → official data grounds the tactical read → market money is the final anchor → a strict staking-discipline layer sits on top. Every number traces back to a model output, a data source, or a market price.

## 🎯 Track Record (2026 World Cup knockouts)

> All entries below were **published pre-match** and are verifiable against public results.

### ✅ Knockout winner-call accuracy: **75% (6 of 8)**

| Match | Predicted winner | Actual | Hit |
|---|---|---|---|
| France vs Morocco (QF) | 🇫🇷 France | France 2-0 | ✅ |
| Spain vs Belgium (QF) | 🇪🇸 Spain | Spain 2-1 | ✅ |
| Norway vs England (QF) | 🏴 England | England 2-1 | ✅ |
| Argentina vs Switzerland (QF) | 🇦🇷 Argentina | Argentina 3-1 | ✅ |
| France vs Spain (SF) | 🇪🇸 Spain | Spain 2-0 | ✅ |
| **Final: Spain vs Argentina** | 🇪🇸 **Spain** | **Spain 1-0** | ✅ |

### 🏆 The Final — a clean sweep

Three independent pre-match calls on the Final (Spain vs Argentina), **all correct**:

| Dimension | Pre-match call | Result |
|---|---|---|
| 🏆 Champion | **Spain** | Spain won ✅ |
| 🔢 Most-likely scoreline (#1) | **1-0 Spain** | Full-time 1-0 Spain ✅ |
| ⚽ Total goals | **Under 2.5** | 0-0 in regulation / 1-0 full-time ✅ |

### 🧠 Reproducible tactical insights (selected)

- **"Match the totals read to the game's stakes"** — tense knockouts → low-scoring (lean under); dead rubbers (third-place playoff) → shootouts (lean over). Validated at both extremes in one week: bronze final 10 goals vs Final 0-0/1-0.
- **Control + elite defence beats elite attack** — Spain went 7-0, kept a clean sheet in the Final, and neutralised France's top-ranked attack and Argentina's Messi (15 touches all game).
- **CLV (beating the closing line) is the real measure of edge**, not noisy single-match win/loss.

> ⚠️ Note: the tables record **pre-match hit rate on winner / scoreline / totals**; every prediction was published before kickoff and is checkable against public results. Predictions are inherently uncertain — **past performance does not guarantee future results.**

## ✨ Key Features

- **Two-model baseline** — Dixon-Coles double-Poisson (low-score correlation correction + totals dispersion) and Elo, fused in logit space.
- **Market-anchored fusion** — anchored on shin/simple de-vigged Pinnacle & Polymarket probabilities; any deviation requires A/B-tier evidence.
- **FIFA official-data tactical layer** — 48 teams × ~32 metrics (xG, conversion%, box shots, headers/corners/crosses, pressing, clean sheets…) drive an explainable tactical read, not narrative.
- **Multi-agent workflow** — intel / tactics / modelling / synthesis / red-team roles; the red team adversarially challenges before anything is finalised.
- **Strict staking discipline** — fractional Kelly + caps + a hard **no-bet rule when edge is negative at the lower bound of the disagreement band**; separates edge bets from challenge bets; logs a de-vigged fair price per bet for CLV.
- **Qualification-scenario simulation** — group progression / knockout bracket.
- **Fully traceable** — every probability traces to a model output, data source, or market price; skipped/failed sources are flagged explicitly and never fabricated.

## 🏗️ Pipeline (13 stages)

```
① snapshot ───────► odds/Pinnacle, fixtures, team data, weather (flag failures, never fabricate)
② intel  (Agent 2)► tier news/injuries/suspensions by source credibility
③ tactics(Agent 3)► FIFA official data → structured tactical features (style/set-pieces/tempo/handicap)
④ models (Agent 1)► Dixon-Coles + Elo with bounded, citable adjustments
⑤ synth  (Agent 4)► own vector anchored on the de-vigged market
⑥ redteam(Agent 5)► adversarial challenges (unconfirmed XIs, anchor double-counting, draw underweight…)
⑦ review ─────────► ≤2 rounds; only factual errors force a re-emit
⑧ devig ──────────► shin method on Pinnacle
⑨ aggregate ──────► fused 1X2 + disagreement band
⑩ edge ───────────► fractional Kelly, respects no-bet
⑪ log ────────────► per-agent + final vectors
⑫ report ─────────► 7-section: context/news/market/weather/probabilities/edge/disclaimer
⑬ review ─────────► post-match process vs tactical read → distil generalizable lessons
```

## 🚀 Installation

```bash
git clone https://github.com/<your-name>/football-gambling-skill.git
cd football-gambling-skill

pip install -r requirements.txt

cp .env.example .env      # then fill in your own API keys
set -a; source .env; set +a
```

> Requires Python 3.10+; modelling scripts need `numpy` / `scipy`. All keys are read from environment variables — **no hardcoded secrets anywhere in the repo.**

## 📖 Usage

```bash
# Dixon-Coles prediction
python scripts/dixon_coles.py predict --params params/dc_params.json --home Spain --away Argentina

# Elo prediction
python scripts/elo.py predict --ratings params/elo_ratings.json --home Spain --away Argentina

# FIFA official-data matchup (tactical layer)
python scripts/fifa_fetch.py matchup --home Spain --away Argentina

# Market money anchor (Polymarket)
python scripts/poly_lookup.py --home Spain --away Argentina --date 2026-07-19

# De-vig + value/Kelly
python scripts/odds_utils.py devig --odds 1.65 3.9 5.5 --method shin
python scripts/kelly.py --prob 0.45 --prob-low 0.40 --odds 2.10
```

> The full 13-stage workflow and each agent's role are documented in [`SKILL.md`](./SKILL.md).

## 🔌 Data Sources

| Layer | Source | Purpose |
|---|---|---|
| Market | The Odds API (incl. Pinnacle), Polymarket | de-vigged fair price / money anchor / CLV |
| Official | FIFA gameDay (public read-only) | 48 teams × ~32 tactical metrics |
| Fixtures/teams | football-data.org, balldontlie | fixture cross-check, canonical info |
| Environment | Open-Meteo | venue weather (scaled by roof state) |
| Money flow (optional) | BetsAPI / Betfair | high-frequency lines / order flow |

## ⚠️ Disclaimer

- Outputs are **probability distributions and statistical analysis** — **for research and reference only, not betting advice.**
- Predictions are inherently uncertain; **past hit rates do not guarantee future results.**
- Betting-related features are **read-only value analysis and staking-discipline modelling** — no automated order placement, no circumvention of bookmaker controls.
- Obey the laws of your jurisdiction. Gambling carries risk — bet responsibly and within your means.

---

## 📁 Repository structure

```
football-gambling-skill/
├── SKILL.md            # 13-stage workflow + agent roles (core doc)
├── scripts/            # 39 scripts: dixon_coles / elo / aggregator / kelly
│                       #   poly_lookup / fifa_fetch / odds_utils / bet_ledger …
├── params/             # trained model params (DC coefficients / Elo ratings) — not secrets
├── references/         # methodology, data sources, source-credibility tiers
├── assets/             # templates & static resources
├── scenarios/          # qualification-scenario samples
├── .env.example        # API-key template (placeholders)
└── LICENSE             # MIT
```

## 📜 License

[MIT](./LICENSE)
