# Polymarket BTC 尾盘研究器

这是可运行的研究与 paper-trading 工具：自动发现当前 BTC 5 分钟 Up/Down 市场，采集 Up/Down 完整盘口，采集 60 秒参考 TWAP，保存到 SQLite，并在到期前 60 / 30 / 10 秒按真实盘口深度、滑点和 crypto taker fee 做模拟交易回测。

> 当前只做研究和 paper trading，不包含真钱下单。

## 为什么要区分“官方 TWAP”和“代理 TWAP”

5 分钟市场从 2026-08-14 起使用 Chainlink 60 秒 TWAP，并且开盘和结算都取该 TWAP。官方实时流需要 Polymarket CLOB API credentials 和 Chainlink API key。没有密钥时，本项目会用 Coinbase BTC-USD 成交价计算 60 秒滚动代理 TWAP；它只用于开发和特征研究，**不能当作结算真值**。之所以不用 Binance 作为加拿大默认源，是因为其公共 WebSocket 在加拿大会返回 HTTP 451。

## 快速开始

```bash
cd polymarket-tail-sweeper
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cp .env.example .env

tailsweep doctor
tailsweep discover
tailsweep collect --markets 3
tailsweep backtest --cutoffs 60,30,10 --stake 25
tailsweep backtest --cutoffs 60,30,10 --stake 25 \
  --export-calibration-svg results/calibration.svg \
  --export-calibration-csv results/calibration.csv
```

持续采集：

```bash
tailsweep collect --forever
```

采集器如果在一个周期中途启动，会自动等待下一个完整周期，确保开盘 TWAP 不缺失；它也会自动回查数据库里尚未结算的旧市场。

## 持续集成质量门禁

`.github/workflows/ci.yml` 会在 `main` 推送和 pull request 上使用 Python 3.11 与 3.12 分别安装项目，并执行完整测试、Ruff 和 `compileall`。工作流设置 10 分钟超时、同一分支只保留最新运行，并把仓库权限限制为 `contents: read`；它不读取数据库、`.env`、API 密钥或任何交易账户。

外部 Actions 固定到经核对的官方 release commit SHA，并在行尾保留版本标签以便审计；升级时必须同时更新 SHA、版本注释和对应测试。CI 只验证代码与合成测试，不会运行采集器、连接 Polymarket 私有凭据、生成实验结果或进行任何真钱操作。本地提交前仍可运行同一组命令：

```bash
python -m pytest -q
python -m ruff check .
python -m compileall -q src tests
```

## 官方 TWAP 配置

把以下四项写进本机 `.env`，不要发到聊天或提交到 Git：

```dotenv
POLYMARKET_API_KEY=...
POLYMARKET_API_SECRET=...
POLYMARKET_API_PASSPHRASE=...
CHAINLINK_API_KEY=...
```

`tailsweep doctor` 会显示 `official_twap: ready`，但不会打印密钥。

## 回测口径

- 在每个 cutoff 取不晚于该时刻的最新参考价生成方向信号。
- 成交使用 `cutoff + latency` 时刻之后出现的第一份盘口，最多等待 2 秒；不会使用信号产生前的旧盘口。
- 当前 TWAP >= 开盘 TWAP 时选择 Up，否则选择 Down；平局归 Up。
- 按 asks 从低到高吃单，模拟实际深度与滑点。
- Crypto taker fee：`shares × 0.07 × price × (1-price)`，逐档计算。
- 只有已解析出最终 outcome 的市场才进入收益统计。
- 报告会分开标记 `official` 与 `proxy`，禁止混合解释。

收益表同时报告成交量加权平均滑点：每笔先计算 `10,000 × (平均成交价 / 当时最优有效 ask - 1)`，再以成交 shares 加权。该口径只衡量跨档吃单造成的价格劣化，单位为 basis points，不含单独计入 PnL 的 taker fee；单档成交为 0 bps。它基于观察到的静态 ask 快照，不估计排队、撤单、冲击或未显示流动性，因此仍是 paper-trading 执行诊断。

同一收益表另报告成交名义成本加权的费率负担：每笔为 `10,000 × taker fee / 成交名义成本`，聚合时按名义成本加权。它与滑点分列，但两者都已经进入实际模拟投入和净 PnL；不能把两个 bps 指标再次从 PnL 中扣除。crypto fee 随价格变化，因此不同 cutoff 或参考源的平均 fee bps 可能不同，即使名义费率参数相同。

为把费率从抽象 bps 转为经济影响，收益表还报告 `fee_usdc`、`no_fee_roi` 与 `fee_drag`。`fee_usdc` 是同组模拟成交的 taker fee 总额；`no_fee_roi = (实际 PnL + fee) / 不含 fee 的成交成本`，保持市场、方向、盘口、深度与成交份额完全不变，只移除手续费；`fee_drag = no_fee_roi - 实际 ROI`。因此它是同批 paper fills 的确定性成本分解，不是换平台、改变订单类型或真实免手续费成交的预测。

`fee_drag_95%_ci` 对同一批按市场时间排序的成交做圆形移动区块 bootstrap；每次重采样都用完全相同的市场索引同时重算实际 ROI 与无手续费 ROI，再取两者之差，因此保留了反事实配对关系和短期市场依赖。区间刻画已观察 paper fills 在预设区块假设下的抽样变化，不是手续费制度参数的置信区间；当区块长度不小于市场数时，重采样只剩完整样本的循环平移，区间不能估计抽样不确定性。

`fee_drag` 同时反映 PnL 分子和投入分母中的 fee，不能简单等同于平均 `fee_bps`，也不能再从已含 fee 的实际 ROI 中重复扣除。该反事实不估计 maker rebate、费率制度变化、排队、撤单或市场冲击；正式研究仍应结合总交易数、配对区间、价格分布和费率规则版本解释。

报告还固定给出 0×、0.5×、1×、2× 四种 `fee_stress` 情景：保持每个市场、方向、盘口、深度、成交价和份额不变，只把该笔模拟 taker fee 乘以预先声明的倍数，再重算投入、PnL 与 ROI。1× 必须精确复现主收益表，0× 等于无手续费反事实；其余两行用于检查结论是否依赖当前费率制度，而不是预测未来费率或真实成交行为。

每档 ROI 同时使用按市场时间排序的圆形移动区块 bootstrap 给出 95% percentile 区间；四档在相同 source/cutoff 内使用完全相同的重采样索引，使区间比较不会混入不同的随机抽样。区间描述已观察 paper fills 在预设区块假设下的抽样变化，不是未来费率或策略收益的预测；区块长度不小于市场数时同样退化为完整样本的循环平移。

这些情景仍是同批成交的敏感性分析，不包含费率变化可能引起的订单类型、参与者行为、盘口深度或 maker rebate 变化。解释时必须并列披露全部四档及区间，不能根据结果事后只展示最有利费率。

收益表还区分普通的逐笔 `win_rate` 与按实际成交份额加权的 `share_hit`，并报告执行成本调整后的 `break_even = 总投入（含 fee）/ 总成交份额`。二元合约每份胜出支付 1 USDC，因此 `share_hit - break_even = 总 PnL / 总成交份额`；只有前者高于后者时，该组已实现样本才为正收益。这个恒等式用于经济口径核对，不是对未来胜率的估计，也不构成策略盈利证据；样本量、市场依赖和代理 TWAP 等限制仍需结合置信区间与数据质量诊断解释。

报告另给出市场等权的概率校准诊断：把所选合约的平均成交价 `mean_fill_p` 视作执行时隐含概率，与最终 `0/1` outcome 比较；`gap_hit_minus_p` 是实际命中率减去平均成交概率，`brier` 是 `(成交概率 - outcome)²` 的均值。校准 gap 和 Brier 都用按市场时间排序的圆形移动区块 bootstrap 报告 95% 区间，从而保留短期市场依赖。正 gap 表示样本内实现频率高于支付价格，负 gap 表示低于支付价格；Brier 越低只代表该批样本的概率误差越小，没有通用的“盈利阈值”。

`skill_vs_50 = 1 - brier / 0.25` 使用恒定 50% 概率预测作为预先固定的朴素基准：正值表示这批执行价格的平方概率误差低于 0.25，零表示相同，负值表示更差。该基准不使用样本结果调参，便于不同 cutoff 做同口径描述；但它不是可交易策略、不是市场中性收益基准，也不能替代与更强预测模型的样本外比较。

报告还给出市场等权二元 log loss：胜出合约为 `-ln(p)`，落败合约为 `-ln(1-p)`，其中 `p` 是所选合约的平均成交概率。它与 Brier 都是 proper scoring rule，但 log loss 对接近 0/1 的高置信错误惩罚更强；`log_skill_50 = 1 - logloss / ln(2)` 使用恒定 50% 概率作为同一朴素基准。log loss 也按市场时间做圆形移动区块 bootstrap 95% 区间；仅为避免 `ln(0)`，计算时把概率裁剪到 `[1e-15, 1-1e-15]`，正常有效盘口价格不受影响。

较低 log loss 或正 skill 只描述这批已选合约的概率误差，不能证明收益、因果预测力或样本外稳定性。ask 成交价还混合价差与滑点，样本受信号、盘口覆盖和结算可用性筛选；少量极端错误可能主导 log loss，因此必须和样本数、Brier、校准分箱、区块长度敏感性及数据质量漏斗一起报告，不能事后只挑更有利的评分规则。

总体 gap 可能让不同价格区域的正负偏差相互抵消，因此报告还使用预先固定的十个等宽区间 `[0.0,0.1), …, [0.9,1.0]` 输出 reliability bins。每个实际出现的区间分别列出市场数、平均成交概率、实现命中率、二者差值和 Brier；完全没有观测的区间直接省略，不补零、不插值。该表回答“偏差是否集中在特定尾部价格区间”，但不自动搜索最佳分箱，也不根据结果改变边界。

每个观测分箱同时报告实现命中率的 Wilson 95% 区间，并在 reliability SVG 中画成竖直误差棒。Wilson 区间在少量成功或失败时比普通正态近似更稳定，能直观看出尾部分箱的不确定性；但它仍把分箱内市场视为独立 Bernoulli 观测，不保留五分钟市场的时间相关性，也没有修正信号筛选或多分箱查看。因此它只用于分箱级描述，正式总体推断仍以按时间排序的移动区块 bootstrap 和更多真实市场为主。

同一 reliability 表还按价格分箱报告 `slippage_bps` 与 `fee_bps`：滑点按成交份额加权，费率负担按成交名义成本加权，口径与主收益表一致。该诊断用于区分“某个价格区间看似失准”与“该区间执行成本更高”两种现象；尤其 crypto fee 随 `price × (1-price)` 非线性变化，不能假设所有概率区间承担相同费率。

分箱执行成本仍来自观察到的静态 asks 与模拟成交，不估计队列、撤单、冲击或隐藏流动性，也不证明成本造成校准偏差。尾部分箱可能样本很少，必须和真实市场数、整体成本及未分箱结果共同解释，不能事后选择成本最低的区间作为新策略。

同一固定分箱还汇总 `ece_10bin = Σ(n_k / n) × |hit_k - p_k|` 与 `mce_10bin = max |hit_k - p_k|`。ECE 按真实市场数加权各观测区间的绝对 gap，因此不会像总体有符号 gap 那样正负抵消；它使用按市场时间排序的圆形移动区块 bootstrap 报告 95% percentile 区间，每次重采样后重新计算各固定分箱的概率和命中率。MCE 披露样本中偏离最大的观测区间。两者越小表示这套固定分箱下更接近对角线，但分箱数量、边界和小样本噪声都会影响数值，不能跨不同口径直接比较。

分箱会损失区间内部信息，且尾部区间可能只有极少市场；少于 10 个市场的观测区间会明确警告为描述性结果。ECE 区间刻画这批时间相关市场在固定分箱口径下的抽样变化，但不修正分箱选择、信号筛选或小样本向上偏差。当前不为单个稀疏分箱或 MCE 给出独立置信区间，也不把多个分箱当作相互独立检验；尤其 MCE 天然会挑中最极端的一格。正式解释应优先结合 ECE 区间、样本支持和更多真实市场，而不是把较小 ECE 或较大 MCE 单独当成模型证据。

`--export-calibration-svg` 把同一批固定分箱画成确定性 reliability diagram：横轴为区间内平均成交概率，纵轴为实现命中率，虚线对角线代表理想校准；点面积随真实市场数增加，tooltip 保留区间、市场数、gap 和 Brier。图只绘制已观察分箱，空数据时明确显示空状态，不生成示例点。连线仅帮助识别分箱顺序，不代表连续拟合函数；点离对角线较远也可能只是小样本波动，因此必须与分箱支持、整体区块区间及原表共同解释。

`--export-calibration-csv` 按 `source_kind → cutoff → bin_index` 确定性排序导出同一固定分箱，包含区间边界、市场数、平均成交概率、实现命中率、gap、Brier、滑点和费率负担。每行同时记录 schema version、软件版本、代码 revision、输入数据库 SHA-256、预设 cutoffs、stake、执行延迟及数据质量过滤参数；不记录本地数据库路径。命令还会生成同名 `.manifest.json` sidecar，独立保存这些参数、导出行数与 CSV SHA-256；即使没有合格分箱，空 CSV 仍有可审计的实验上下文。

CSV 与 manifest 只含聚合诊断及实验元数据，不写入市场 slug、订单簿、凭据、数据库路径或原始采集数据；重复使用相同代码、参数和数据库会生成相同字节内容，便于审计与外部制图。CSV SHA-256 用于发现导出后的意外修改，数据库摘要只能确认输入字节是否一致；两者都不能证明数据正确或不存在选择偏差。不得把摘要或参数不同的 CSV 当作同一次实验直接拼接。

可在移动、归档或外部制图后核验 CSV 与 sidecar；提供数据库快照时还会核对输入字节：

```bash
tailsweep verify-calibration-export results/calibration.csv
tailsweep verify-calibration-export results/calibration.csv \
  --database data/research-snapshot.db
```

核验会检查 manifest schema、CSV SHA-256、实际行数、列结构、逐行实验元数据及可选数据库摘要；同时验证概率与 Brier 的合法范围、固定分箱边界、Wilson 区间顺序、`gap = hit rate - mean probability` 恒等式、非负执行成本，以及 `source → cutoff → bin` 的严格排序与唯一性。这样即使外部工具重写了 manifest 摘要，语义损坏的聚合表也不会静默通过。它仍不是数字签名；若攻击者同时构造内部一致的 CSV、manifest 与数据库，仍需依靠独立保存的 commit SHA 和可信归档识别。

该诊断按市场等权，避免较深盘口因成交份额更大而机械地主导概率准确性；它仍使用实际 ask 成交均价，因此会混合市场概率、买卖价差和跨档滑点。样本还由参考信号选择，并非所有合约的无条件校准样本；代理 TWAP、结算误差、市场重叠和多次查看结果都可能造成偏差。校准 gap 区间不是因果效应、策略 alpha 或未来盈利保证，少于 20 个市场时仍只能探索性描述。

总体校准还可能让所选 Up 与 Down 合约的相反方向偏差互相抵消。`directional_calibration` 因此在每个参考源和 cutoff 内按实际选择的合约方向预先分层，分别报告市场数、平均成交概率、命中率、gap、Brier、log loss 与 `log_skill_50`；gap 和 log loss 都给出圆形移动区块 bootstrap 95% 区间。该分层不改变交易信号或成交模拟，用于检查普通概率偏差或高置信错误是否集中在某一方向。

方向组通常比总体样本更小，少于 20 个市场时会明确标记为探索性。Up/Down 的 gap、Brier 或 log loss 差异可能来自基础资产趋势、代理 TWAP、价差、采集覆盖或信号选择，而不是稳定的方向性错误定价；各方向区间也不是两方向差异的正式检验。当前不做多重检验或因果推断，不能根据较好的一侧事后关闭另一侧，也不能只披露更有利的评分规则。

## 固定方向信号基准

单独看策略命中率会把样本期间 BTC 的方向偏态误认为参考信号能力。`signal_benchmark` 在每个参考源和 cutoff 的完全相同合格市场上，从所选 side 与最终胜负还原真实 Up/Down outcome，并把信号是否正确逐市场配对比较两条预先固定规则：“永远选 Up”和“永远选 Down”。报告同时给出信号选 Up 比例、实际 Up 比例、信号命中率，以及相对两个固定方向的命中率差值和圆形移动区块 bootstrap 95% 区间。

两个固定方向必须并列披露，不能观察样本后只保留较弱的基准；少于 20 个配对市场时只作探索性描述。这里比较的是方向分类准确率，不使用成交价格、深度、fee 或 PnL，因此即使信号显著提高命中率，也不等于扣除成本后可盈利。基准还共享同一套参考信号可用性与盘口合格筛选，不能评价完全缺失的市场。

### 固定方向经济基准

可选实验把上述分类诊断推进到实际 paper-trading 经济口径：

```bash
tailsweep backtest --cutoffs 60,30,10 --stake 25 \
  --economic-direction-benchmark \
  --min-direction-improvement-bps 50 \
  --bootstrap-samples 10000 --bootstrap-block-size 12 --seed 1729
```

命令在同一参考源和 cutoff 下分别重放信号、“永远买 Up”和“永远买 Down”，三者都使用各自合约实际采集的 asks、深度、跨档滑点和 crypto taker fee。正式 ROI 比较只保留三种规则均有可执行盘口的共同市场，按市场开始时间配对，并报告原始合格数、共同样本数、信号样本保留率、三条 ROI，以及信号相对两条固定规则的配对圆形移动区块 bootstrap 95% 区间。两个固定方向必须一起报告，不能根据已观察结果挑选较弱者；固定规则仍要求相同的开盘与 cutoff 参考数据可用，以保持研究设计的纳入条件一致。

`--min-direction-improvement-bps` 在查看结果前声明信号相对每条固定规则必须多出的最小 ROI；示例中的 `50` 即 50 bps。`p_clear_up` 与 `p_clear_down` 分别是配对 bootstrap 重采样中 ROI 差值严格超过该门槛的比例，比只看区间是否跨零更直接对应实际经济问题。`delta_vs_best` 则在每次共同 bootstrap 抽样内取固定 Up/Down 中较高的 ROI，再计算信号差值；其区间和 `p_clear_both` 回答更严格的联合问题：“信号是否同时胜过两条固定规则及预设经济门槛”。这不是事后只挑样本内较强方向，因为两条规则始终并列，而且每次重采样都会重新取较高者。

上述支持率都以已观察共同样本、指定区块长度与静态执行模型为条件，不是 p 值、贝叶斯后验概率或未来盈利概率；门槛和两条基准都必须完整披露，不能事后选择最有利组合。`p_clear_both` 通常不高于单独比较，但三者使用不同的确定性随机流，有限 bootstrap 次数下不应把微小数值差异解释为精确概率排序。

共同支持避免把某一方向缺少盘口误解释为策略优势，但可能显著缩小样本；少于 20 个共同市场只作探索性描述，零共同样本显示 `n/a`，不会补值或生成示例结果。该实验仍只重放静态快照，不估计队列位置、撤单、隐藏流动性、冲击或真实成交概率，也不会发送真实订单。它衡量的是这批已采集市场上的成本调整后关联，不是因果效应、未来 alpha 或真实可执行收益保证。

`support_selection` 表专门检查共同支持是否改变样本构成：`signal_up_all` / `outcome_up_all` 使用所有能执行原信号的市场，`*_common` 只使用 Up、Down 和信号三种规则均可执行的市场，`*_shift` 是共同集比例减去原信号集比例。若保留率低或方向比例明显移动，固定方向 ROI 比较可能被非随机盘口缺失限制，应优先改善采集覆盖并同时披露原始样本。该表只是缺失机制的描述性诊断，不提供置信区间，不证明数据是随机缺失，也不能据此校正选择偏差。

收益表同时报告 `wait_p50` 与 `wait_p95`：从预设的 `signal + latency` 目标时刻，到数据库中首个可用盘口快照的实际等待毫秒数。它们按模拟交易逐笔统计，p95 使用线性插值，并受 2 秒最大等待窗口截断。该指标用于识别采集频率或缺包造成的额外执行滞后，不等同于真实网络延迟、交易所确认时间或订单成交概率；较短等待也不能证明快照期间盘口没有撤单或队列变化。

`ref_p50` 与 `ref_p95` 则衡量 cutoff 目标时刻所用最新 TWAP 的年龄：`目标时间 - 参考价时间戳`，单位毫秒。信号查询严格向后看且最多接受 5 秒前的参考价，因此该值不会为负；接近上限表示信号可能依赖陈旧输入，应作为数据质量风险披露。该诊断只覆盖 cutoff 参考价，不评价开盘 TWAP 的测量误差，也不能证明官方或代理源之间具有同等质量。

开盘锚点另报告 `open_p50`（`开盘参考时间戳 - 市场开始时间戳` 的中位数）与 `open_post`（偏移严格大于零的交易比例）。当前匹配窗口为开盘前 2 秒至开盘后 5 秒，并选择绝对时间差最小的观测；负值表示开盘前，正值表示开盘后。正偏移尤其会使代理价格含有开盘后的市场变化，必须披露并做敏感性分析；但官方源的发布时间语义可能不同，因此 `open_post` 是时间对齐警告，不是自动判定数据泄漏的显著性检验。

可在查看结果前用 `--max-opening-offset-ms` 预先声明允许的最大偏移；例如 `0` 排除所有开盘后锚点，`1000` 最多允许晚 1 秒。该筛选会在普通回测、延迟扫描和 walk-forward 中一致应用；数据质量表用 `excluded_open` 报告被排除市场数，walk-forward 导出也保存阈值。默认不筛选，以保持既有结果可比：

```bash
tailsweep backtest --max-opening-offset-ms 0
tailsweep latency-sweep --max-opening-offset-ms 0
tailsweep walk-forward --max-opening-offset-ms 0
```

阈值应按数据采集设计预先指定并与默认结果并列报告，而不是观察 PnL 后选择。筛选只能减少明显的时间对齐风险；它不会校正开盘 TWAP 测量误差，也不能恢复完全缺失的市场。

cutoff 参考价也可用 `--max-reference-age-ms` 预先限制年龄；例如 `1000` 只保留目标时刻前 1 秒内的最新 TWAP。程序仍先在固定 5 秒窗口内查找参考价，因此数据质量表会把“窗口内完全没有观测”计为 `missing_cutoff`，把“有观测但超过自定阈值”单独计为 `excluded_ref`。该阈值同样贯穿普通回测、延迟扫描、walk-forward 与可复现导出：

```bash
tailsweep backtest --max-reference-age-ms 1000
tailsweep latency-sweep --max-reference-age-ms 1000
tailsweep walk-forward --max-reference-age-ms 1000
```

默认不做额外年龄筛选，保持最多 5 秒的既有纳入规则。正式研究应在查看收益前声明阈值，并同时报告样本保留损失；较严格的阈值可能提高时间对齐质量，也可能因非随机缺包改变样本构成。

## 统计不确定性与复现

回测报告除点估计外，还给出 aggregate ROI 的 95% percentile bootstrap 置信区间。每次 bootstrap 以一笔完整交易为重采样单位，并保留该交易的 PnL 与投入金额，因此不同成交价格造成的投入差异会进入区间估计。默认使用 5,000 次重采样和固定随机种子 `1729`；报告会打印这两个参数。

```bash
tailsweep backtest --bootstrap-samples 10000 --seed 20261119
```

固定种子使相同数据库、参数和代码得到相同区间。少于 20 笔交易的分组会明确标记为 exploratory；bootstrap 区间只刻画已采样市场的抽样不确定性，不修正市场选择偏差、代理 TWAP 误差或策略调参造成的数据窥探。因此，在积累足够真实市场之前，输出不能解释为已验证的获利能力，也不会在仓库中伪造示例实验结果。

### 连续市场的时间依赖

BTC 五分钟市场可能在同一波行情中连续盈利或亏损，逐笔独立重采样会低估这种序列相关性。`--bootstrap-block-size` 提供圆形移动区块 bootstrap：先按市场开始时间排序，再随机抽取连续市场区块，区块越过样本末尾时从开头循环，最后截断到原样本长度。该方法同时用于普通 ROI 区间和延迟差值的配对区间。

```bash
tailsweep backtest --bootstrap-block-size 12 --bootstrap-samples 10000
tailsweep latency-sweep --bootstrap-block-size 12 --bootstrap-samples 10000
```

默认区块长度为 `1`，等价于此前的独立市场 bootstrap。对于五分钟市场，`12` 代表约一小时的连续区块；它只是预先指定的敏感性情景，不是从现有结果中调出的“最佳”参数。正式研究应并列报告例如 `1 / 3 / 6 / 12` 的结果，并说明区块 bootstrap 仍不能消除长期非平稳性或数据缺失偏差。

区块长度还必须相对于实际样本量解释：每次重采样需要的区块数为 `ceil(sample_size / block_size)`。当 `block_size >= sample_size` 时，每次抽样只会得到完整样本的一次循环移位，aggregate ROI 不变，置信区间会机械地退化为零宽；这不是高确定性的证据。普通回测、延迟敏感性和 walk-forward 报告都会明确警告该情形；walk-forward manifest 还保存 `bootstrap_blocks_per_draw` 与 `bootstrap_degenerate`，避免导出结果脱离方法限制后被误读。应在查看结果前选择小于预期样本量的区块长度，并并列披露其他合理长度。

## Walk-forward 样本外评估

全样本比较 cutoff 后再汇报同一批数据的最佳结果会产生数据窥探。`walk-forward` 使用固定长度的滚动训练窗，只根据过去市场的 aggregate ROI 选择 cutoff，再把选择冻结并评估紧接着的非重叠测试窗：

```bash
tailsweep walk-forward --cutoffs 60,30,10 --latency-ms 250 \
  --train-markets 120 --test-markets 24 \
  --bootstrap-samples 5000 --bootstrap-block-size 12 --seed 1729
```

- `official` 与 `proxy` 分开运行，禁止混合选择参数；
- 每个参考源先保留所有候选 cutoff 都有结果的 complete-case 市场，避免候选间样本不同；
- 每折用此前 `train-markets` 个完整市场选取训练 ROI 最高的 cutoff，平局时确定性地选择较小 cutoff；
- 随后的 `test-markets` 个市场只用于一次样本外计分，各测试折互不重叠；训练窗随后向前滚动一个测试窗；
- 报告给出每折训练/测试时间边界、选择的 cutoff、各 cutoff 被选次数，以及合并后的样本外 PnL/ROI 和 95% 区间。

样本外 ROI 区间只对各非重叠测试折实际执行的市场按时间排序，并使用与主回测相同的圆形移动区块 bootstrap；训练市场不会混入区间。该区间以每折已经选定的 cutoff 为条件，不在每次 bootstrap 中重新执行参数选择，因此刻画的是已实现样本外路径的不确定性，而不是完整的模型选择不确定性。cutoff 选择次数用于检查参数是否在不同训练窗中频繁跳变。

### complete-case 覆盖损失

要求所有候选 cutoff 都有可比结果能避免不同参数使用不同市场，但完整样本筛选本身也可能引入选择偏差。报告会比较“至少在一个所需 cutoff 有结果”的市场数与“所有所需 cutoff 都有结果”的共同市场数，并给出排除数和完整率；若启用固定基准，基准 cutoff 也计入所需集合。零个已观测市场时完整率显示为 `n/a`，不会伪造 0% 或 100%。

该分母只能覆盖至少在一个所需 cutoff 出现的市场，无法识别所有 cutoff 都同时缺失、因采集器停机而完全未进入结果集的市场。因此低完整率是数据质量警告，高完整率也不能证明不存在缺失偏差。诊断会写入确定性 manifest，便于在研究报告中披露 complete-case 筛选造成的样本损失；它不会填补或推断缺失结果。

### 内部时间轴缺口

为了识别所有 cutoff 同时缺失的完整周期，覆盖报告还会在首个与末个已观测市场之间，以最早时间戳为锚点构造 300 秒网格，报告预期周期数、网格内覆盖率、缺失周期和偏离网格的异常时间戳数量。这样即使 complete-case 完整率为 100%，中间整段采集停机仍会显示为时间轴缺口。零观测时覆盖率为 `n/a`，不会生成虚构时间范围。

该诊断只覆盖首末观测之间的内部区间，无法判断采集开始前或停止后的市场，也不推断缺失周期的盘口、参考价格或收益。网格以最早观测时间为锚点，因此异常时间戳指标用于发现相对间隔错误，不替代与外部市场目录的完整对账。所有字段写入 manifest，真实数据不足时只能作为采集质量的探索性证据。

### cutoff 选择稳定性

相同的 cutoff 选择次数可能对应完全不同的时间路径：参数可以长期稳定后只切换一次，也可以每折来回跳变。报告因此按测试折的真实时间顺序计算 `switches / switch_opportunities`、切换率、使用过的 cutoff 数量和最长连续保持折数。只有一折时没有切换机会，切换率显示为 `n/a`，不会错误地报告为 0%。

该诊断用于识别自适应规则是否对训练窗中的小变化过度敏感；高切换率可能提示参数不稳定、市场制度变化或样本过少，但不是显著性检验，也不能单独证明过拟合。指标完全由已经冻结并执行的 walk-forward 选择路径计算，不重新选择参数；确定性导出会保存同一组诊断，便于复核。少量折数下只能作探索性描述。

### 训练期选择边际

每折报告获胜 cutoff、训练 ROI 第二名和 `selected - runner-up` 边际。边际接近零表示参数选择对很小的训练样本变化可能敏感；完全相等时仍按既有规则确定性选择较小 cutoff，同时明确记录零边际。只有一个候选 cutoff 时没有第二名，相关字段显示为 `n/a`，不会伪造比较。

选择边际只使用该折之前的训练市场，不读取测试结果，因此不会引入未来信息；但它仍是样本内描述，不是显著性检验，也不能证明选中 cutoff 会在样本外胜出。项目不设置事后“足够大”的边际阈值，研究者应结合折数、选择切换率和样本外结果披露参数选择的不确定性。逐折字段会写入 CSV，并进入 SVG 自适应折点与最差折的 tooltip/data 属性，便于联合检查训练选择脆弱性和随后 OOS 表现；单候选时第二名与边际明确显示为 `n/a`，不会伪造零边际。

### 选择边际与 OOS 表现关联

每个参考源还报告训练期选择边际与随后测试折 ROI 的 Spearman 秩相关系数及有效配对折数。该诊断只使用存在第二名的折；并列值采用平均秩，因此不要求边际或 ROI 近似正态。少于两对、所有边际相同或所有测试 ROI 相同时相关系数显示为 `n/a`，不会把无方差样本解释为零相关。结果进入终端报告和确定性 manifest。

该相关系数回答的是探索性问题：“训练期胜出更明显的参数，是否往往对应更高的下一折 OOS ROI？”它不报告 p 值或置信区间，因为折数通常较少、滚动训练历史重叠且市场制度存在时间依赖；同一数据上检验多个候选集还会产生多重研究假设。即使相关系数较高，也不能证明选择边际具有预测力或因果作用，必须结合有效配对数、时间路径和更多真实市场验证。

为检查相关方向是否被单个异常折驱动，报告还会依次删除每个配对折并重算 Spearman ρ，给出有效 leave-one-fold-out 重算次数、最小/最大范围及产生两个极值的被删除折号。删除后少于两个配对或任一序列无方差的重算不进入范围，并在有效次数中如实反映；多个删除结果产生相同极值时确定性记录最早折号。折号可与 CSV/SVG 中的 UTC 测试窗口、样本数和投入交叉核对。若范围跨过零，说明相关方向对至少一个折的删除敏感；即使范围同号，也不能据此证明稳健预测关系。该范围是影响诊断，不是置信区间，也不是独立验证样本，因为留一结果共享绝大多数折且滚动训练历史重叠。

为避免事后主观解释区间，方向分类在计算前固定为四种：所有有效留一 ρ 严格大于零为 `stable_positive`，全部严格小于零为 `stable_negative`，范围包含或跨越零为 `sign_sensitive`，没有有效重算为 `indeterminate`。分类写入终端汇总、manifest、SVG 摘要和影响折 CSV；它只压缩描述影响范围，不衡量统计显著性、预测强度或因果关系，必须与有效重算数共同报告。

文本报告为每个参考源分别列出最小/最大 LOO ρ 的影响折证据，包括角色、被删除折号、重算 ρ、该折训练选择边际、OOS ROI、测试市场数、投入及 ISO 8601 UTC 测试窗口。同一折对应两个极值时保留两行角色记录；没有有效重算时输出带原因的 `n/a`，不会要求读者从 SVG hover 或原始时间戳自行拼接证据。

终端报告还会按真实折号顺序打印完整的 LOO ρ 路径，并在对应折后标记预先定义的 `min` / `max` 角色。这样无需打开 CSV 就能发现极值之间是否存在平滑变化、跳变或多个近似影响折；该路径与 `walk_forward_loo.csv` 使用同一批有效重算，不补齐无效值，也不把折间形状解释为时间序列置信带或显著性证据。

报告同时计算每个有效 LOO ρ 相对完整折级样本 ρ 的绝对变化，并确定最大变化及其被删除折号；精确并列时固定选择较早折。该量直接回答“单折删除最多能把相关估计移动多少”，并写入终端、SVG、manifest 与完整 LOO CSV。它是影响强度诊断，不是标准误、置信区间或显著性检验；完整样本 ρ 不可计算时不会伪造变化值。

确定性 SVG 的第三个面板绘制同一批折级配对：横轴是训练选择边际，纵轴是紧随其后的 OOS ROI，每个点以 `F折号` 标记并在 tooltip 中保留参考源、cutoff、测试样本数、投入和 UTC 窗口。面板同步显示各参考源的 Spearman ρ、配对数、leave-one-fold-out 范围/有效次数及最小/最大值对应的删除折号。产生最小 LOO ρ 的被删除折使用红色虚线外环，产生最大值的折使用绿色点线外环；若同一折同时对应两个极值，则以不同半径的同心环同时呈现。环的 tooltip 记录重算后的 ρ 和该折样本支持。单候选或没有第二名时显示无配对数据，只有一个配对或无方差时仍显示真实观察值但将无法计算的统计量标为 `n/a`。散点图不含拟合线或置信带，避免把少量、时间相关的折误读为稳定关系。

### 训练窗口长度敏感性

训练窗口长度决定参数选择更重视近期市场还是更长历史，应在查看结果前预先声明。`--train-market-sizes` 会并列评估多个窗口，并自动包含主参数 `--train-markets`：

```bash
tailsweep walk-forward --cutoffs 60,30,10 \
  --train-markets 120 --train-market-sizes 60,120,240 \
  --test-markets 24 --bootstrap-samples 10000 --seed 1729
```

所有窗口都等到最大训练长度具备历史后才开始评估，并使用相同的 non-overlapping 测试折；因此窗口间的 ROI、cutoff 切换率和平均选择边际不会混入不同测试时期。敏感性表是单独的对齐比较；主 `--train-markets` 汇总仍保留其最早可用的 OOS 折，所以它可能与表中同一窗口的受限结果不同。报告和 manifest 同时保存共同的 evaluation start、首末测试时间、折数与测试市场数，便于核对 OOS 路径确实对齐。多个窗口会分别执行完整 bootstrap，运行时间近似随窗口数量增加。

该表是预声明的敏感性分析，不用于事后挑选表现最好的窗口；ROI 仍是 paper-trading 样本外结果，且各窗口共享同一批有限市场，不能视为相互独立的重复实验。窗口结论仍可能受制度变化、缺失数据和候选 cutoff 集合影响，没有足够真实市场时只能标记为探索性。

### 样本外折间一致性

聚合 OOS ROI 可能由少数异常测试折驱动。每个参考源的汇总因此同时报告严格正收益测试折的 `positive_folds / folds`、对应比例、测试折 ROI 中位数、`fold_roi_mad`，以及最差测试折编号与 ROI。MAD 是各折 ROI 到中位数绝对距离的中位数，与 ROI 使用相同单位；它比标准差更不容易被单个极端折支配。最差折按 ROI 最小值选择，完全平局时确定性地记录较早折，便于回到逐折 CSV 审计对应窗口。正好为零的折不计为盈利；偶数折的中位数使用中间两个值的平均值。测试折均为既有的非重叠 OOS 窗口，指标不改变 cutoff 选择、样本纳入或 bootstrap 区间。

这些指标只描述已观察路径的横向一致性：不同折共享滚动训练历史，且相邻市场仍可能受同一行情制度影响，因此盈利折比例不能当作独立伯努利试验，中位数和 MAD 也没有在此提供置信区间。只有一折时 MAD 必然为零，不能解释为稳定。最差折不是 VaR、置信下界或未来最坏情景，其时间尺度由 `--test-markets` 决定。它们不能替代 aggregate ROI 的区块 bootstrap、固定基准配对比较或回撤分析；折数较少或真实市场不足时仍只能标记为探索性。字段会写入确定性 manifest；SVG 还用虚线 `W` 外环标出对应累计 PnL 点，tooltip 给出该折 ROI、折 PnL 与累计 PnL，方便从负尾汇总回到路径和逐折 CSV 审计。下方逐折 ROI 面板以每折实际测试投入归一化，避免只看绝对 PnL 时把资金规模差异误当成表现差异；启用固定基准时，同折空心方块及配对虚线展示固定规则 ROI，tooltip 给出 `adaptive - fixed` 差值。所有自适应折点和最差折标记还保存训练 ROI、第二名与选择边际、测试市场数、实际投入、原始 `test_start_ts` / `test_end_ts` 属性，并显示规范 UTC 测试窗口，便于联合核对选择脆弱性、ROI 分母、样本支持以及与 CSV、manifest、外部行情制度记录的对应关系。该面板只展示已观察点估计，不提供折级置信区间或独立重复试验。

### 样本外 PnL 路径回撤

聚合 ROI 可能掩盖中途的大幅亏损。每个参考源的 OOS 汇总因此按非重叠测试折的时间顺序累加 paper-trading PnL，并报告历史峰值到随后谷值的最大回撤、对应折号、持续折数及首次恢复前高的折号。计算从 OOS 开始前的累计 PnL `0` 起步，因此首折亏损会从 `peak_fold=0` 计量；样本结束仍未回到该峰值时明确显示 `unrecovered`，全程没有回撤时持续时间为 `0` 且路径显示为 `n/a`。

持续折数从峰值折计到恢复折；若未恢复，则计到最后一个已观察折，因此它受样本终点截断，不能解释为未来恢复时间。确定性 SVG 用带字母的空心圆标注最大回撤的 `P`（peak）、`T`（trough）和已观察到的 `R`（recovery），每个标记的 tooltip 给出参考源、折号和累计 PnL；未恢复时不会绘制虚构的恢复点。该指标是绝对 PnL 金额，不是账户净值回撤率：项目没有假设初始本金、保证金或跨市场资金占用。它也不提供回撤置信区间，不能外推真实资金风险或未来最坏损失；在真实样本不足时仅用于描述已观察到的 paper-trading 路径。结果会进入确定性 manifest，便于研究附录复核。

### 区块长度稳健性

区块长度是对连续市场相关持续时间的研究假设。除主报告使用的 `--bootstrap-block-size` 外，可预先指定多个长度并列计算同一条样本外路径的置信区间：

```bash
tailsweep walk-forward --cutoffs 60,30,10 \
  --train-markets 120 --test-markets 24 \
  --bootstrap-block-size 12 --bootstrap-block-sizes 1,3,6,12 \
  --bootstrap-samples 10000 --seed 1729
```

稳健性表固定 cutoff 选择、测试市场、ROI 点估计和随机种子，只改变圆形移动区块的长度；因此区间宽度变化可直接反映结论对短期序列相关假设的敏感性。多个长度必须在查看结果前预先声明，不能事后选择最窄区间。它仍不能处理长期非平稳、缺失数据偏差或完整的模型选择不确定性。导出 manifest 会保存全部稳健性区间和参数。

表中的 `blocks/draw` 显示每次 bootstrap 抽样实际拼接的区块数。若显示为 `1`，报告会标记退化警告：对应区间以及固定基准的 `bootstrap_support` 都无法估计抽样不确定性，只能说明完整样本的循环移位保持点估计不变。

### 固定规则样本外基准

仅报告自适应选择的 ROI 不能判断滚动调参是否真正增加价值。`--benchmark-cutoff` 可指定一个事前固定、永不调参的 cutoff，并在完全相同的样本外市场上进行配对比较：

```bash
tailsweep walk-forward --cutoffs 60,30,10 --benchmark-cutoff 60 \
  --min-roi-improvement-bps 100 \
  --train-markets 120 --test-markets 24 \
  --bootstrap-block-size 12 --bootstrap-samples 10000 --seed 1729
```

报告给出自适应 ROI、固定规则 ROI、`adaptive - fixed` 差值及配对移动区块 bootstrap 95% 区间。若同时设置 `--bootstrap-block-sizes`，每个预声明长度都会使用同一批配对市场分别计算差值区间；点估计保持不变，从而检查“自适应优于固定规则”的结论是否依赖某个时间相关假设。基准 cutoff 可以不在自适应候选集中，但会加入 complete-case 支持条件，确保两条规则使用同一批市场；这可能减少可用样本，报告中的覆盖数会反映该影响。SVG 的折级 ROI 面板用空心方块显示同折固定规则结果，并连接对应自适应圆点；它只辅助定位差异来自哪些折，正式推断仍应使用配对区块 bootstrap 汇总。基准与区块长度必须在查看结果前声明，不能事后只保留最有利组合。差值区间仍以已经实现的 cutoff 选择路径为条件，不包含完整的模型选择不确定性。

`--min-roi-improvement-bps` 增加事前声明的经济显著性门槛：`100` bps 表示自适应规则的聚合 ROI 至少应比固定规则高 1 个百分点。报告把配对差值及其 95% 区间减去该门槛，只有整个区间高于零才标记为 `above_hurdle`；整个区间低于零标记为 `below_hurdle`，跨越零则为 `inconclusive`。门槛必须与 `--benchmark-cutoff` 同时使用，并在查看结果前基于研究设计确定，不能事后调到刚好通过。它用于区分统计显著性与足以支持额外自适应复杂度的效果大小，并不声称是实际手续费、滑点或模型风险的估计；本项目仍只做 paper-trading，真实经济含义有待更多真实数据验证。

同一行还报告 `bootstrap_support`：在配对圆形移动区块 bootstrap 中，`adaptive - fixed` 严格超过预声明经济门槛的重采样比例。相比只看三档区间结论，该比例能展示证据距离边界有多远；固定随机种子、样本和区块长度时结果完全可复现，并会写入 manifest。它是以已观察样本、已冻结选择路径和指定区块长度为条件的 bootstrap 稳健性诊断，不是频率学派 p 值、贝叶斯后验概率或策略未来盈利概率；多个区块长度之间的变化应作为时间依赖假设敏感性披露，不能事后挑选最有利比例。

若共同样本不足 `train + test`，命令只报告实际覆盖数并明确显示没有可用折，不生成或填补实验结果。少于 20 个样本外市场会标记为探索性。训练/测试长度、候选 cutoff 和 bootstrap 区块长度应在查看样本外表现前预先确定；walk-forward 能减少参数选择泄漏，但不能消除市场制度变化、缺失数据或多重研究假设带来的偏差。

### 可复现研究导出

`--export-dir` 会把 walk-forward 的聚合结果写成稳定的 JSON 清单和逐折 CSV，便于独立复核、绘图与研究附录引用：

```bash
tailsweep walk-forward --cutoffs 60,30,10 --latency-ms 250 \
  --train-markets 120 --test-markets 24 \
  --bootstrap-samples 5000 --bootstrap-block-size 12 --seed 1729 \
  --export-dir reports/walk-forward-v1
```

- `walk_forward_manifest.json` 记录软件版本、全部方法参数、输入数据库 SHA-256、complete-case 与内部时间轴覆盖、cutoff 选择稳定性、训练窗口敏感性、折间一致性、PnL 路径回撤及样本外汇总；
- manifest 的 `analysis_fingerprint` 对 schema 版本、软件版本、Git 代码修订、输入数据库 SHA-256、完整参数、候选 cutoff 及派生文件摘要做规范化 JSON 后计算 SHA-256；参数字典顺序或输出目录不同不会改变它，任何受纳入字段变化都会产生新的 64 位十六进制标识，便于研究附录和结果表确认是否来自同一实验配置；
- `walk_forward_folds.csv` 记录每折的训练/测试边界、冻结的 cutoff、训练期第二名与选择边际、样本外结果及可选固定基准结果；
- `walk_forward_influence.csv` 按参考源和 `min/max` 角色记录 LOO 方向分类、极值对应的被删除折号、重算 ρ、选择边际、OOS ROI、测试样本支持及 epoch/UTC 窗口；无有效重算时仅保留表头，不生成虚构记录；
- `walk_forward_loo.csv` 按参考源和删除折号保存完整样本 ρ、每一次有效 LOO 重算 ρ、绝对变化，并标记其是否为最大变化或确定性最小/最大极值，同时保留方向分类及该折样本支持；无效重算不伪造数值，没有有效重算时仅保留表头；
- `walk_forward_oos.svg` 上方画出各参考源的累计样本外 PnL 路径并标注最大回撤峰值、谷值、已观察恢复点及最差 ROI 测试折，下方以零轴展示每折按实际测试投入归一化的 OOS ROI；启用固定基准时还会显示同折空心方块、配对连线和差值 tooltip。实心点颜色表示仅由过去训练窗选出的 cutoff；自适应折级 tooltip 同时显示训练 ROI、第二名、选择边际、测试市场数、实际投入和 UTC 测试窗口，SVG 属性保留对应数值与 epoch 边界。SVG 不依赖额外绘图库，可直接用于研究附录；
- manifest 的 `artifacts` 保存逐折 CSV、影响折 CSV、完整 LOO CSV 与 SVG 的 SHA-256；不写入原始盘口、参考价格、密钥、数据库路径或墙上时钟时间。相同数据库、代码与参数会生成字节一致的文件；
- `reports/` 默认被 Git 忽略，避免误提交派生结果或潜在敏感数据。正式复现时应停止采集或复制一个稳定数据库后再运行，防止导出期间输入变化。

图中上方面板每个点是一个非重叠测试折的聚合 PnL，不是逐市场净值；折间连线只帮助观察结果的时间路径。下方面板是同一测试折的 `test_pnl / test_spent`，用于在投入规模不同时比较收益率，不是单笔市场收益分布；基准方块与自适应圆点使用完全相同的折级市场支持，但分别披露自身实际投入，因为成交量与费用可能令分母不同。UTC 窗口由既有 epoch 边界确定性格式化，只帮助定位时间制度，不补充或推断缺失市场。两个面板都不提供置信带，也不能证明趋势、折间独立性或盈利稳定性。若没有合格折，SVG 会明确显示空结果，不会生成示例曲线。

SVG 上方只画自适应规则的累计路径；固定基准只进入下方折级 ROI 配对标记。固定基准的逐折完整数值保存在 CSV，配对汇总与差值区间保存在终端报告和 manifest，避免把两种统计口径混入同一条累计线。

这些文件仍是 paper-trading 聚合结果，不代表真实成交；没有足够真实市场时只能标记为探索性或待验证，不能用图表或导出格式替代实证证据。

导出会在本地 Git 元数据可用时自动把 40 位 `HEAD` 写入 `code_revision`；工作树有已跟踪或未跟踪改动时追加 `-dirty`，提醒当前运行不能由该 commit 单独重建。通过 wheel 等不含 Git 元数据的环境运行时字段为 `null`，不会伪造 revision。检测只调用本地只读 Git 命令，不联网，也不记录仓库路径、diff 或文件名。

导出后可重新计算 manifest fingerprint，并可选核对当时的只读数据库快照：

```bash
tailsweep verify-export reports/walk-forward-v1/walk_forward_manifest.json
tailsweep verify-export reports/walk-forward-v1/walk_forward_manifest.json \
  --database data/research-snapshot.db
```

成功时命令总会先验证同目录逐折 CSV、影响折 CSV、完整 LOO CSV 与 SVG 的 SHA-256，并打印 `artifacts=verified`、fingerprint 及数据库是 `verified` 还是 `not_checked`；文件缺失或被修改、schema 不支持、必要字段缺失、参数被修改、fingerprint 不匹配或数据库 SHA-256 不一致时返回失败。artifact 只能是 manifest 同目录下的普通文件名，符号链接和路径穿越会被拒绝。验证过程只读取 JSON、四份派生文件及可选数据库，不连接市场、不修改文件，也不需要采集或交易凭证。

`analysis_fingerprint` 是实验输入身份标识，不是 Git commit 签名、文件真实性证明或研究结果哈希。`code_revision=null` 时仍应在外部记录构建来源；`-dirty` 只能提示存在未提交内容，不能保存或恢复这些改动。正式引用应同时保留 manifest、对应 commit 和只读数据库快照。标识也不证明输入数据完整、方法正确或结果具有统计显著性。

## Stake 与盘口深度敏感性

单一小额 stake 可能掩盖盘口深度约束。`stake-sweep` 对预先给定的 paper stake 分别重跑深度成交，并在每个参考源和 cutoff 内只保留所有 stake 均有结果的共同市场：

```bash
tailsweep stake-sweep --cutoffs 60,30,10 --stakes 5,25,100 \
  --latency-ms 250 --max-reference-age-ms 1000 \
  --bootstrap-samples 10000 --bootstrap-block-size 12 --seed 1729 \
  --min-roi-degradation-bps 50 \
  --export-csv results/stake_sweep.csv \
  --export-svg results/stake_sweep.svg
```

报告并列给出各 stake 的原始 eligible 数、共同样本数与保留率，以及共同样本上的完全成交率、平均资金使用率、份额加权滑点、成交成本加权 fee bps、PnL 和 ROI。最小的预设 stake 是固定基准；每个更大 stake 的 ROI 差值使用同一批按时间排序的市场做配对圆形移动区块 bootstrap，并报告 95% percentile 区间。`p_degrade` 是 bootstrap 重采样中“基准 ROI 减去当前 stake ROI”超过预设 `--min-roi-degradation-bps` 的比例。较大 stake 的完全成交率或资金使用率下降，表示观察到的静态 asks 无法承载目标规模；滑点上升则表示需要吃入更差价位。

该实验仍是 paper-trading 静态快照模拟，不估计排队、撤单、隐藏流动性、订单冲击或真实成交概率。stake 集合、经济门槛、区块长度和随机种子必须在查看结果前声明；共同样本少于 20 个市场时只作探索性描述。区间只刻画已观察共同市场的抽样不确定性，不修正市场选择偏差或 stake 集合的数据窥探；当区块长度不小于共同市场数时会明确警告区间退化。`p_degrade` 是描述性 bootstrap 支持比例，不是后验概率、因果概率或传统 p 值。

`--export-csv` 写出确定性聚合表；每行重复保存 schema 版本、64 位 `analysis_fingerprint`、软件版本、代码 revision、数据库 SHA-256、完整 cutoff/stake 集合、延迟与时间对齐筛选参数，并包含报表中的 bootstrap 设置和经济门槛。fingerprint 对规范化参数和排序后的全部聚合结果行一起做 SHA-256：相同输入、代码与结果会产生相同标识，任一参数或结果变化都会改变标识，便于核对多个附件是否来自同一实验口径。它不是数字签名，也不会证明数据质量、代码正确性或统计显著性。导出不包含市场 slug、逐笔盘口、数据库路径或采集数据；相同输入与代码会产生字节一致的 CSV，便于申请材料复核而不泄露原始数据。

可单独验证 CSV 的 schema、各行 provenance 一致性与完整结果指纹，并可选核对当时使用的只读数据库快照：

```bash
tailsweep verify-stake-export results/stake_sweep.csv
tailsweep verify-stake-export results/stake_sweep.csv \
  --database data/research-snapshot.db
```

成功时打印 fingerprint，以及数据库是 `verified` 还是 `not_checked`；列缺失、元数据不一致、参数或结果被修改、指纹不匹配、数据库哈希不一致都会失败。验证只读取聚合 CSV 和可选数据库，不连接市场、不恢复原始盘口，也不证明未被共同替换的 CSV 与数据库来自可信来源；正式引用仍应另外保留对应 commit。

`--export-svg` 生成依赖零额外绘图库的确定性图表：横轴为预设 paper stake，纵轴为相对最小 stake 的共同样本 ROI 差值（bps），竖线为配对移动区块 bootstrap 95% 区间；每个点的 tooltip 同时披露共同市场数、完全成交率、资金使用率和 `p_degrade`。SVG 根节点保存同一 `analysis_fingerprint`，可与 CSV 对账，但图本身不替代 CSV 验证。负差值表示较大规模下观察到的 paper ROI 更差，不代表真实订单一定产生同等冲击；没有足够结果时图会明确显示空状态，不绘制模拟曲线。

## 延迟敏感性

`--latency-ms` 模拟从信号形成到订单能够触达盘口的固定延迟，默认值为 `0`。即使延迟为零，执行也只会选择信号时刻或之后收到的第一份盘口，从而保持时间上的因果顺序。

```bash
tailsweep backtest --cutoffs 60,30,10 --latency-ms 250
```

报告会打印实际使用的延迟和 2 秒最大等待窗口。多延迟敏感性可一次运行：

```bash
tailsweep latency-sweep --cutoffs 60,30,10 --latencies-ms 0,250,500,1000 \
  --bootstrap-samples 5000 --bootstrap-block-size 12 --seed 1729
```

不同延迟可能因盘口覆盖差异纳入不同市场，直接比较各自 ROI 会混合延迟效应与样本变化。`latency-sweep` 因此在每个参考源和 cutoff 内先取所有延迟均可成交的市场 slug 交集，再只用这批共同样本计算 `common_pnl` 和 `common_roi`；同时保留每个情景原本的 `eligible` 数量，并报告 `retained = common / eligible`，直接展示共同样本筛选造成的样本损失。某情景没有 eligible 市场时保留率显示 `n/a`，不会伪造 0% 或 100%。

表中的 `delta_vs_base` 是当前延迟的共同样本 ROI 减去最小延迟的共同样本 ROI。95% 区间使用配对 percentile bootstrap：每次按市场 slug 重采样，并让当前延迟与基准延迟使用完全相同的抽样索引，从而保留同一市场两种执行情景之间的相关性。默认 5,000 次、随机种子 `1729`，参数会打印在报告中以便复现。

该表是配对的 paper-trading 延迟敏感性分析，不包含真实成交，也不对共同样本之外的市场进行插值。保留率只描述每个延迟情景中有多少可成交市场也出现在所有其他情景，并不判断缺失机制是否随机；低保留率提示配对结论适用范围较窄，高保留率也不能排除所有延迟同时缺失的市场。共同样本为零时 ROI 和差值区间会显示 `n/a`；共同市场少于 20 个时仍应视为探索性结果，不能据此作盈利能力或延迟效应稳定性的结论。

## 数据完整性与样本纳入

回测命令会在收益表后输出 eligibility funnel。它以每个“已结算市场 × 参考源 × cutoff”为一个候选机会，并互斥地记录最终纳入或首个排除原因：

- `missing_open`：开盘附近没有相应参考源的数据；
- `missing_cutoff`：cutoff 前 5 秒内没有参考价；
- `missing_book`：延迟后的目标执行时刻起 2 秒内没有所选方向盘口；
- `no_fill`：盘口存在，但没有任何可模拟成交的有效 ask；
- `eligible`：进入收益与置信区间统计；
- `partial_fills`：已纳入交易中未用完目标 stake 的数量，不是额外排除项。

报告另给出 `eligible_rate = eligible / candidates`，便于跨参考源和 cutoff 比较最终进入统计的候选比例；零候选时显示 `n/a`，不会把尚无观察误报为 0% 纳入率。每行满足 `candidates = eligible + 四类排除数`。尚未结算的市场不会进入候选数，因为其 PnL 无法定义。

`partial_rate = partial_fills / eligible` 衡量已进入收益统计的模拟交易中，因可用 ask 深度不足而未完全使用目标 stake 的比例。零 eligible 时显示 `n/a`，不会伪造为 0%。该比例依赖预先指定的 stake、cutoff、延迟与 2 秒盘口等待窗口；它描述当前执行假设下的深度约束，不代表真实订单的成交概率，也不包含排队位置或市场冲击。

`mean_stake_use` 是所有 eligible 模拟交易的平均 `(成交名义成本 + taker fee) / 目标 stake`，用于区分接近全额成交与严重深度不足；全额成交在浮点容差内约为 100%，零 eligible 时为 `n/a`。它与部分成交率必须联合解释：相同部分成交率可能对应完全不同的资金缺口。该指标仍基于快照吃单模型，不估计真实排队、撤单、冲击或成交后盘口恢复。

为避免候选分母悄然忽略未结算记录，漏斗还报告数据库内 `stored` 市场总数及 `resolved_rate = candidates / stored`。同一轮各参考源和 cutoff 的该比例相同，但逐行保留便于导出终端结果后独立解读；零 stored 市场时显示 `n/a`。未结算市场不会被假定为输赢，也不会进入 PnL、ROI 或 bootstrap。

这个漏斗用于暴露数据缺失造成的样本选择风险；结算率只覆盖已经写入数据库的市场，仍无法识别采集器停机期间完全未入库的周期。高结算率或高纳入率都不证明对全部真实市场完整。项目不对缺失样本进行插值，也不会把缺失市场假定为盈利或亏损。

## 数据表

- `markets`：市场、token IDs、起止时间、最终结果。
- `reference_ticks`：官方或代理 TWAP。
- `book_ticks`：每个 outcome 的盘口快照与完整 bids/asks。

下一阶段是在收集至少数百个真实市场后，把信号阈值纳入预先声明的 walk-forward 候选集，并使用固定规则基准、稳定导出、图表与稳健性表形成可复核的研究附录。

