"""MySQL / Redis / 计网 / 操作系统 / 消息队列与系统设计 86 题星级标定与深度补充内容映射表。

归属赛道：
- ``java_backend``（对应 ``top200_java_infra.py`` 中的 86 道数据库、缓存、网络、OS、分布式与高并发系统设计题目）。

数据结构字段说明（``INFRA_DEEP_SPECS`` 字典）：
- 键（``str``）：对应题目的 ``source_ref``（如 ``"curated://mysql-mvcc-readview"``）。
- 值（5 元组 ``tuple[float, int, str, str, str]``）：
  1. ``base_weight`` (float): 校准后的基础重要度权重（1.0 ~ 5.0）。
  2. ``recent_freq`` (int): 校准后的近期面经出现频次。
  3. ``summary`` (str): 一句话核心结论（将重构为四段式答题第一段）。
  4. ``code_or_table`` (str): 协议状态机、InnoDB 结构对照表或高并发架构伪代码。
  5. ``followup_extra`` (str): 线上故障排查、极端一致性边界与大厂连环追问要点。

调用关系：
- 由 ``backend/app/interview/top200_deepening.py`` 合并进 ``DEEP_SPECS_200``，供 ``seed_data.py`` 聚合时执行星级校准与四段式内容重构。
"""

from __future__ import annotations

INFRA_DEEP_SPECS: dict[str, tuple[float, int, str, str, str]] = {
    "curated://mysql-mvcc-readview": (
        5.0, 18,
        "InnoDB 基于 `DB_TRX_ID` 隐藏列 + Undo Log 版本链 + `ReadView` 四原则实现快照读无锁并发隔离；RC 每次快照读新建 ReadView，RR 仅首次快照读复用视图，当前读配合 Next-Key Lock 彻底拦截幻读。",
        """| 隐藏列 / 结构 | 职责与核心规则 |
|---|---|
| `DB_TRX_ID` / `DB_ROLL_PTR` | 最近修改事务 ID 与指向 Undo Log 上一旧版本的回滚指针 |
| `ReadView` 四要素 | `m_ids`(活跃未提交事务集合)、`min_trx_id`、`max_trx_id`(待分配下个ID)、`creator_trx_id` |
| 可见性判定口诀 | `=creator` 可见；`<min_trx_id` 已提交可见；`>=max_trx_id` 后开启不可见；落区间但在 `m_ids` 不可见，否则循链向前翻 |""",
        "- **追问：RR 隔离级别下怎么还会偶尔“产生幻读现象”？** 当同一事务先执行了普通 `SELECT`（读旧快照），随后直接 `UPDATE` 了一行别人刚刚提交插入的记录——`UPDATE` 会把那行的 `DB_TRX_ID` 改写成自己事务 ID，紧接着下一句 `SELECT` 就意外看见这行“幻象数据”了！解决办法：需要严苛防幻读时起始直接用 `SELECT ... FOR UPDATE` 开启当前读加锁。",
    ),
    "curated://mysql-innodb-btree": (
        5.0, 17,
        "InnoDB 采用固定 16KB 节点的高扇出低矮多叉 **B+Tree**（3 层即可支撑千万级行数据仅需 1~3 次磁盘 IO）；非叶子只存键与页指针极大提高单页索引密度，叶子层双向链表原生契合范围扫描。",
        """| 索引结构形态 | 核心特点与回表影响 |
|---|---|
| 聚簇索引 (Clustered) | **主键 B+Tree 叶子页直接完整携带全部整行数据**，按主键顺序聚拢物理存储 |
| 二级索引 (Secondary) | 叶子仅存索引列值 + 主键值；查询所需字段不在其中时必多一次主树**回表** |
| **覆盖索引 & ICP 下推** | 查询字段全在二级索引中可零回表（`Using index`）；索引下推（ICP）在引擎层先过滤后续联合列减少回表次数 |""",
        "- **追问：为什么 MongoDB 默认用 B-Tree、LSM-Tree 常用于 RocksDB/ES，而 MySQL InnoDB 坚守 B+Tree？** 传统 B-Tree 非叶节点也塞 Data 导致树深翻倍；LSM 写入极快但读放大明显需多路合并；B+Tree 是传统关系型 OLTP 领域对**点查、范围 Range、随机更新**最均衡的绝对王者。",
    ),
    "curated://mysql-redo-undo-binlog": (
        4.9, 16,
        "`Redo Log`（物理循环写防断电丢脏页）、`Undo Log`（逻辑反向回滚与 MVCC 历史支撑）、`Binlog`（Server 层逻辑归档与主从复制）；事务提交时依靠 **两阶段提交（2PC）** 绑定 XID 保证主从与崩溃恢复完全一致。",
        """```text
两阶段提交崩溃自愈判定逻辑：
1. Prepare 写 Redo（带 XID）-> 2. 写 Binlog 刷盘 -> 3. Commit 标 Redo 为 Committed
崩溃重启扫描 Redo 处于 Prepare 状态但未 Commit 时：
- 拿着 XID 查 Binlog：若 Binlog 完整存在（说明已经成功持久化可传播从库）-> 强制自动补 Commit！
- 若 Binlog 无该 XID（说明没来得及通知下游）-> 用 Undo 彻底回滚，绝不发生“主库多了数据从库缺失”撕裂！
```""",
        "- **追问：开启双一标准配置下每次提交要多次刷盘，MySQL 怎么扛住高并发写入 QPS？** Rely on **组提交（Group Commit）**：将同一微秒级队列中多个并发事务的 Binlog 与 Redo Log 打包合并仅执行一次磁盘 `fsync()` 系统调用，极大摊薄刷盘耗时。",
    ),
    "curated://mysql-explain-slow-sql": (
        4.8, 15,
        "慢 SQL 治理靠慢查询日志捕捉 -> `EXPLAIN` 诊断索引命中率 -> 消除隐式转换/失效函数 -> 用**游标延迟关联与主键连续区间**解决大偏移深分页扫百万行弃前丢后痛点。",
        """```sql
-- 深分页（LIMIT 1000000, 20）两大标准根治写法：
-- 方案1：延迟关联（覆盖索引扫描极小主键后再回表取 20 行）
SELECT a.* FROM orders a
JOIN (SELECT id FROM orders WHERE status = 1 ORDER BY id DESC LIMIT 1000000, 20) b ON a.id = b.id;
-- 方案2：游标 Seek 翻页（移动端无限下拉最优，彻底 O(log N) 零跳过扫描）
SELECT * FROM orders WHERE status = 1 AND id < :last_seen_id ORDER BY id DESC LIMIT 20;
```""",
        "- **追问：`EXPLAIN` 中看到哪些字段信号必须拉响警报？** `type=ALL`（全表扫描）、`type=index`（全索引扫描）、`Extra=Using filesort`（未能借助索引序被迫内存/磁盘外排）以及 `Extra=Using temporary`（隐式建临时表做 GroupBy/Distinct）。",
    ),
    "curated://mysql-acid-isolation": (
        4.4, 9,
        "ACID 中原子/一致/持久靠 Undo、Redo 与双写缓冲合力达成，**隔离性（I）**由锁机制与 MVCC 共担；SQL 标准四隔离级别在脏读、不可重复读与幻读防护力呈递进取舍，MySQL 默认 **Repeatable Read**。",
        """| 隔离级别 | 脏读 | 不可重复读 | 幻读 | InnoDB 默认支撑手段 |
|---|---|---|---|---|
| Read Uncommitted | 可能 | 可能 | 可能 | 无锁直读最新内存态（生产禁开） |
| **Read Committed (RC)** | 否 | 可能 | 可能 | 每次快照读重建 ReadView；大并发互联网厂常主动降至此级省去间隙锁降低死锁 |
| **Repeatable Read (RR)** | 否 | 否 | 默认快照读否 | 复用事务首次 ReadView + 当前读配合 Next-Key Lock 锁住范围间隙 |
| Serializable | 否 | 否 | 否 | 所有读自动升级共享锁，串行执行几乎无并发度 |""",
        "- **追问：为什么很多大型互联网大厂（如阿里部分核心库）会把 MySQL 从默认 RR 显式改成 RC？** 1) RC 模式下无 Gap Lock 间隙锁与 Next-Key Lock 退化锁范围大幅缩小，极大削减高并发写死锁概率；2) RC 配合 Binlog ROW 模式同样彻底保证主从数据一致！",
    ),
    "curated://mysql-lock-degradation-deadlock": (
        4.1, 7,
        "RR 隔离级当前读基本锁定单元是 **Next-Key Lock（左开右闭记录+间隙）**；遇到**唯一索引等值命中**直接退化为轻量 Record Lock；查询为空则退化为 Gap Lock，精准把控可显著规避并发死锁。",
        """```text
高发加锁死锁陷阱：并发执行先 `SELECT ... FOR UPDATE` 查不存在记录 -> 再试图 `INSERT` 插入该记录！
两事务同时对不存在的主键拿到相互兼容的 Gap Lock（间隙锁之间互不排斥！）-> 随后各自插入意向锁 Insert Intention 互等对方释放 Gap Lock -> 当场瞬间 100% 死锁！
排查必看指令：SHOW ENGINE INNODB STATUS\\G 中的 LATEST DETECTED DEADLOCK 日志块！
```""",
        "- **追问：普通非唯一索引等值查询的加锁范围怎么精确止步？** 从左向右扫描直到遇到**第一个不满足条件记录**才停；该最后不满足记录会退化为只加 Gap Lock（不锁那条无关记录自身）形成安全闭环边界。",
    ),
    "curated://mysql-sql-execution-flow": (
        3.3, 3,
        "MySQL 严分 **Server 层**（连接池 -> 查询缓存[8.0彻底删除] -> 词法解析语法树 -> CBO 优化器选索引 -> 执行器调度引擎接口）与可插拔 **InnoDB 存储引擎层**（内存缓冲池 + 日志锁读写）。",
        """```text
一条 UPDATE 语句完整闭环流转（核心必背）：
执行器调引擎定位行 -> 查是否在 Buffer Pool（缺则从磁盘载入页）
-> 加排他行锁 -> 写旧值入 Undo Log -> 修改 Buffer Pool 内存数据页为脏页
-> 写 Redo Log 并标为 Prepare -> Server 层写 Binlog 并刷盘 -> 引擎提交标 Redo Commit
-> 返回客户端成功（内存脏页由后台线程异步择机刷入磁盘 .ibd 数据文件）。
```""",
        "- **追问：为什么 MySQL 8.0 彻底砍掉了看似很好的自带 Query Cache（查询缓存）？** 因为只要目标表发生任意一行极小写入修改，就会将整张表对应缓存全部粗暴清空失效！在写多高并发架构下命中率极低、锁争用极惨重，缓存职责应全面交由外部 Redis / 本地内存接管。",
    ),
    "curated://mysql-index-design-best": (
        4.0, 7,
        "联合索引坚持“高区分度 + 等值列放左、范围列及排序列慎放右 + 遵循最左前缀原则”，8.0 起补充降序索引消除 `ORDER BY a ASC, b DESC` 引起的回表与 `Using filesort`。",
        """```sql
-- 常见联合索引顺序黄金推演：SELECT * FROM orders WHERE tenant_id = ? AND status = ? ORDER BY create_time DESC LIMIT 20;
-- 建索引 (tenant_id, status, create_time)：前面两列均为等值查询锁定唯一值范围，最后一列 create_time 自然已经完全严格有序，直接倒序读 20 条瞬间零排序返回！
-- 但若变成 status IN (1,2) 或 status > 1 范围，后续 create_time 全局就局部乱序了需再 filesort！
```""",
        "- **追问：长字符串（如邮箱/URL/订单哈希）建索引怕占满 B+Tree 页怎么省空间，且前缀索引有啥代价？** 计算截取前 N 字符区分度接近全字段的比率（`COUNT(DISTINCT LEFT(col,N))/COUNT(*)`）建立前缀索引 `idx(email(10))`；但**前缀索引永远无法支持 `ORDER BY` 排序及覆盖索引免回表**！",
    ),
    "curated://mysql-primary-auto-increment": (
        3.5, 4,
        "InnoDB 聚簇索引要求数据物理按主键大小紧密顺序挂在叶子页；顺序单调递增整数几乎永远只需在最右页尾追加写（Fill Factor 满载几乎零页分裂），而 UUID/随机串写入各处乱插引发狂暴页分裂、碎片化与海量磁盘随机 IO。",
        """| 主键方案 | B+Tree 写入性能与页利用 | 二级索引冗余内存占比 | 分布式唯一适用性 |
|---|---|---|---|
| 自增 `BIGINT` | **最优**（永远顺序尾部追加，紧凑少裂页） | 每条仅附 8B | 单库极佳；跨库迁移主键撞车且易被爬虫枚举单量 |
| 随机 UUID / MD5 串 | **极差**（随机打入中间页频繁分裂移动，Buffer Pool 命中骤降） | 每条附 36B 撑爆二级树 | 极不推荐直接做 InnoDB 主键 |
| **有序雪花 ID / UUIDv7** | **兼具二者所长**（前段含时间戳趋势递增 + 后端防撞） | 8B / 16B | **分布式高并发系统最佳标配！** |""",
        "- **追问：MySQL 8.0 之前用 `SELECT MAX` 算自增锁重启后为啥会“丢失并重复生成用过但已删除的最大 ID”？** 早期 `auto_increment` 最大值仅存内存未持久化；**MySQL 8.0 已将其及时写入 Redo Log 持久化**，彻底解决重启回退撞旧 ID 的历史坑。",
    ),
    "curated://mysql-join-nlj-bka": (
        2.5, 2,
        "JOIN 永远遵循“**小表（过滤结果集更少）驱动大表、被驱动表关联列必建索引**”；无索引会退化为 BNL 内存批嵌套连接或 MySQL 8.0.18+ 极快内存构建散列的 **Hash Join**。",
        """| 关联算法 | 触发条件与内部流程 | 复杂度与性能要点 |
|---|---|---|
| Index Nested-Loop (NLJ) | 被驱动表关联列**有可用索引** | 遍历小驱动表 N 行，每行在被驱动表索引树走 `O(log M)` 精准匹配（最快） |
| Batched Key Access (BKA) | 搭配 MRR 开启 | 先缓存一批驱动表 Key 排序主键后再批量顺序回表，把随机磁盘读转近似顺序 |
| **Hash Join (MySQL 8.0+)** | 关联列无索引等值 Join | 为较小表内存建 Hash 表，大表流式扫一遍 O(1) 探测匹配，完全碾压老旧 BNL 暴力循环 |""",
        "- **追问：`LEFT JOIN` 时明明 `ON` 和 `WHERE` 都能写右表条件，写混了会出现什么后果？** 若把过滤右表条件（如 `AND b.status=1`）写错放到 `WHERE` 会把原本左连接留存出来的左表 `NULL` 右侧行全数抹杀退化成等价 `INNER JOIN`；若把左表限制写进 `ON` 则全量保留了不合规左表行！",
    ),
    "curated://mysql-buffer-pool-changebuffer": (
        3.2, 3,
        "**Buffer Pool** 是 InnoDB 的内存心跳引擎（通常吃掉物理机内存 60%~75%），采用“冷热 5:3 分区 + 1s 停留门禁改进型 LRU”彻底免疫全表扫描冲刷掉真热数据；**Change Buffer** 对无唯一约束的写操作先记入内存写缓冲再懒合并减少随机磁盘写。",
        """```text
为什么传统 LRU 面对全表备份 mysqldump 会瞬间崩溃？因为整张冷表顺扫会立刻把真热点页全都挤出缓存！
InnoDB 改进方案：LRU 链表 5/8 为 Young 热区、3/8 为 Old 冷区；新从磁盘读取页先挂 Old 头部，只有在里面驻留存活超过 innodb_old_blocks_time（默认 1000ms）后再次被真正访问到，才允许晋升 Young 热区！
Change Buffer 适用前提：必须是普通非唯一二级索引（因为唯一索引插入必须读入磁盘检查是否冲突，无法延迟）。
```""",
        "- **追问：全写高频入库且内存充分的大 SSD 服务器，Change Buffer 还能带来多少收益？** 若热点工作集全都在 Buffer Pool 内存里，Change Buffer 收益减小；若是随机索引远大过内存的 HDD 或超大冷库写入归档，能将随机磁盘 IO 降为原来的十分之一。",
    ),
    "curated://mysql-count-star-optimize": (
        3.4, 4,
        "InnoDB 不保留全表精准总行数（事务 MVCC 隔离导致各会话看到行数各异）；速度排序是 `COUNT(*) ≈ COUNT(1) > COUNT(主键id) >> COUNT(普通可空字段)`；千万级精准计数应通过汇总表、Redis 或估算近似化解。",
        """| 用法 | InnoDB 实际执行代价与差别 |
|---|---|
| `COUNT(*)` / `COUNT(1)` | 专门优化：挑占空间最小的非聚簇二级索引树全遍历，**绝不读取全部字段也不判 NULL**，`*` 与 `1` 性能无区别（推荐 `COUNT(*)` SQL 标准） |
| `COUNT(id)` | 取行主键字段回送 Server 层判非 NULL 后计数，略慢于 `*` |
| `COUNT(可空字段)` | 若无覆盖索引可能强制扫整张聚簇索引并每行取出该列验 NULL，最慢 |""",
        "- **追问：后台管理系统列表分页只要显示“共 XX 条”，亿级大表翻页每次做 `COUNT(*)` 超时十几秒怎么办？** 1) 大于千页干脆隐藏精确总数，改为“仅提供上/下一页或超过 10000 显示 `9999+`”；2) 无复杂组合条件的维度计数单独维护计数器表或走 ES / ClickHouse 分析引擎。",
    ),
    "curated://mysql-replication-delay": (
        3.5, 4,
        "主从同步依赖“主库 Binlog Dump 线程 -> 从库 IO 线程拉入 Relay Log -> 从库 SQL 线程重放”；高并发写或大事务会引发严重从库延迟导致“刚更新下单紧接着读从库却提示不存在”的经典业务 Bug。",
        """```text
消除“刚写立刻读不到”核心 6 招（由简入繁）：
1. 关键实时业务强制走主库（如 ShardingSphere HintManager / 读写分离组件读写切主）
2. 写入成功后随请求短暂写一个带 UID 标记存 Redis (TTL 2s)：2s 内同一用户查询路由主库，过后走从库
3. 严禁单条 SQL 批量删改几十万行或大事务（拆小批），开启从库 Parallel Replication（LOGICAL_CLOCK 多线程回放）
4. 对严格数据保活启用 MySQL 半同步复制 Semi-Sync（至少等一台从库写完 RelayLog 落盘才回应主成功）
```""",
        "- **追问：从库 SQL 重放多线程并行复制（MTS）为什么不会把同表同一行顺序乱搞反？** MySQL 5.7+ 基于 `LOGICAL_CLOCK` 对组提交一起进 Binlog 且毫无锁冲突的事务允许从库并行重放，到了 8.0 更演化至基于 Writeset 行级哈希碰撞依赖检查，单线程写多条独立行也能在从库并发回放大幅消除延迟！",
    ),
    "curated://mysql-sharding-strategy": (
        3.1, 3,
        "切勿过早盲目分库分表！单表 500w~2000w（或体积 < 20GB）优先靠**读写分离 + 索引优化 + 归档冷热分离**解决；确定必须分片时首定“极高频核心查询 Sharding Key”，跨库分页/多维度反查借助**基因法、ES 宽表或异构归并表**解决。",
        """| 分库分表典型难点 | 工程工业级解法 |
|---|---|
| 用户按 `user_id` 查但商家按 `merchant_id` 或订单号查？ | **基因法**：生成 `order_id` 时将 `user_id` 后几 bit 编码嵌入尾部，单拿订单号即可定位用户同库！多维筛选统一同步 Canal -> Elasticsearch 查出主键后再按分片回 DB |
| 如何实现跨亿级数据“零停机不停服”平滑扩容迁移？ | 双写阶段（老库同步增量 Canal 追平新库）-> 全量历史数据迁移 -> 异构校对一致 -> 切读灰度 -> 正式切写摘老库 |""",
        "- **追问：2 的次幂分库分表（如 16 库 32 表）未来再扩容为什么要采用“成倍扩容（Double Sizing）”？** 因为原哈希 `% N` 成倍扩至 `2N` 后，原本落入旧库的数据只会“一半原地不动，另一半搬到对应 `i + N` 新库”，免除全局重新打乱雪崩迁移。",
    ),
    "curated://mysql-sync-flush-dirty": (
        2.3, 1,
        "持久化最高安全保障 **“双一设置”**（`innodb_flush_log_at_trx_commit=1` + `sync_binlog=1`），每提交事务均强制 Redo 与 Binlog 刷入物理磁盘彻底不丢数据；非核心日志流水线可酌情调成 2/N 以换取吞吐翻倍。",
        """| 参数组合 | Redo (`trx_commit`) 行为 | Binlog (`sync_binlog`) 行为 | 断电丢数据风险 |
|---|---|---|---|
| **1 + 1（双一，金融/订单必配）** | 每事务同步 `write` + `fsync` 落物理盘 | 每事务立即刷物理盘 | **零丢失**（最多退回未返成功的在途事务） |
| **2 + 100（非核心高并发容忍度）** | 只写到 OS PageCache 缓，后台每秒批量 fsync | 累计满 100 组再同步落盘 | 仅机器**物理掉电/内核宕机**丢约 1s，进程挂了不丢！ |""",
        "- **追问：什么是 Doublewrite Buffer（双写缓冲）？为什么有 Redo Log 了还需要它？** Redo Log 记录的是对页的“物理微增量偏移修改（Page X offset Y add 10）”；万一刷 16KB 整页脏页到磁盘时刚写到一半（如 4KB）断电导致**页写撕裂（Partial Page Write）**，破损页根本无法应用 Redo！Doublewrite 先把整页拷贝写到顺序磁盘区备一份即可完美重筑整页再重演 Redo。",
    ),
    "curated://mysql-varchar-char-utf8mb4": (
        1.4, 0,
        "`CHAR(N)` 定长适合如 MD5/国家码等极少波动短串；`VARCHAR(N)` 变长省空间但带 1~2B 长度头且 `N` 代表字符数；MySQL 中历史 `utf8` 实际仅是残废 3 字节 `utf8mb3` 存不下 Emoji 和生僻汉字，新库务必全线强制 **`utf8mb4`**！",
        """```sql
-- 踩坑警示：VARCHAR(255) 中的 255 指最大字符数（若 utf8mb4 最大耗 255*4 = 1020 Bytes），不是字节！
-- 8000+ 字节大文本列（TEXT / LONGTEXT / 大 VARCHAR）若超页上限（约一半 ~8KB）触发行溢出：
-- InnoDB Dynamic 行格式仅在主行留 20 字节溢出指针，真数据放单独 Overflow Page，查询若无必要别 SELECT * 拖大字段！
```""",
        "- **追问：排序 Sort Buffer 中的 `VARCHAR(500)` 与 `VARCHAR(50)` 虽然里面只存了 5 个字，内存开销一样吗？** 不同！虽然磁盘只按实际字节存 5 个字，但在执行 `ORDER BY` 分配定长 Sort Buffer 内存槽或临时记忆体（Memory Engine）时会直接按定义上限最大宽度分配，故切忌随手盲目乱开 `VARCHAR(5000)`。",
    ),
    "curated://mysql-insert-batch-deadlock": (
        2.1, 1,
        "高并发幂等插入高频写法 `INSERT ... ON DUPLICATE KEY UPDATE`（ODKU）在 RR 隔离下并发冲突唯一索引极易爆发 Gap/S-Lock 升级互斥死锁；`REPLACE INTO` 更会暴力删旧建新改变自增主键并引发从库触发器异常，切忌乱用。",
        """```text
ODKU 并发死锁根因（极高频线上故障）：
多个并发事务几乎同时向同一不存在的唯一键执行 INSERT ... ODKU：
它们先在唯一键空位全部加上相互兼容的间隙锁/插入意向态或发生冲突转申请共享 S 锁 -> 接着共同抢升级成独占排他 X 锁执行 UPDATE -> 互相死等对方手中的 S 锁瞬间全员死锁！
优化缓解：业务侧提前用唯一键先查或加极轻量 Redis 防重锁；批写入先按主键唯一键严格全局排好序再写。
```""",
        "- **追问：`INSERT IGNORE` 和 `INSERT ... ON DUPLICATE KEY UPDATE` 怎么选？** 仅单纯“已有就安静跳过不修改”用 `INSERT IGNORE` 锁冲突更小；若要求“已有则累加/覆盖部分字段”，用 `ODKU` 且只更新必需极少非主键列。",
    ),
    "curated://mysql-connection-pool-hikari": (
        2.5, 2,
        "HikariCP 凭无锁极简自定义 `ConcurrentBag`、淘汰沉重代理的 Javassist 硬编码字节码及定长数组 `FastList` 稳居最快连接池；连接池数**绝非越大越好**——过多连接在数据库端疯狂争夺 CPU 上下文与磁盘句柄反而会让整体吞吐崩跌。",
        """```text
HikariCP 官方权威经典估算公式：Connections = ((core_count * 2) + effective_spindle_count)
解释：现代 SSD 纯并发核心通常单实例仅设为 **10 ~ 50** 左右！比如 16 核高配 DB 给每个微服务实例配 500 连接池等于让 500 个线程同时在 DB 内部抢核切栈和锁竞争，QPS 直接腰斩，应尽量靠少连接快执行维持极高流水利用率！
```""",
        "- **追问：数据库侧长连接空闲 8 小时自动掐掉 `wait_timeout` 会使应用早上首笔请求报 Broken Pipe 吗？** 会！连接池核心配参必须将 `maxLifetime` 设得**比 MySQL 服务端 `wait_timeout` 短至少 30 秒以上**（如 DB 是 8 小时/300秒，池就设 `250s` 或 `30min`），主动优雅退休旧连接防报错。",
    ),
    "curated://mysql-delete-truncate-drop": (
        1.5, 0,
        "三者删除粒度与可逆性天差地别：`DELETE`（DML）逐行记日志最慢但支持条件与事务回滚且不改高水位空洞；`TRUNCATE`（DDL）直接重构释放全页极快且重置自增列；`DROP` 连表结构彻底抹除。线上误删依赖全量物理备份 + Binlog 时间点闪回救命！",
        """| 指令 | 类型 | 是否记 Undo 可回滚 | 释放空间与自增值影响 |
|---|---|---|---|
| `DELETE FROM t WHERE ...` | DML | **可完整回滚** | 不立即释放磁盘空间（留碎片空洞），不重置自增 ID |
| `TRUNCATE TABLE t` | DDL | **不可轻易回滚**（无逐行日志） | 瞬间清空全页释放磁盘空间，**自增计数清零重置** |
| `DROP TABLE t` | DDL | 不可回滚 | 结构/索引/权限连根摧毁 |""",
        "- **追问：线上不小心没加 `WHERE` 执行了全表 `DELETE` 或误删表如何黄金时间救急？** 1) 立刻通知运维切只读禁止继续写入覆写旧页/Binlog 覆盖；2) 立即用开源工具 `binlog2sql` / `my2sql` 基于当时 `ROW` 格式完整 Binlog 自动解析逆转生成 `INSERT` 补偿脚本；如果是 `DROP/TRUNCATE` 则取最近凌晨物理冷备还原临时实例再重放故障前一秒止的 Binlog！",
    ),
    "curated://mysql-subquery-exists-in": (
        1.3, 0,
        "经典铁律：“外表大、子查询表小用 `IN`；外表小、子查询表大用 `EXISTS`（现代 MySQL 8.0 优化器大多会自动半连接 Semi-Join 改写优化）”；去重仅用 `UNION` 开支昂贵，确定无需去重一律用 **`UNION ALL`**；互联网大并发系统一律**禁用数据库物理外键**改在代码与校验层保障。",
        """```text
为什么大型互联网微服务系统绝对禁用外键（Foreign Key）？
1. 性能骤降 + 级联隐式行锁死锁：每次写子表强行跨表去父表加共享 S 锁检查，高并发并发写极容易引发隐蔽跨表死锁链！
2. 阻碍分库分表水平扩展：分布式跨节点多实例 DB 物理上根本不可能建跨机跨库外键。
```""",
        "- **追问：SQL 中写 `WHERE id NOT IN (1, 2, NULL)` 为什么会一条数据都查不出来？** `NOT IN` 遇上结果列表包含 `NULL` 值时会得出逻辑 `UNKNOWN`（既非 True 亦非 False），全盘过滤为 0 行！改用 `NOT EXISTS` 或先 `IS NOT NULL` 兜底绝不踩坑。",
    ),
    "curated://redis-redlock-watchdog": (
        5.0, 18,
        "Redisson 利用 Hash 结构 + Lua 原子加锁解锁，未指定过期时间时默认设 30s TTL 并启用背景 **WatchDog 看门狗每 `10s (1/3 leaseTime)`** 校验仍持有即自动续期；面对主从异步丢锁，高可用靠 `Fencing Token` 业务幂等兜底，严苛强一致切 CP（Etcd / ZK）。",
        """```lua
-- Redisson 加锁核心 Lua 语义（原子检查可重入+设 TTL）：
if (redis.call('exists', KEYS[1]) == 0) or (redis.call('hexists', KEYS[1], ARGV[2]) == 1) then
    redis.call('hincrby', KEYS[1], ARGV[2], 1);
    redis.call('pexpire', KEYS[1], ARGV[1]);
    return nil;
end;
return redis.call('pttl', KEYS[1]);
```""",
        "- **追问：如果拿锁成功后自己加了一手显式参数 `lock.lock(10, TimeUnit.SECONDS)` 还会触发 WatchDog 自动续期吗？** **不会！** 只有调用无参 `lock.lock()` 或 `tryLock(waitTime, -1, unit)` 且内部自动采用默认 `-1 (30s)` 时 WatchDog 才会接管续期；一旦你自己指明了确定到期时间，到点就准时强制释放防止死锁。",
    ),
    "curated://redis-cache-avalanche-consistency": (
        5.0, 18,
        "穿透靠不存在兜底空值与布隆过滤器；击穿靠逻辑永不过期或热点分布式互斥重建锁；雪崩靠 TTL 加随机抖动与高可用多级限流；DB 与缓存双写一致主流采用 **先更新 DB 再删缓存（Cache-Aside）** 配合 Canal 订阅 Binlog 异步补偿删缓存。",
        """| 高并发危机 | 诱发原因 | 工业标准拦截组合 |
|---|---|---|
| 缓存穿透 | 大量伪造绝不存在的恶意 ID（如 `-999`） | 接口层参数合规阻截 + 缓存空占位短过期对象 + **前置 BloomFilter** |
| 缓存击穿 | 单个极热点爆款 Key 恰巧到期瞬间千万并发砸向 DB | **互斥锁只放 1 线程重建** 或 **物理永不过期 + 逻辑 expire 字段异步后台刷新** |
| 缓存雪崩 | 大批量 Key 同刻统一失效或整个 Redis 集群宕机 | 基础 TTL + `Random(1~300s)` 打散；集群高可用 Sentinel/Cluster + 本地 Caffeine 多级缓存兜底限流 |""",
        "- **追问：为什么主流推荐“更新 DB 后删除缓存”而不是“更新 DB 后更新缓存”？** 1) 并发写时两次写操作交错到达更容易让脏旧值长期留驻缓存；2) 很多场景写频次高但冷数据没人马上读（Lazy Loading 删掉更省无谓序列化计算和无效缓存空间占满）。",
    ),
    "curated://redis-persistence-eviction": (
        4.7, 13,
        "Redis 生产推荐开启 **4.0+ RDB+AOF 混合持久化**（重写时先瞬间写入紧凑 RDB 二进制快照 + 尾部仅追增近期增量 AOF 命令流），实现既不丢 1 秒级数据又具备秒级疾速冷启动恢复；内存逼近上限时业务缓存一律配 **`allkeys-lru` / `allkeys-lfu`**。",
        """| 维度 | RDB 内存快照 | AOF 操作日志 | 混合持久化 (aof-use-rdb-preamble yes) |
|---|---|---|---|
| 恢复速率 | 极快（直接解析二进制进内存） | 较慢（逐行重放历史命令） | **兼得二者之极快冷启** |
| 丢数据上限 | 分钟级丢失风险 | `everysec` 最多只丢 **1秒** | 最多丢 1 秒 |
| 注意痛点 | `bgsave` fork 瞬间大实例内存页拷贝极耗耗时引起毫秒~秒抖动 | 历史命令体积庞大需定期 `bgrewriteaof` 瘦身 | **现代 Redis 默认首选开启形态** |""",
        "- **追问：若把带有重要全局分布式锁或队列的 Redis 实例也随手设为 `allkeys-lru` 淘汰策略会有什么灾难？** 内存打满后 Redis 会直接把未过期的正常分布式锁或核心状态 Key 也误淘汰清理掉！所以持久核心状态与普通业务缓存一定要物理分实例部署：缓存可 `allkeys-lru`，关键配置/锁必须设 `noeviction`（宁可写报错也不偷偷删 key）！",
    ),
    "curated://redis-bigkey-hotkey": (
        4.5, 10,
        "单 String > 10KB 或集合元素 > 5000 即需警觉 BigKey——在单线程模型中一次 `DEL/HGETALL` 就可堵死全部连接引发网卡打满雪崩！清理必须 `UNLINK` 异步后台或用 `HSCAN/SSCAN` 渐进分批拆删；HotKey 靠本地 L1 缓存拦截+拆分前缀分片承接。",
        """```bash
# 线上严禁使用 KEYS * 和阻塞式 DEL 删除超大列表/Hash！正确姿势：
redis-cli --bigkeys -i 0.1         # 加 0.1s 间隔限速扫描发现前几大 BigKey
UNLINK huge_list_key               # O(1) 立即摘除指针，真内存清理甩给后台 BIO 异步线程释放
# HotKey 打爆单分片解决：本地 Caffeine 多级热缓存拦截 90% 流量 + 对超大 Key 拆后缀分片如 hotkey_1..N 分散打进多个 Cluster 槽
```""",
        "- **追问：如果发现一个包含 50 万个成员的超大 Hash/ZSet 不仅想删还必须用 Redis 清理，怎么在不卡慢前提下腾空？** 对这种庞然大物即便是 `UNLINK` 内核回收有时也不如分批次温柔：写个脚本循环用 `HSCAN ... COUNT 500` 或 `ZREMRANGEBYRANK key 0 499` 每次带 10ms `sleep` 渐进删光再删外壳。",
    ),
    "curated://redis-data-structures-zset": (
        4.1, 7,
        "Redis 高性能源于每种对外数据结构依据元素体积动态切换最优底层实现：SDS（预分配杜绝缓冲区溢出/二进制安全）、**`listpack`**（7.0 彻底取代产生连锁更新痛点的 `ziplist`）以及集 O(1) 查询与 O(log N) 有序排名于一体的 **`Dict + SkipList` 跳表组合**。",
        """| 对外类型 | 底层精细编码转换与核心原理 | 高频业务应用 |
|---|---|---|
| String | `int` (整型)、`embstr` (<=44B 连续一次性分配)、`raw` (>44B SDS) | 分布式锁、计数器、Json 对象缓存 |
| ZSet | 小规模用 `listpack`；元素增多转 **`dict`（O(1) 查成员分） + `zskiplist` 跳表（O(logN) 区间排）** | 实时游戏/直播 TopK 排行榜、ZSet 延时调度队列 |
| Hash / List | 动态切换 `listpack` / `hashtable` / `quicklist` | 购物车模型、局部对象字段细粒度读写 |""",
        "- **追问：为什么 ZSet 宁可用“跳表 + 哈希表”，不用并发读写性能也极好的红黑树或 B+Tree？** 1) 跳表做**区间范围查找 `ZRANGE`** 直接沿底层前驱链表顺序遍历极其轻巧直观；2) 插入删除只调整局部几层指针，代码维护比红黑树复杂旋转和 B+Tree 页分裂简单得多；3) 内存局部控制按随机层高可控平均 O(log N)。",
    ),
    "curated://redis-cluster-slots-gossip": (
        4.3, 8,
        "高可用靠主从异步全量(RDB)/增量(`repl_backlog_buffer` 环形偏移)复制 + **Sentinel 哨兵 Raft 选主故障转移**；海量水平扩展靠 **Redis Cluster 无中心 16384 Hash Slots 分片**与 Gossip 协议互推元数据，用 `{hashTag}` 绑定共键防跨槽报错。",
        """```text
为什么 Redis Cluster 槽位总数定在 16384 (2^14) 而不是更大（如 65535）？
Gossip 心跳包每次全量带一张所有槽位的 Bitmap 归属表：
16384 bits = 2KB，极其轻量省带宽；若设 65536 则每次心跳带 8KB，且一般集群节点不超 1000 个（多了 Gossip 通信灾难），16384 分配极充分（每个主节点均摊几百上千个槽极灵活）！
跨槽操作避坑：Lua 脚本和 MGET/事务批操作涉及的所有 Key 必须带一致的 HashTag（如 user:{1001}:info 与 user:{1001}:order 确保算 CRC16 落在同节点）。
```""",
        "- **追问：主从复制期间如果网络抖动闪断了 5 秒，重连后会全量推大 RDB 重建拖垮主库吗？** 只要主节点内存中那个环形 `repl_backlog_buffer` 还没有把断线期间新增修改覆写掉，从库拿着 `runid + offset` 发 `PSYNC` 就能直接做超轻量增量同步！线上建议根据写流量把 `repl-backlog-size` 适当调大（如 256MB+）防频繁全量抖动。",
    ),
    "curated://redis-expire-deletion": (
        3.2, 3,
        "Redis 采用**惰性删除（读取检查过期才删，省 CPU）+ 定期随机抽样淘汰（每秒 10 次随机抽查 20 个，过期比例 >25% 循环并设 25ms 时间硬上限，防止跑死主线程）**；从节点严格等待主库广播 `DEL` 命令防双库不一致。",
        """```text
注意冷门巨坑：如果大量过期 Key 从未被访问过，定期随机抽取又长期只撞到极少部分怎么办？
它们将逐渐吃光可用内存，直到触碰 maxmemory 触发 Redis 内存淘汰策略（如 volatile-lru / allkeys-lru）兜底统一强制清理释放空间！
```""",
        "- **追问：既然 Redis 4.0 起了 `lazyfree` 支持异步删除，AOF/RDB 重启加载时怎么处理过期数据的？** 生成 RDB 与载入 RDB 会直接忽略已过期键；写入 AOF 时过期删除会在真正触发淘汰瞬间追加一条真实 `DEL` 命令；主库加载全量会直接过滤超时 Key，从库则照单全收等待主库后续同步发 `DEL`。",
    ),
    "curated://redis-geo-hyperloglog-bitmap": (
        2.5, 2,
        "高并发省内存三大神技：**Bitmap** 仅用 1 bit 存状态使 1 亿用户连续全年签到仅耗约 12MB/天；**HyperLogLog** 借助概率调和基数算法用**恒定 12KB** 以 0.81% 误差统计上亿网页独立 UV；GEO 基于 ZSet + Geohash 解决附近的人。",
        """| 业务诉求 | 选型数据结构 | 极端资源消耗指标 |
|---|---|---|
| 日签状态、活跃用户多天交集统计 | `Bitmap` (`SETBIT/BITOP/BITCOUNT`) | **1 亿日活仅占 12.5MB**（普通 Set 需数 GB） |
| 首页海量亿级 UV 去重粗算 | `HyperLogLog` (`PFADD/PFCOUNT`) | **单键封顶仅 12KB**（极度惊人压缩率！） |
| 附近 3KM 商家/司机距离排序 | `GEO` (`GEOADD/GEORADIUS` 底层ZSet) | 52位 Geohash 编码转 `double score`，天然支援范围排序 |""",
        "- **追问：使用 Bitmap 如果要统计用户 ID 极其离散稀疏的几个大数（如 UID 0 和 900000000）会很浪费吗？** 会！如果你只给 UID=9亿 `SETBIT` 了一位，前面空洞照样给你划走上百 MB 连续字节！解决：利用映射压缩为递增内部 ID，或业务分桶 `bit:prefix:offset`、或者改用 RoaringBitmap 稀疏位图压缩。",
    ),
    "curated://redis-lua-pipeline": (
        3.3, 3,
        "Pipeline 把 N 次网络 RTT 往返打包批发但不保证中间插队与原子；**Lua 脚本在单线程中以全过程不可打断原子执行**（严防死循环卡死）；`MULTI/EXEC` 事务不保证隔离回滚——中间某句运行时报错（如对 String `INCR`）其余指令照常生效提交！",
        """| 机制 | 网络 RTT 消减 | 原子并发隔离性 | 支持回滚吗？ |
|---|---|---|---|
| Pipeline 管道 | **极大减少 RTT**（一次打包发送成百请求） | 不保证（中间夹杂他人并发命令） | 否 |
| Lua Script | 单次发送整段多逻辑判断+更改脚本 | **严格强原子全隔离执行**（推荐限流/扣库存） | 不回滚（靠脚本逻辑预先判断全放行或全退出） |
| `MULTI / EXEC` | 打包发队 | `EXEC` 连续原子挨个执行（可配合 `WATCH` 乐观锁） | **不支持部分运行时报错回滚** |""",
        "- **追问：Pipeline 一口气塞一百万条命令打包发给 Redis Server 会出什么问题？** 会直接撑爆服务端对应客户端输出/输入缓冲区内存引发 OOM 或触发断开连接，且阻塞大量网卡帧；标准工程单批控制 **500 ~ 2000 条** 分批压入即可吃满 95% 网络优化红利！",
    ),
    "curated://redis-bloom-filter": (
        3.2, 3,
        "布隆过滤器以极小二进制 Bit 数组 + K 个独立哈希构成：**说不存在则 100% 绝对不存在，说可能存在有微小可控误判率**；由于位交叉共享原则不支持安全直删，动态变删场景可用计数版 Counting Bloom 或布谷鸟过滤器 Cuckoo Filter，亦或定时全量双缓冲重建。",
        """```text
布隆过滤器精准配置参数公式参考（如 Google Guava / Redisson RBloomFilter）：
传入预期总量 n（如 1000 万）与允许误判率 fpp（如 0.01 即 1%）：
底层自动计算出最优 bit 数组长度 m ≈ 9.6 千万位（仅约 11.4MB 内存！）与最佳独立 Hash 函数数 k ≈ 7 个！
注意误删灾难：两个不同字符串可能恰好置亮同一位 bit，直接清 0 会连累误判本来真实存在的合法 Key 变成“假不存在”！
```""",
        "- **追问：如果业务数据频繁硬删除而且不想多占 4 倍内存建 Counting Bloom，有什么更优雅实践？** 如果能确保只做逻辑软删，原 key 可保持存在；若必须彻底定期剔除老旧海量已过期历史数据，常用夜间低峰期新建一个全量新过滤器异步 Warmup 后在网关或 Redis 原子切路由替换旧版。",
    ),
    "curated://redis-cache-breakdown-caffeine": (
        3.3, 3,
        "“本地应用内存 `Caffeine` (L1 亚微秒零网络) + 分布式 `Redis` (L2 共享兜底)”架构可防御极热大流量击穿瓶颈；Caffeine 凭借融合频度计数草图与窗口感知的 **W-TinyLFU** 算法达成近似完美淘汰命中率；双层缓存更新需利用 Redis Pub/Sub / MQ 广播各节点主动失效剔除防脏差。",
        """| 组件层次 | 响应延迟与瓶颈 | 核心淘汰算法与要点 |
|---|---|---|
| L1 Caffeine (JVM 堆内) | 纳秒~微秒级（零网络 IO，但单节点容量受限需设 `maximumSize`防 OOM） | **W-TinyLFU**（Window + 4-bit CountMin Sketch 频率准入拦截偶发突发冷流量冲垮真热缓存） |
| L2 Redis Cluster | 亚毫秒级网络 RTT | 跨百台无状态服务集群提供共享状态一致托底 |""",
        "- **追问：用了本地 L1 缓存怎么处理 A 机器刚更新数据库但 B/C 机器堆内存里还存着老旧本地缓存？** 数据库写完删掉 Redis L2 后紧接着发送一条全局广播（Redis Pub/Sub 或 MQ 广播消费模式）通知集群全节点调 `caffeineCache.invalidate(key)`；再配一个极其短的本地兜底主动到期兜底策略（如 `expireAfterWrite(10s)`），即便网络偶发丢一条 Pub/Sub 最多脏 10 秒！",
    ),
    "curated://redis-split-brain": (
        2.4, 1,
        "网络分区下旧 Master 未死且认为自己仍是主库继续接受老连接写操作，同时 Sentinel 另选出了新 Master 造成“双主脑裂”；恢复后旧主被强制降从并全量覆盖同步，导致分区期间成功写给旧主的成千笔单据瞬间彻底神秘丢失！",
        """```ini
# redis.conf 核心双配置防脑裂失血止损（牺牲部分写可用性保住核心数据！）：
min-replicas-to-write 1    # 主节点发现连着的健康从库不足 1 个时，立即拒绝写入直接报错！
min-replicas-max-lag 10    # 从库与主库最近通信复制延迟超过 10 秒就算失联不达标！
```""",
        "- **追问：配置这两个严格参数后如果真的出现唯一从库网络断了怎么办？** 此时孤岛上的旧 Master 最多放行 `min-replicas-max-lag`（10秒）窗口流量，10 秒一到立刻全面切只读报错拦截拒绝写，彻底杜绝了长时间脑裂丢掉海量脏数据的毁灭性后果（这叫向 CP 轻微倾斜的保命策略）。",
    ),
    "curated://redis-threading-6-7": (
        3.1, 3,
        "Redis 6.0 起并非多线程执行业务命令！瓶颈早年从不是内存算力而是百万连接**网络字节流收发与协议解析序列化的 CPU**——于是网络 IO 读取及回写切交多组 **IO Threads** 并行分摊，而内存操作命令执行依然坚守**单线程原子执行**避免锁竞争。",
        """```ini
# Redis 6/7 开启多线程网络 IO 需显式打开（建议仅在超 4 核机器且观察单线程网卡解析接近瓶颈再开）：
io-threads 4           # 一般配低于核数上限（如 8 核配 4~6），包含主线程共同分担 Socket 读写解析
io-threads-do-reads yes # 6.0 默认只开写回多线程，需同步打开多路读解析并行
```""",
        "- **追问：既然 Redis 7 都多线程 IO 了，为什么它依然绝不敢把命令执行本身也改成多线程？** 一旦执行并发读改同一条 Hash/ZSet/List，必须对每个数据结构内部全盘加复杂细粒度互斥锁甚至并发死锁防范，彻底毁灭原生简洁优雅的高吞吐以及 Lua/单命令天然无条件原子优势！",
    ),
    "curated://redis-resp-hash-rehash": (
        2.2, 1,
        "当负载因子（元素数/桶大小）逼近扩容条件，Redis 靠**双哈希表 `ht[0]` 与 `ht[1]` 渐进式 Rehash**：绝不同时阻塞移动上千万槽点，而是将搬迁压力拆成碎片摊平在后续**每一次增删改查业务访问附带迁移 1 个桶**和后台时钟任务里，顺滑过渡零停顿。",
        """```text
渐进式 Rehash 期间读写路由精确法则（核心必考）：
- 读/删/改：先查老表 ht[0]，找不到则必定再找新表 ht[1]
- 全新插入（Insert）：**一律直接强制写入新表 ht[1]**，保证 ht[0] 的规模严格单调只减不增，早晚清空归零彻底释放并切指针结束切换！
注意：若后台正在 bgsave / bgrewriteaof 执行 fork 持久化，为了保护操作系统的写时复制（COW）避免大量页膨胀，普通扩容阈值从 1 暂提升到 5 延迟触发。
```""",
        "- **追问：Redis RESP 协议为什么能这么简单快？** 纯可读换行分隔文本协议（`+OK\r\n`, `$3\r\nfoo\r\n`），不需要繁重 Protobuf 二进制拆装但有明确长度头定位无需复杂转义边界扫描，客户端和抓包调试极其友好迅速。",
    ),
    "curated://redis-memory-defrag": (
        1.5, 0,
        "由于大量变长数据覆盖修改以及 jemalloc 内存分配器固定阶梯页对齐机制，实际物理进程占用可能远大于真正有效数据体积；用 `INFO memory` 查 **`mem_fragmentation_ratio` (>1.5 警报碎片严重，<1.0 警报正在发生剧烈磁盘 Swap!)** 诊断清理。",
        """```ini
# 运行状态查碎片率：used_memory_rss / used_memory
# 碎片重整建议：Redis 4.0+ 支持在线自动渐进整理（不影响并发延迟微低）
activedefrag yes
active-defrag-ignore-bytes 100mb
active-defrag-threshold-lower 10   # 碎片超 10% 才起线程低调度扫搬内存块
```""",
        "- **追问：线上突然看到 `mem_fragmentation_ratio` 变成惊悚的 `0.72` 是不是说明内存被黑优化得很牛？** 恰恰相反这是重大危险故障前兆！说明操作系统的物理真实内存根本装不下 `used_memory` 而被迫把 Redis 内存页甩到巨慢无比的磁盘 **Swap 分区**里去了，紧接着接口耗时将全面飙升几十倍！",
    ),
    "curated://redis-distributed-rate-limit": (
        3.2, 3,
        "基于 Redis + Lua 脚本把“查状态 + 计算扣减 + 更新记录”打包进原子操作实现集群统一流控：精准防突刺推荐基于 ZSet 毫秒时间戳窗口移除旧记录 (`ZREMRANGEBYSCORE`) 并计数，超高并发极简极省内存首选 Lua 版令牌桶算法。",
        """```lua
-- 高并发轻量 Lua 滑动窗口限流核心（单 Key = 限流对象）：
local key = KEYS[1]
local now, window, limit = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
redis.call('zremrangebyscore', key, 0, now - window)
if redis.call('zcard', key) >= limit then return 0 end
redis.call('zadd', key, now, now .. ':' .. ARGV[4]) -- ARGV[4]=uuid防同一毫秒内覆盖
redis.call('pexpire', key, window)
return 1
```""",
        "- **追问：ZSet 滑动窗口如果要做全站“每分钟放行 100 万次”大接口限流会有何致命灾祸？** 意味着单个 ZSet Key 要塞进去上百万个成员并每毫秒都在扫描删除，直接造出一个超大 BigKey 打死对应单个分片！海量流控应改为令牌桶（只需存 2 个极小整型数字！）或切片多级分桶计数器+边缘本地提前匀配。",
    ),
    "curated://redis-delay-queue-compare": (
        2.3, 1,
        "基于 Redis 延时任务必须采用 **ZSet 有序集合**（`score = 到期时间戳` + 后台协程配合 Lua 原子取数删除投递）或 Stream / Redisson `RDelayedQueue`；严禁使用“Redis 键空间过期通知（Keyspace Notifications）”充当业务延时触发器！",
        """| 方案 | 可靠性与持久性 | 踩坑评估与工程选用结论 |
|---|---|---|
| **ZSet + Lua 轮询** | 高（全量有记录在 ZSet，消费失败可不立即删或重新打入退避分值） | **推荐轻量中小规模**：唯一注意多节点同时扫 ZSet 必须在一个 Lua 原子里完成“查+删”防重复消费 |
| 键过期事件 Pub/Sub | **极不可靠！绝对禁用正经业务** | Pub/Sub 无持久化——消费者重启或网络闪断丢事件绝不补发！而且 Redis 惰性过期特性可能导致到期后过几分钟没人访问才迟迟发通知！ |""",
        "- **追问：若延时关闭订单量高达亿级，靠单台死磕扫一个 ZSet Key 扛不住咋办？** 对目标 ZSet 按订单号哈希尾数（或按分钟片划分）拆分成 32/64 个独立分片 ZSet 并把节点部署交由 RocketMQ 原生延时消息或时间轮（如 HashedWheelTimer）承接亿级调度！",
    ),
    "curated://redis-sentinel-vs-cluster": (
        2.5, 2,
        "Sentinel 哨兵核心解了高可用自动切换，但全库数据仍卡在单台 Master 物理内存瓶颈；当单库逼近 >16GB~20GB、写入超 8w QPS 或需要彻底摆脱 RDB Fork 抖动风险时必须切到多主分片的 **Redis Cluster**。",
        """| 维度 | 主从 + Sentinel 哨兵 | Redis Cluster 分片集群 |
|---|---|---|
| 内存容量与写并发上限 | 受限单台主节点内存 (建议 <=20GB) | **横向多主分片水平线性扩容**（16384 槽均摊） |
| 复杂多 Key / 跨槽操作 | 完美无障碍直接运行 Lua/事务/MGET | 跨槽 Key 不在一个主上会抛 `CROSSSLOT` 错误，须统一配 `{HashTag}` |
| 运维复杂与成本 | 最小架构 1 主 1 从 + 3 哨兵 | 至少需 3 主 3 从起跳 |""",
        "- **追问：使用 Redis Cluster 客户端时突然遇到槽位正在节点间迁移（Rebalance），请求报 `ASK` / `MOVED` 是怎么运作的？** `MOVED` 表示该槽已正式迁移去别机，客户端更新本地槽路由缓存并重发；`ASK` 表示正在进行迁移过渡态，客户端只拿本次临时向目标节点发一个前置 `ASKING` 指令后执行操作，不改长期槽位图。",
    ),
    "curated://net-tcp-timewait": (
        4.6, 12,
        "TCP 三次握手对齐双方初始序列号（ISN）与接收窗口并拦截历史延迟失效重复建连 SYN；四次挥手因全双工需要单独关双向流，主动关闭一方需维持 **2MSL 的 `TIME_WAIT`** 防最终 ACK 丢包重传并净化迷途旧数据包。",
        """```bash
# 当高并发反向代理/短连接爬虫服务端堆满万级 TIME_WAIT 耗尽可用本地端口范围时：
ss -tan | awk '{print $1}' | sort | uniq -c     # 诊断各态连接数（优先用 ss 远快于 netstat）
# sysctl /etc/sysctl.conf 调优三件套：
net.ipv4.ip_local_port_range = 1024 65535       # 扩充可用随机出站端口量到 6.4w
net.ipv4.tcp_tw_reuse = 1                       # 允许出站 Client 复用安全处于 TIME_WAIT 的连接（需配时间戳开启）
# 警告：绝对不要在 NAT 环境下暴力开启早年已从内核彻底废弃的 tcp_tw_recycle！
# 架构治本：全链路引入长连接连接池复用（Nginx upstream keepalive / OkHttp/HC5 Pool）！
```""",
        "- **追问：为什么服务器抓包看到大量僵死处于 `CLOSE_WAIT` 状态的连接而不是 `TIME_WAIT`？** `CLOSE_WAIT` 代表**对方已发 FIN 要求断线但我方应用程序写得有 Bug 忘记调用 `socket.close()`**！（比如忘记释放 HTTP Client Response 流或连接泄漏），与内核网络调优无关，必立刻查业务源码 leak！",
    ),
    "curated://net-http2-http3-quic": (
        4.1, 7,
        "HTTP/1.1 面临并发连接上限及同一链路请求应答必须严丝合缝排队造成的“应用层队头阻塞”；HTTP/2 凭借**二进制帧与 StreamID 多路复用 + HPACK 头部压缩**消灭应用层阻塞；但底层共一条 TCP 遇一个物理丢包全链路冻住——**HTTP/3 基于 UDP + QUIC** 把各 Stream 彻底隔离消除传输层队头阻塞并将握手加速至 0-RTT/1-RTT！",
        """| 协议世代 | 传输层协议 | 队头阻塞问题消除情况 | 握手耗时与迁移能力 |
|---|---|---|---|
| HTTP/1.1 | TCP | 应用与传输双堵塞（浏览器强开 6 条并发连接硬顶） | 每次握手 1.5~3 RTT |
| HTTP/2 | TCP | 消除应用层阻塞；**仍受单 TCP 内核丢包队头拖垮全部并发 Stream！** | 多路复用共享一连 + 头部压缩 |
| **HTTP/3 (QUIC)** | **UDP + 内嵌 TLS 1.3** | **彻底根除应用与传输层队头阻塞**（各 Stream 丢包独立重传） | 1-RTT/0-RTT 极速建连 + Connection ID 支持 WiFi/5G 无感知不断线迁移！ |""",
        "- **追问：既然 QUIC 基于 UDP 实现全套传输控制性能这么无敌，为什么许多内网老企业网关依然不敢开放 HTTP/3？** 1) 众多企业级传统物理防火墙、运营商路由将大流量 UDP 视作 DDoS 泛洪强行限速或丢弃（QoS 极差）；2) UDP 在操作系统内核中缺乏像 TCP 那样深度几十年锤炼的多核网卡硬件卸载优化，纯用户态处理极高频加解密对单核 CPU 占用依然较明显（正靠 GSO/XDP 追赶）。",
    ),
    "curated://net-url-to-browser": (
        4.4, 9,
        "面试官最喜欢的系统综合考题：完整串行链路经过“浏览器解析 URL & 本地 HSTS 拦截 -> 多级 DNS 递归迭代查询得 IP -> TCP 三次握手 & TLS 安全协商 -> 发送 HTTP 请求及网关路由后端处理 -> 响应流解析构建 DOM + CSSOM -> 合成 Render 树 Layout 排版 Paint 绘屏 -> 优雅四次挥手”。",
        """```text
高分串联回答 6 大阶段关键细节锚点：
1. 地址栏 -> 校验 Cache/强缓存 (Cache-Control max-age) -> 若无缓存命中进入 DNS 查询。
2. DNS（本地 Host -> 路由器/ISP 递归 -> 根/顶级/权威域名迭代返回，支持 HTTPDNS 防劫持）。
3. TCP 三次握手（SYN/SYN-ACK/ACK） + HTTPS TLS1.2/1.3 握手验 CA 证书链并商定对称会话秘钥。
4. 后端穿透链路：Nginx 反向代理负载均衡 -> Spring Gateway 鉴权 -> Service+Redis/MySQL 读写返回压缩字节流。
5. 浏览器渲染流水：HTML 解析器造 DOM 树，CSS 构造 CSSOM（注意 JS 下载默认阻塞 DOM 解析除非带 defer/async），合成 Render Tree -> Layout 计算几何坐标 -> Paint / GPU 栅格化复合上屏。
```""",
        "- **追问：如果返回 HTML 里写了一个 `<script>` 标签没有加任何属性，为什么会让首屏空白卡顿甚至阻塞 DOM 渲染？** 浏览器碰到常规外部 JS 必须立刻暂停 DOM 构建等待下载并执行完成该 JS（因为 JS 极可能调 `document.write()` 或读写样式改变树）；工程优化一般置底或添 **`defer`（异步并发拉取且确保 HTML 建完后按顺序运行）**或 **`async`**！",
    ),
    "curated://net-https-tls-handshake": (
        4.0, 7,
        "HTTPS 核心靠“非对称加密安全交换密钥/签名验真身 + 对称加密（AES-GCM）极高速加密真实通信正文”混用解决互信与效率难题；证书防伪由受信任操作系统根 CA 公钥逐级验证数字签名保护。",
        """```text
现代推荐 TLS 1.2/1.3 ECDHE（支持前向保密 PFS）精简交互步数：
1. Client Hello: 发送支持加密套件列表 + 客户端随机数 Random_C + 客户端临时椭圆曲线公钥参数。
2. Server Hello: 回发选定套件 + 服务端随机数 Random_S + 携带 CA 签名的公钥证书 + 临时椭圆曲线公钥签名。
3. 双方利用 ECDHE 各自独立在内存直接推导计算出一致的高强度临时对称会话密钥，校验 Finished 加密消息进入安全传输！
关键概念（前向保密 PFS）：就算多年后服务器 CA 私钥不小心泄漏被黑客拿到过去拦截的所有历史抓包密文，依然彻底无法逆推破解那次临时动态 ECDHE 会话密钥！
```""",
        "- **追问：TLS 1.3 相比 1.2 在速度上实现了什么飞跃？** 直接彻底砍掉了过时不安全的 RSA 密钥交换及冗长来回交互，把全量首次完整安全握手压缩为仅需 **1-RTT**（往返一次即可加密推发正式 HTTP 请求），配合历史缓存 Session Ticket 甚至做到直发请求 **0-RTT**！",
    ),
    "curated://net-tcp-reliable-congestion": (
        3.5, 4,
        "TCP 在不可靠 IP 层之上靠 **序列号+确认 ACK+超时/三次冗余快速重传+校验和+滑动窗口流控**保障可靠有序交付；并在网络感知未知容量时运行“慢启动指数翻倍探底 -> 拥塞避免线性爬坡 -> 遇 3 次冗余 ACK 实施**快速重传与快速恢复**仅折半降速而非直接清零”护航全局网不崩。",
        """| 控制策略 | 约束维度 | 目标与触发方式 |
|---|---|---|
| 流量控制 (Flow Control) | 端对端（防发太快撑爆对端进程缓冲区） | **接收方不断在 ACK 报文 `rwnd` 通告自己剩余接收窗口大小**，发方按 `min(rwnd, cwnd)` 控速 |
| 拥塞控制 (Congestion Control) | 全网链路视角（防同时发爆公共路由器丢包重传风暴） | 发方维护内部拥塞窗口 **`cwnd`**：慢启动(`1->2->4...`)到达 `ssthresh` 转慢步加一；超时重传惨烈直接把 `cwnd=1` 重来；遇 3 次重复 ACK 折半触发快恢复（现代默认多跑谷歌无需看丢包即可测量最小 RTT 带宽极限的 **BBR 算法**） |""",
        "- **追问：听说现代 Linux 内核（如阿里云/云服务器）普遍都在开 BBR 拥塞算法，BBR 到底牛在哪？** 传统 Cubic/Reno 是“死磕把路由器队列灌爆到真丢包才知道降速”，高丢包弱网环境极其容易惨重跌速且延迟巨高 (Bufferbloat)；BBR 不靠丢包触发，主动周期性极微幅探测最大可用瓶颈带宽（BtlBw）和最小传输延时（RTprop），既极度榨干满带宽又保持超低排队延时！",
    ),
    "curated://net-tcp-syn-flood-queues": (
        3.2, 3,
        "服务端 `listen()` 维护两座队列：**半连接 SYN Queue** 暂存刚收到 SYN 还等客户端第三次 ACK 的请求，**全连接 Accept Queue** 存已完美握手完毕正待业务程序 `accept()` 领走的成品连接。遇全连接溢出大并发高爆发会被静音丢弃或甩 `RST`！",
        """```bash
# 查看线上接口偶发连接超时/RST是否遭遇 Accept 全连接队列溢满爆掉！
ss -lnt                        # 查看 Recv-Q(当前已满待领数) vs Send-Q(队列最大上限)
netstat -s | grep -i listen    # 若 "times the listen queue of a socket overflowed" 飙涨实锤溢出！
# 调优：内核参数 net.core.somaxconn 设大(如 4096) 且 Nginx/Tomcat/Netty 的 backlog 配齐；
# SYN Flood 泛洪攻击防线：开启 net.ipv4.tcp_syncookies = 1（在确认完成握手之前根本不往内存分配半连接空间，把状态签名塞在 ISN 里发回让正主带回验证！）
```""",
        "- **追问：Tomcat 默认 `acceptCount` 仅 100 而内核 `somaxconn` 开了 4096，实际全连接队列到底是多大？** 全连接上限最终严格取 **`min(内核 somaxconn, 应用调用 listen(fd, backlog) 传参)`**！所以两边必须同步配合调高才会真正生效。",
    ),
    "curated://net-tcp-keepalive-sticky": (
        3.1, 3,
        "TCP 本身是毫无语义界限的纯粹**连续字节流**，“粘包/半包”本质不是 TCP 错，而是应用协议未定清楚单个业务包消息的切割边界！Netty 提供固定长度、特殊分割符及**最通用的 `LengthFieldBasedFrameDecoder`（长度域报文头拆封）**完美解法；工业级长连接保活绝不能只靠内核 2 小时才查一次的 TCP Keepalive，必做应用层定时业务 Ping/Pong 心跳探测。",
        """```java
// Netty 最权威通用自定义私有 RPC 协议拆包解码组合：[魔数2B][版本1B][长度域4B][Body内容...]
pipeline.addLast(new LengthFieldBasedFrameDecoder(1024 * 1024, 3, 4, 0, 0));
pipeline.addLast(new IdleStateHandler(30, 0, 0)); // 30秒未读到任何心跳数据立即清理释放僵尸死连
```""",
        "- **追问：既然操作系统原生就带 `SO_KEEPALIVE`，为什么 Netty IM / Dubbo 还要费劲在应用层重写心跳包？** 1) OS 默认心跳间隔死等整整 **2 小时**毫无用处；2) 传输层心跳根本探测不到“TCP 连着但对方 JVM 早就内存满死锁僵死、线程池彻底卡死不响应业务”的假活状态；3) 应用层心跳还能随带附带指标监控或鉴权检测且不受各云防火墙 NAT 强清理连接机制轻易切断。",
    ),
    "curated://net-http-get-post-status": (
        2.5, 2,
        "语义上 GET 表只读幂等查询、POST 承担有副作用非幂等提交（安全幂等边界决定网关可否安全自动重试与是否可放 CDN 缓存！）；线上故障排错关键看状态码定位甩锅归属（如 499 客户端主动断开、502 上游挂、504 网关等待后端处理超时）。",
        """| 线上高危状态码 | 精确指向故障含义 | 常见迅速排查方向 |
|---|---|---|
| **301 vs 302** | 永久迁移 vs 临时跳转（搜索引擎权重要不要挪去新 URL & 301 会被浏览器强死缓存） | 运营域名切主站 vs 短链接防刷统计用 302 |
| **304 Not Modified** | 协商缓存命中！文件未改无需再传 Body | 结合 `ETag / Last-Modified` 极省公网下传流量 |
| **499** (Nginx特有) | **服务端处理太慢，客户端不等了率先主动断开了连接** | 后端存在 5s+ 慢 SQL 或接口阻塞引发大量用户放弃关掉页 |
| **502 vs 504** | **502 Bad Gateway** 后端根本连不上进程崩了或发回非法响应；**504 Timeout** 连上了后端正跑但超出代理等待阈值 | 502 查 JVM 是否 OOM 挂死；504 查下游 RPC 超时卡住或调大 `proxy_read_timeout` |""",
        "- **追问：面试经常问 PUT 和 PATCH 区别？** `PUT` 是全量覆盖整条资源，要求把所有字段原样全传递属于幂等；`PATCH` 仅局部增量补丁修改指定某几个字段（如余额加十块可能非幂等，置特定字段则幂等）。",
    ),
    "curated://net-sse-vs-websocket": (
        4.0, 7,
        "AI 大模型打字机流式吐字（单向连续持续下发文字流）**全行业绝大多数首选 SSE** 而非 WebSocket：SSE 纯走标准 HTTP 文本协议无侵入、原生无痛穿越各种公司 Nginx 防火墙与网关拦截、支持标准断线 `Last-Event-ID` 自动重连且服务器维持海量无全双工连接开销远小得多。",
        """| 特性维度 | SSE (`text/event-stream`) | WebSocket (`ws:// / wss://`) |
|---|---|---|
| 通信流向与适用面 | **服务端向客户端单向连续流推**（正契合问答发问后 AI 流吐字） | 真正实时全双工双向低延时频互聊（多人竞技游戏、协同画板、实时语音推流） |
| 基建穿透与重试 | 纯标准 HTTP/HTTPS，天然带重连机制，不挑老负载均衡配置 | 需单独 Upgrade 切协议，部分旧企业代理截停报错、需手写心跳与断线重连 |
| 前端 Fetch 注意坑 | 原生 `EventSource` 只支持 GET 且不能自带 `Authorization` 请求头！ | AI 应用传递复杂长对话上下文 JSON Body 必须用 **`fetch() + ReadableStream` 解析 `data:` 帧！** |""",
        "- **追问：使用 `POST` 请求发大串上下文调 SSE 时 Nginx 反代如果默认开启了响应缓存缓冲 `proxy_buffering on` 会看到啥现象？** AI 吐半天前面屏幕一动不动，憋满一整页缓冲区瞬间一次性全部倒了出来，流式效果全毁！Nginx 转发层与后端返回头必配置 `X-Accel-Buffering: no` + `proxy_buffering off` + `Cache-Control: no-cache`！",
    ),
    "curated://net-tcp-vs-udp": (
        2.4, 1,
        "TCP 面向连接可靠字节流、具备完善流量拥塞防崩溃，但建连握手加按序等待卡帧使延时高；UDP 无连接极简 8 字节头无确认重传零包头拖累，把可靠性灵活性交由应用层自定夺（如音视频直播容忍微丢包求不卡顿、DNS 短小问询、以及全新一代极速 QUIC 协议）。",
        """| 维度 | TCP | UDP |
|---|---|---|
| 连接态与报文边界 | 面向连接；无边界**字节流**（需应用定拆包边界） | 无连接直接发；**保留完整独立数据包边界** |
| 首部开销与传输方式 | 最少 20 字节头；只能 1对1 点对点通信 | 极简 8 字节头；天然支持一对一、一对多组播广播 |
| 典型应用代表 | HTTP1/2、MySQL/Redis、RPC、文件可靠下载 | 实时音视频 RTC（宁可花屏跳两帧也不许停顿蓄力重播）、DNS 查询、HTTP/3 QUIC |""",
        "- **追问：在极高频金融量化高频交易/多人枪战游戏同步里如果要自研基于 UDP 的低延迟可靠传输（KCP/QUIC），牺牲了什么换速度？** 典型比如 **KCP** 通过关闭拥塞退让、更激进翻倍冗余确认快重传（如丢一包直接双倍甚至提前重发不看大窗口延迟），换来降掉 30%~40% 平均延时的 代价就是**消耗额外多 10%~20% 的冗余带宽**！",
    ),
    "curated://net-dns-cdn-anycast": (
        1.6, 0,
        "DNS 解析大多基于轻便低开销的 UDP 53 端口，但当响应超 512 字节或做主从区域全量同步时无缝切用 **TCP 53 端口**；移动端为防范基层小运营商劫持缓存注入与本地解析慢，直接走加密走 HTTP 80/443 接口直连权威的 **HTTPDNS**；CDN 凭借全局智能 DNS + 边缘回源把静态图视频与算力拉近到小区边缘节点。",
        """```text
CDN 加速完整触发链路：
用户请求 img.site.com -> 智能权威 DNS 嗅探客户端本地节点位置 IP -> 直接回发离你物理最近的广州移动边缘节点 CNAME IP！
若边缘命中缓存则毫秒直接下发；若冷门缺命中，边缘节点向中心源站拉取回源（回源前合并并发回源防千人同时击穿）存入本地后再吐给用户。
Anycast（任播）：全球数十处边缘 POP 共用一个一模一样的公网 IP（如 Cloudflare 1.1.1.1），由核心 BGP 路由器自动将请求导去最近一条网络跳数拓扑节点！
```""",
        "- **追问：使用 HTTPDNS 绕开系统默认 DNS 直连拿到最优 IP 去发 HTTPS 请求时，SSL 证书域名校验会不会报错失败？** 会踩大坑！若你直接请求 `https://1.2.3.4/api` 而对方服务器 TLS 证书只签给了 `api.site.com`，且同一 IP 挂了多个虚拟域名缺失 SNI 必定验证挂掉！必须设置请求的 `Host: api.site.com` 头并在 TLS Socket 握手层正确显式注入原域名 SNI ServerName 才能顺利验过证书！",
    ),
    "curated://net-nagle-delayed-ack": (
        1.4, 0,
        "微通信领域臭名昭著的 **“40ms / 200ms 谜之固定延迟”** 往往来自发送方 **Nagle 算法**（凑满大包才发，等上一个 ACK 回来）与接收方 **Delayed ACK 延迟确认**（等 40ms 看看有没有顺风响应一起捎带回复节省空包）两虎相争互相干等导致死锁式延时！",
        """```java
// 场景：客户端调 write-write-read 模式（如发送小 Header 再紧发小 Body，然后等服务端回复）
// 第1块小包发出 -> 等对面确认；对面延迟 ACK 等 40ms 看有没有要捎带返还包；发方 Nagle 不敢发第2块小包死等 ACK！白白卡死整整 40ms~200ms！
// 工业级低延迟服务如 Redis、RPC 框架标配必做（Netty / Socket）：
bootstrap.childOption(ChannelOption.TCP_NODELAY, true); // 严厉禁用 Nagle，随调随发绝不凑整！
```""",
        "- **追问：如果已经在客户端自己应用层写了小缓存先拼接合并好 Header 和 Body 再一发 `write()`，还需要开 `TCP_NODELAY` 吗？** 依然必须强制开启 `TCP_NODELAY=true`！应用层自己掌控最合理的单次 flush 合并远比靠盲盒式底层 Nagle 跟对端 Delayed ACK 互等来得干净零延迟！",
    ),
    "curated://os-epoll-zero-copy": (
        4.9, 16,
        "`select`/`poll` 每次均要将全部几万个 FD 从用户态整块抄入内核并 O(N) 暴力扫一遍谁有数据；**`epoll` 基于内核红黑树注册维护 + 活跃事件回调入就绪链表**实现 O(1) 提取（高并发连接且活跃度低场景降维碾压）；**Zero-Copy (`sendfile`)** 借助 DMA 直接从内核 PageCache 直推网卡省掉两次 CPU 抄写与多次状态切换。",
        """| 特性对比 | `select` | `poll` | **`epoll` (Linux 高并发神座)** |
|---|---|---|---|
| 监听数量限制 | 受 `FD_SETSIZE = 1024` 死框限制 | 链表无硬限制（仍全量拷贝 O(N) 遍历） | 无硬限，内核红黑树增量式增删改 `epoll_ctl` |
| 事件就绪复杂度 | O(N) 扫描 | O(N) 扫描 | **O(1)** 直接收割回调挂进 `rdllist` 双向就绪队列！ |
| 触发模式 | 仅水平触发 LT | 仅水平触发 LT | 支持 **LT**（没读干净一直报警通知防漏）及 **ET** 边缘触发（只通知一次必须一次性 `while` 循环读到 `EAGAIN`，极限压榨吞吐，Nginx 默认使用！） |""",
        "- **追问：如果一个百万连接场景里 **99% 的连接每时每刻都在疯狂活跃收发**，这时候 `epoll` 还比 `select` 快吗？** 不一定占多大便宜甚至微略多了一点点回调维护开销！因为此时活跃集基本等于全集，省掉的空轮询几乎不存在了；但真实互联网长连接 IM/网关绝大多数连接都在静默挂着，`epoll` 永远是统治王者。",
    ),
    "curated://os-process-thread-coroutine": (
        4.3, 8,
        "进程是 OS **资源分配独立最小保护单位**（独享完整虚拟地址空间）；线程是 **CPU 调度独立执行流**（同进程下多线程共享堆与文件句柄切换更快）；**协程**是纯在用户态调度保存极小几 KB 寄存器与栈的轻量流（避免陷入内核态 0 消耗，轻松单机起百万并发如 Go goroutine / JDK 21 虚拟线程）。",
        """| 通信与隔离载体 | 特点与性能对比 |
|---|---|
| 7 大 IPC 进程间通信 | 无名/命名管道（半双工单流）、消息队列、信号、信号量、**共享内存 Shared Memory（免拷贝直读同一块物理内存，速度绝对最快但需配信号量防并发踩踏！）**、Socket 跨机通信 |
| 为什么切线程比切进程快百倍？ | 切换不同进程必须刷新掉 CPU 页表指针（CR3）导致昂贵的高速快表 **TLB 失效清空**与多级缓存大幅冷启动；同进程切线程直接完美沿用现有地址映射！ |""",
        "- **追问：协程既然这么好，一旦某个协程内部调了不可中断的传统磁盘 `read()` 同步系统调用或者跑起 `while(true)` 计算死循环会怎么样？** 纯早期协作式协程如果做同步 IO 会直接死堵挂住承载它的整个 OS 内核载体线程从而牵连拖死同线程里挂载的几千个其他健康协程！现代方案（Go 调度器 GMP / Java Virtual Thread）靠把阻塞系统调用接管非阻塞 Hook 转由异步多路复用与 `work-stealing` 调度避坑。",
    ),
    "curated://os-virtual-memory-paging": (
        3.2, 3,
        "虚拟内存借 MMU 硬件将各进程互不相干逻辑连续空间切页映射至离散物理内存页框——带来隔离安全防护与超过实际物理内存容量按需缺页调度加载能力；靠多级页表（如 4 级省下空闲巨型映射）以及 CPU 芯片内的页表极速缓存 **TLB 快表** 抹平二次查表损耗。",
        """```text
访问虚拟地址全流程：CPU 查 TLB 快表（命中 < 1ns 直获物理帧）；未命中走多级页表查询并回写 TLB；
若页表项标志为无效（未载入磁盘或物理映射未分配）-> 触发 CPU 硬中断 **缺页异常 (Page Fault)**！
内核调度将物理页或磁盘 Swap 读入空框（或触发按需零分配/写时复制 COW 补映射）后从刚才断开的那行指令无感重启继续运行！
常用页面置换淘汰算法对比：FIFO(易遭 Belady 异常) / LRU(精确但硬件每访改时间昂贵) / **Clock 时钟近似页扫描算法**（用 1 个访问位标志高效折中）
```""",
        "- **追问：听说在数据库或高性能程序里打开大页内存 **HugePages (2MB/1GB)** 能极大加快运行？原因何在？** 普通 4KB 小页内存下 100GB JVM 堆需要多达两千万条页表项，极其短暂有限的硬件 **TLB 快表瞬间完全填满引发频繁大量 TLB Miss** 回内存四步寻址！开启 2MB 巨页把页数骤减 512 倍，TLB 命中率一跃逼近 100% 吞吐显著提升（但注意禁用不稳定的透明大页 THP 防卡顿）！",
    ),
    "curated://os-user-kernel-context-switch": (
        3.4, 4,
        "CPU 将特权指令环分层为 Ring 3 用户态（无法直触外设物理地址）与 Ring 0 内核态；每次**系统调用 (`syscall`)、外设硬中断或除零/缺页异常**都会逼迫 CPU 陷入保存全套用户态现场寄存器进入内核，引发数百至上千纳秒耗能与缓存冲刷抖动。",
        """| 操作对比 | 触发切换范围 | 损耗性能的关键原因 |
|---|---|---|
| 系统调用 (`getpid`, `read`) | 仅切换特权环（仍在同一个线程内） | 保留用户态指针进入内核态执行返回（Meltdown 修复后现代页表切换额外多些许成本） |
| 完整进程/线程上下文切换 | 切换调度去跑别的进程/线程 + 陷入内核调度器 | 除了切寄存器程序计数器，真正剧痛是**破坏 CPU L1/L2 数据指令局部热缓存及可能清 TLB**！ |
| 轻量纯用户态协程挂起 | 不陷入内核态 | 只切换极少数调用栈帧局部状态与 PC，几乎不搅乱核心热缓存，百纳秒内搞定！ |""",
        "- **追问：Java 中高并发优化为什么特别推崇用无锁 CAS、RingBuffer 或协程替代动辄抢不到锁就 `wait/block`？** 因为传统内核阻塞互斥锁一抢不到就会立刻强制触发操作系统线程挂起切换进内核调度表等待，等唤醒再换回来往返轻松消耗好几微秒（几万个 CPU 时钟周期足够业务自己算出很多逻辑了！）。",
    ),
    "curated://os-page-cache-dirty": (
        3.1, 3,
        "Linux 积极把空闲物理内存用作磁盘 **PageCache 页缓存**，常规读写先走内核高速内存与延迟异步刷脏 (`pdflush`) 实现百倍读写提速；**Kafka** 重度拥抱 PageCache（配合零拷贝 `sendfile` 全内存直出给下游）；而 **MySQL InnoDB** 却坚持开 **`O_DIRECT` 绕过 PageCache**——只因它自己早已精心维护了带改进 LRU 与事务管控的专属 Buffer Pool，防止同一块页既占 JVM/MySQL 缓冲又在内核 PageCache 双倍白占且失控丢刷盘一致性！",
        """| 存储系统 | IO 策略选择 | 核心考量根由 |
|---|---|---|
| **Kafka** | 拥抱内核 PageCache + 顺序追加 + `sendfile` | 消费者追实时最新流时直接从极热 PageCache 内存拷贝给网卡，磁盘连看都不用看直接百万 TPS！ |
| **MySQL InnoDB** | 必须开启 **`innodb_flush_method = O_DIRECT`** | InnoDB 自有 Buffer Pool 管理精确脏页刷新时机与双写防撕裂，多一层模糊不可控的 OS PageCache 纯属浪费一半珍贵物理内存还易引发不可预知的刷盘卡顿阻塞！ |""",
        "- **追问：Linux 下看 `free -h` 经常看到 `free` 空闲内存剩区区几百 MB 而 `buff/cache` 却占了十几个 G，这是服务器要 OOM 崩了吗？** 一点都不危险！`available` 字段才是真实可用余量——只要应用程序申请堆内存，`buff/cache` 里占用的健康 PageCache 可以瞬间毫秒级释放回吐供正常应用使用。",
    ),
    "curated://os-linux-troubleshooting": (
        3.5, 4,
        "线上救火排障记住五把神器组合：看整机 CPU/内存概览 **`top` (`1` 切单核, `H` 查微线程)**、看上下切换/中断 **`vmstat 1`**、看磁盘 IO 阻塞延迟瓶颈 **`iostat -xz 1`**、看万级网络态与端口队列 **`ss -tanp`**、线上疑难报文解剖 **`tcpdump`**！",
        """```bash
# 生产 10 秒内快速给机器定性（CPU? 内存? 磁盘? 还是网卡?）：
uptime                             # 看 Load Average 1/5/15m（若远超物理核数结合后续辨别是算力爆炸还是卡死 IO 等待 iowait）
vmstat 1 5                         # 紧盯 cs(上下文切换飙高?)、wa(CPU等待磁盘IO百分比过高?) 与 r(运行排队数)
iostat -xz 1                       # 盯 %util 接近100% 和 await(单次IO耗时ms) 排查是不是磁盘写炸拖垮全机
ss -s && ss -tanp | head -n 30     # 远快过卡死的 netstat，秒级汇总连接各态总数与占据缓冲队列问题进程
tcpdump -i eth0 host 10.0.0.5 and port 3306 -w debug.pcap # 定向抓包进 Wireshark 分析掉包/重传/40ms卡慢
```""",
        "- **追问：`uptime` 看到 Load Average 飙高到 30（8 核机器），但打开 `top` 发现 CPU 占用 `us` 和 `sy` 加起来居然才 5%！可能是什么在作怪？** 高 Load 却低 CPU 消耗几乎百分百说明一大堆线程正彻底卡在 **`D 状态`（Uninterruptible Sleep 不可中断深度休眠）** 里死等慢速硬件设备或卡死的磁盘 / NFS 挂载存储！立刻查 `ps aux | grep ' D '` 和 `iostat` 验证。",
    ),
    "curated://os-mutex-spinlock-cas": (
        1.5, 0,
        "Mutex 互斥锁抢锁失败便令线程进入睡眠让出 CPU 并唤醒调度进入上下文切换，适用**临界区较长或含 IO 操作**免得白白空转耗电；Spinlock 自旋锁抢不到锁时不休眠而是就地死循环空转 CAS 等待（绝不允许在临界区休眠甚至重入单核），适用**持有时长极短（微秒内纯内存指针调整）且多核运行**场景。",
        """| 锁特质 | Mutex 悲观互斥睡眠锁 | Spinlock 自旋锁 |
|---|---|---|
| 竞争失败反应 | 内核挂起线程脱离 CPU，发生两次切换调度代价 | 在当前核死循环自旋反复探测（满载 100% 占用此核直至拿锁或耗光配额） |
| 适用长度与前提 | 拿锁后干重活（几十微妙以上或要等数据库） | **超短微秒级内存更新** + 确定是**多核处理器环境** |""",
        "- **追问：为什么早期单核 CPU 上禁止使用纯盲目的死循环自旋锁？** 若当前唯一执行核上正在自旋死等的那位线程把 CPU 全数霸占空转却不交出调度权，之前持锁被切走的倒霉线程哪怕只差两行就能释放锁也永远分不到 CPU 运行时间片 -> 瞬间永久自死锁！现代往往使用**自适应自旋锁**（转十几次抢不到立马放弃去睡觉）。",
    ),
    "curated://os-cpu-cache-mesi": (
        1.4, 0,
        "现代多核 CPU 每核独享极速小容量 L1/L2 Cache，当两颗核各自缓存并篡改同一块物理内存数据时必须维持一致；**MESI（Modified/Exclusive/Shared/Invalid）协议**在硬件总线间利用嗅探与失效广播让任意修改对全核可见并确保“同一时间只能有一颗核独占写一条 64B 缓存行”，同时引申出伪共享与现代 `Store Buffer` 带来的内存屏障难题！",
        """```text
MESI 四态简表（64B Cache Line 为单元）：
M (Modified 被修改)：仅本核有，且与主存不等（脏行），别人想读时须先截住发过去顺便回写主存！
E (Exclusive 独占)：仅本核独一份且与主存完全一致。
S (Shared 共享读)：多核共存且一致，谁要写入必须先全总线发 Invalidate 广播把其它核该行踩成 I！
I (Invalid 已失效)：此副本废弃不可用。
注：因为等其它核发完 Invalidate ACK 太慢，CPU 偷偷加了 Store Buffer 和 Invalid Queue -> 进而导致了指令乱序错觉，必须靠 Java volatile 插入的内存屏障 `mfence/lock addl` 强刷保序！
```""",
        "- **追问：用几百字讲清 Java 中的 `volatile` 关键词最终在汇编硬件层到底是通过什么触发 MESI 同步的？** 在 x86 架构 HotSpot 上，`volatile` 写末尾会生成一条带 **`lock` 前缀指令**（如 `lock addl $0x0,(%rsp)`）。这相当于充当全内存屏障——不仅强锁总线或锁住对应缓存行、强制把当前核 `Store Buffer` 中滞留的所有未落位改动一口气瞬间推写可见并顺带发 MESI Invalidate 使其它核作废失效缓存重读最新主存！",
    ),
    "curated://os-fork-cow-oom": (
        2.1, 1,
        "Linux 创建子进程调用 `fork()` 根本不傻傻深拷贝几个 G 内存，而是只复制轻巧页表并将所有物理页设成只读共享的 **写时复制（Copy-on-Write）**，哪方真要改动那 4KB 页触发保护中断时才当场单页真拷贝！当整机内存彻底枯竭触发 **Linux OOM Killer** 时内核根据进程占存比率权重加上 **`oom_score_adj`** 优先把占用最大的核心内存大户直接 `kill -9` 杀掉保系统！",
        """```text
Redis bgsave 生成全量 RDB 时的 COW 坑警惕！
若一个占用了 24GB 的 Redis 在 bgsave fork() 子进程刷盘的短短几分钟里，外部业务还在高频疯狂修改几乎所有的 Key——每改一点就触发一次 OS 写时复制拷贝新 4KB 页！最极端瞬间物理内存直接翻倍暴冲至 48GB 当场撞穿服务器内存触发 OOM Killer 强杀整个 Redis 进程！
工程规避铁律：单实例 Redis 记忆体绝不能超过整台物理机内存的 50%~60%（留足一半给极致写并发下的 COW）！
```""",
        "- **追问：如果在 K8s 容器里部署了一个跑着 8GB 堆的 Java 应用，如何防止一旦宿主机或者容器快超限时无辜核心守护进程先被 OOM Killer 击杀？** 查看各进程 `/proc/<pid>/oom_score` 与通过 systemd / kubelet 配置权重 **`oom_score_adj`**（`-1000` 表示绝对免疫绝不杀，`+1000` 表示极度优先清理）；关键是在容器里务必让 JVM 使用 `-XX:+UseContainerSupport` 正确感知 cgroup 上限而非错读宿主机物理总内存开过大堆直接被 K8s 触发 OOMKilled (`Exit Code 137`)！",
    ),
    "curated://os-filesystem-inode-link": (
        1.2, 0,
        "Linux 磁盘上万物切三区管理：控制区 Superblock + 元数据 **`Inode`（存权限/时间戳/大小/文件指针，不含文件名！）** + 真存数据的 `Data Block`；硬链接（Hard Link）与原名指向同一个 Inode ID（删除原名不影响文件彻底存在直到链接计数归 0）；软链接（Symbolic Link）则是个单独新 Inode，里面只存了另一路径文字串。线上常踩“硬盘居然还剩 50% 空间但新建小文件直接报 No space left”正是海量小碎文件把 **Inode 总配额耗尽了**！",
        """```bash
# 线上经典两大离奇磁盘写失败必杀命令：
df -h                  # 看真实 Block 数据块百分比（100% 满了吗？）
df -i                  # 若上面只剩 40% 这边 IUse% 却 100% -> 绝对被几百万个未清理日志碎片/session 吃光了 Inode 号！
# 另一奇案：df -h 显示某磁盘彻底满到 100%，用 du -sh * 统计发现加起来居然远不满？
lsof | grep deleted    # 极大概率是某个正跑着的 Java/Nginx 把一个几十G大日志文件用 rm 删了名字，但自身还紧握着旧 FD 句柄没重启释放，Inode 引用和物理 Block 根本收不回来！重载句柄或重启对应进程空间立即秒回！
```""",
        "- **追问：如果发现一个几十 GB 的超大活跃日志文件已经被某重要在线服务打开持续写入，决不能粗暴直接 `rm -f` 删除（删了也放不回空间甚至弄丢重启前句柄），正确的在线清理腾空间姿势是？** 使用 **`cat /dev/null > app.log`** 或者 **`truncate -s 0 app.log`** 原地截断清零文件内容！既不改变 Inode 与现有程序手持写句柄，还能立刻 100% 瞬间释放几十 G 物理硬盘给系统救火！",
    ),
    "curated://mq-kafka-backlog-idempotent": (
        5.0, 18,
        "Kafka 靠**磁盘物理连续顺序写 + PageCache + `sendfile` 零拷贝 + 分区并行与端到端批量压缩**登顶吞吐极限；保证一条不丢必配“生产端 `acks=all` + `min.insync.replicas>=2` + 手动关自动提交 Offset”；面临突发千万积压危机时立刻“**切临时多分区大 Topic 并行转移消费**”；消费防重依托 DB 唯一索引与 Redis 幂等表保障端到端精确。",
        """```ini
# Kafka 绝不丢消息核心黄金配置组合（防丢失 3 环缺一不可）：
# 1. Producer：acks = all (-1) + retries = 3 + enable.idempotence = true
# 2. Broker Topic：replication.factor >= 3 且 min.insync.replicas = 2（至少两副本落盘才回 ACK）+ unclean.leader.election.enable = false（绝不选落后太久的非 ISR 当主）
# 3. Consumer：enable.auto.commit = false（彻底关闭自动定期拉走就提交！）必待写库本地业务逻辑彻底顺利完毕再人工同步/异步 commitOffset！
```""",
        "- **追问：为什么突发 1000 万消息积压时直接盲目把 Consumer 消费者机器加到 100 台往往根本毫无作用（加速不了）？** 铁律：**同一消费组内有效并发消费线程数严格封顶于 Topic 当前划分的 Partition 分区总数！** 若你 Topic 只有 4 个分区，加到 100 台机器也只有 4 台忙得冒烟其余 96 台干闲着！急救做法只能先修改消费者只做极轻转发写入一个新开好的拥有 **64 个分区临时救火 Topic**，随后挂载 64 台并行狂暴消费光历史积压！",
    ),
    "curated://mq-kafka-rocketmq-rabbit": (
        4.4, 9,
        "选型遵循业务诉求匹配：亿级高吞吐日志流收集/大数据接驳必选 **Kafka**；复杂互联网核心事务、高精度延时订单、顺手运维与高可用高并发交易首推 **RocketMQ**；中小规模超灵活复杂路由器、毫秒级较低延迟但集群横向极限略逊可选 **RabbitMQ**。",
        """| 特性对比 | Kafka | RocketMQ | RabbitMQ |
|---|---|---|---|
| 单机理论级极限吞吐 | **百万级**（批量批攒+零拷贝日志流最强） | 十万~几十万级（顺序混合内存映射 mmap + 自研事务与多队列稳健） | 万级~数万级（Erlang 并发路由强，堆积多易跌） |
| 延迟消息 & 分布式事务 | 原生不支持（需套复杂时间轮 Topic） | **原生支持半事务消息 + 精细定时级别/任意时间延时** | 需靠死信 TTL 插件拼接（大面积堵塞有队头问题） |
| 单机超多 Topic (万级) | Topic 多了文件散落变随机写性能暴跌 | **所有 Topic 共用同一份连续写物理 `CommitLog`！万级依然保持绝对顺序极高写入** | 靠 Exchange+Queue 模型隔离灵活 |""",
        "- **追问：RocketMQ 为什么把所有不同 Topic 全部混塞在一份物理 `CommitLog` 文件里而不像 Kafka 一个分区一套独占文件？** 当互联网微业务场景一个大中台集群建立上千个不同业务 Topic 后，Kafka 成千上万物理日志文件并发写入会直接让磁盘磁头沦为疯狂机械随机读写导致性能崩盘；RocketMQ 采用“唯一全局绝对连续追写 `CommitLog` + 极其轻量 20 字节固定长度的 `ConsumeQueue` 逻辑索引偏移文件”完美实现千万并发绝不退化为随机写！",
    ),
    "curated://mq-order-consumption": (
        4.0, 7,
        "MQ 架构下追求**全局严格有序**会直接退化为全集群只开 1 个 Queue 彻底扼杀并发，生产一律做**局部严格有序（例如同一订单的创建->付款->发货序列，发送端对 `order_id` 取模固定路由投进同一个 Queue/Partition）**，且消费端确保该单个 Queue 内**单线程串行执行**防乱序；遇毒丸阻塞卡死先做死信分离告警防止整条队卡停。",
        """```text
严格局部顺序消费破功两大隐形杀手：
1. 消费端拿了一批消息在内存开了一个 ThreadPoolExecutor 并发处理（比如付款和创建同时进池随机调度，直接乱序付款早到！）-> **解决**：按业务 Key 哈希分派到 N 个内部专有单线程内存队列中串行拉取处理！
2. 遇到一条脏数据报错一直原地重试拉起（Poison Pill）：如果严禁跳过一直死磕重放，同一分片后面几万个正常别的订单将永远阻塞到天荒地老！-> 务必加连续重试上限阈值或独立记录落本地异常处理表先释放下游队列，再派人修补！
```""",
        "- **追问：如果在消费者并发重启扩缩容发生重平衡（Rebalance）瞬间，原本消费到一半的消息可能又发给了另一节点，如何彻底避免“旧消费机卡慢后手落库覆写了新状态”？** 落库更新时一律配合数据库单调递增**状态机前置条件防重 CAS（如 `UPDATE orders SET status='SHIPPED' WHERE id=? AND status='PAID'`）** 或引入单调版本号，即便前一条延迟消息迟来也绝不能倒流覆写！",
    ),
    "curated://mq-rocketmq-tx-delay": (
        3.5, 4,
        "RocketMQ 用“先向 Broker 发对下游绝对不可见的 **Half Message 半事务消息** -> 稳妥跑完本地 DB 事务 -> 提交通知转真投递（若发挂超时由 Broker 定期发起**反查事务状态回调接口**终极校验）”保证 DB 与 MQ 零差错；延时消息早期靠 18 个固定梯度级别，**5.0 版本已完全进化支持基于多级时间轮精确到秒的任意指定定时时间戳**！",
        """```text
RocketMQ 事务消息时序闭环 4 步（对比老土阻塞本地定时扫表性能提升极大）：
1. Producer 发 Half Message 到系统专属保留队列 `RMQ_SYS_TRANS_HALF_TOPIC`（此时消费者彻底看不见！）
2. 收到半包入库落盘成功 ACK 后，执行业务真实本地 DB 写事务并 Commit。
3. 发 Commit 通知 Broker 把刚才半包提取恢复进正式业务 Topic 下发消费者；若断网遗漏通知，Broker 每隔 60s 主动回调生产者实现 `checkLocalTransaction` 查本地表状态决定补偿提交还是彻底抹除 Rollback！
```""",
        "- **追问：如果生产者集群发 Half Message 之后本地 DB 跑完且还没发出 Commit 这台机器自己直接物理掉电起不来了怎么办？** 不用怕！Broker 反查并不是一定要连回那台死掉的原机器，它会从同一个 **`ProducerGroup` 中随便找另外一台同组健康在线机器实例**发起状态核验接口回调！只要 DB 表里正常记下了这笔单据（如流水号状态），活着的同伴机器查完 DB 立马就能替它补交确认把事务流推进下去！",
    ),
    "curated://mq-kafka-rebalance-raft": (
        3.4, 4,
        "Kafka 消费者组重平衡（Rebalance：消费者增减/超时心跳断连/订阅变更触发）期间全组会陷入 **“Stop The World 全员停工分重派”**——尤其频繁大 GC 导致错失 `max.poll.interval.ms` 反复踢出重启最毁灭！解法是控死单次批量条数与处理时间、配静态固定成员身份 **`group.instance.id`** 并采用渐进协作分配 **`CooperativeStickyAssignor`** 消弭全员暂停；4.0 起彻底告别外部 ZooKeeper 全面转向内生高性能 **`KRaft` (Raft 元数据自管理)**！",
        """```ini
# 根治线上 Kafka 频发无谓 Rebalance 抖动核心保命调优：
max.poll.records = 50                 # 别一次性拉 500 条处理到天荒地老！拉少点速战速决
max.poll.interval.ms = 300000         # 给足单批业务逻辑充裕的处理时间底线
session.timeout.ms = 10000            # 心跳超时快感测（与业务处理线程完全解耦！）
partition.assignment.strategy = org.apache.kafka.clients.consumer.CooperativeStickyAssignor
# CooperativeStickyAssignor：只调整必须变动的那少部分分区，绝不把其余健康分片全盘剥夺打断停工！
```""",
        "- **追问：KRaft 彻底把 ZooKeeper 踢出 Kafka 后带来了什么质的系统升级？** 1) 消除了集群要运维两套完全异构分布式系统组件的人力负担和脑裂不齐缝隙；2) Kafka 早期由于 ZK 单节点 Watch 数据及通信限制单集群 Topic 分区往往卡在十万级别上不去、Controller 主切选举要拖数秒；KRaft 把元数据存入原生强一致内部 Raft 日志并在内存预温镜像，选举变亚秒且集群直接轻松撑起数百万个分区不喘气！",
    ),
    "curated://dist-cap-base-theory": (
        4.7, 13,
        "CAP 定理断言任何分布式存储系统在**必定会偶尔发生的网络分区（P）**下，只能在**强一致性（C，拒绝可能脏读宁可报错拒服）**与**高可用性（A，即使部分链路不同步也要先正常给结果）**二选一；**BASE 理论**立足绝大多数业务不必实时绝对强一致，提出**基本可用 + 允许软态短暂延时 + 依托对账补偿达到最终一致（Eventual Consistency）**撑起超高并发互联网商业大厦。",
        """| 代表中间件组件 | CAP 取舍偏好 | 典型具体系统降级行为 |
|---|---|---|
| ZooKeeper / Etcd | **CP**（一致性 + 分区容错） | 失去过半节点联系的少数分区或选主中途，彻底拒绝所有读写保护数据绝不分裂 |
| Eureka / Cassandra / DNS | **AP**（高可用 + 分区容错） | 断网孤岛照样放行返回旧缓存清单或可写入后异步合并（牺牲当下绝对精确） |
| Nacos / Kafka | **可动态权衡 (AP+CP)** | Nacos 临时服务注册可高可用 AP，持久配置 Raft 保 CP；Kafka 配置 `acks=all + min.insync` 即强 CP 防丢 |""",
        "- **追问：常听面试官怼“单机还没分区的正常稳定期间，系统是不是也没法同时满足 C 和 A？”** 错了！**CAP 中的抉择矛盾只在 `P` 网络分区真正发生的瞬间才被迫触发二选一！** 没有发生网络故障的 99.99% 正常健康时光里，系统完全可以同步复制同时做到既强一致又完全高可用（PACELC 定理补全指出：即便没分区平时也得权衡 Latency 延时与 Consistency 一致性代价）。",
    ),
    "curated://dist-raft-consensus": (
        4.2, 8,
        "Raft 通过拆解问题为“**Leader 选举 + 日志两阶段提交 + 安全选主制约**”极简清晰解决多节点共识；任何节点任期内一票权且选主引入随机倒计时打散防平票；核心选主安全防线严酷要求：**只有拥有比多数派节点更新/至少同样新完整日志（比任期 Term 再比 LogIndex）的候选者才能赢得多数派投票当上 Leader！**",
        """```text
Raft 日志复制与脑裂防线核心机制：
1. Leader 收到写请求 -> 先追加进自己未提交日志（Append） -> 并行发 AppendEntries 给所有 Follower。
2. 当**超过半数节点 (Quorum = N/2 + 1)** 成功响应追加后 -> Leader 提交该日志（Commit）并生效状态机，随后通知所有从节点提交！
3. 老脑裂旧主孤立断网无法凑齐过半 ACK，即便它还以为自己是 Leader，写命令永远过不了过半提交线；网恢复瞬间看到新任期 Term 更高，立刻无条件老实自动退位回滚清掉未提交脏日志！
```""",
        "- **追问：什么是 Raft 论文里极其经典巧妙的“不能直接提交老任期的日志（Figure 8 问题）”？** 新当选的 Leader 不能仅仅因为前任遗留下的某条旧任期日志在当前凑够了多数节点存储就直接提交——万一随后自己又瞬间崩了导致旧日志被覆盖反悔！它必须**先成功产生并提交了至少一条属于当前自己新任期的最新日志**，借此安全锁死携带前面所有老任期日志一并永久合法提交生效！",
    ),
    "curated://dist-id-generator": (
        4.1, 7,
        "分布式主键避开无序 UUID，高并发选型聚焦：**Redis 递增分段批量发号 / 美团 Leaf（号段预加载双 Buffer + Zookeeper 时钟校验增强版 Snowflake 雪花算法）**；64-bit Snowflake 将“1位正号 + 41位毫秒(用69年) + 10位机房机器位 + 12位单毫秒 4096 序号”融一体，本地纳秒无锁生成单机每秒撑起 **400 万 QPS**，核心必防服务器**NTP 时钟回拨**撞车！",
        """| 生成方案 | 单机性能与防撞能力 | 最大工程短板与改进措施 |
|---|---|---|
| DB 步长自增 | 简单易懂，顺序绝佳 | 扩展受限、单点 DB 瓶颈；用**美团 Leaf-Segment** 每批拿 1000 个缓存内存且 **Double Buffer 消费到 10% 异步预拉下一批**瞬间抹平 DB 波动！ |
| 传统 **Snowflake 雪花** | 趋势单调递增、零外部强依赖、性能百万级 QPS | **最怕机器时钟回拨 & WorkerId 手配麻烦**；改进：微幅回拨 (<5ms) 自旋等待；大回拨直接报错切换备用位或 Leaf-Snowflake 靠 ZK 持久化时间戳校准 + 自动分配 WorkerId！ |
| **UUID v7** | 标准 RFC9562，零状态无需协同直接库函数生出 | 前 48 位带毫秒单调趋势序极其亲和 InnoDB B+Tree（占 16B 略长于 BIGINT 的 8B） |""",
        "- **追问：高并发业务在最后一位自增序号经常在流量极低的零点只取 `0`，导致分库分表时按 `id % 2` 发现全落在偶数库全不均衡怎么办？** 经典生产大坑！因为每次跨越新毫秒序列号全重归于 `0` 造成极严重低位偏斜；解决办法：**每到新的一毫秒时不要死板归零，而是随机从 `(0 ~ 1)` 或递增微偏移起步！**",
    ),
    "curated://dist-api-idempotent": (
        4.6, 12,
        "接口幂等保证多次完全重复发起同一次业务请求，对资源状态产生的最终结果永远与严格执行一次别无二致；互联网全栈最常见靠“**前置 Token 一次性凭证 + 数据库业务主键/防重唯一索引 + 基于状态机严格防倒流 CAS 更新 + 分布式幂等执行锁表**”多层立体堵死重复下单、重复扣钱与 MQ 重投双算！",
        """| 通用场景分级落地技术底座 | 防护逻辑实操 |
|---|---|
| 用户手抖前端连点发多笔新建单 | 进入表单页面前申请获取绑定业务的唯一临时 `req_token` 入 Redis；提交时通过 Lua 原子 **`GET + DEL` 验权成功放行**，紧接后面并发二连连不上令牌直打回！ |
| 扣款 / 流水记账 / MQ 消息防重处理 | 依托下游数据库建立全局唯一 **`UNIQUE KEY (biz_type, out_trade_no)`**，或引入状态机约束 **`UPDATE account SET bal=bal-100, ver=ver+1 WHERE id=? AND ver=? AND status='WAIT_PAY'`**，利用单条 SQL 原子校验更新行数受限严格防重入！ |""",
        "- **追问：使用 Redis `SETNX` 做接口防重幂等锁时，如果还没来得及写库中途服务器突然 OOM 重启或者删了锁但库其实写超时成功了怎么算？** 若把校验逻辑仅寄托在“请求结束终于释放的短时分布式互斥锁”只防得住并发重叠那 200ms！**真正的长效幂等不能只靠短时互斥锁，必须落一张持久化防重日志表记录最终业务结果态或依附业务明细唯一索引，才顶得住五分钟后重传与机器突然意外崩溃重启！**",
    ),
    "curated://dist-zookeeper-lock-compare": (
        3.2, 3,
        "追求超高并发每秒上万抢锁速度选 **Redis Redisson**（内存操作、AP 导向）；追求严苛绝不因主从异步丢锁出金融事故且允许几十~数百 QPS 的协调任务选 **ZooKeeper / Etcd**（CP 强一致共识）；ZK 凭借**临时顺序节点 + 只监听前驱一个序号节点**完美避免一个锁放开成百客户端同时蜂拥而至惊醒的**羊群效应**！",
        """```text
ZK 优雅避羊群效应原理（Curator InterProcessMutex 实现）：
想抢锁的客户端全都去 `/locks/order_` 目录下创建临时顺序节点（得到 _001, _002, _003...）
随后判断自己是不是列表里序号最小的：
- 是最小 (_001)：恭喜直接拿到锁，干完调用 delete 或万一进程崩了 Session 到时 ZK 自动瞬间帮你清理掉绝不死锁！
- 不是最小 (_003)：**千万不监听全目录，只单独注册 Watch 盯着紧邻自己前面那个唯一前驱节点（_002）**！前驱被释放一响铃才优雅接棒！
```""",
        "- **追问：ZK 基于临时节点是不是就真 100% 不可能像 Redis 那样发生两线程同时拥有锁的并发事故了？** 依然有个极罕见边际场景：客户端 A 在干重活时恰逢自己 **Full GC STW 彻底死卡了 35 秒**，超过了 ZK 心跳 `sessionTimeout` 导致 ZK 以为 A 死了回收掉了节点并把锁交给了 B！A 醒来后不知情还在继续操作下游资源——**所以分布式锁任何时候最高终极底线依然离不开数据库/下游资源的版本乐观锁或唯一 Fencing Token！**",
    ),
    "curated://dist-consistent-hashing": (
        3.3, 3,
        "传统按服务器节点数 `hash(k) % N` 一旦扩容或坏掉哪怕一台，**几乎 90%+ 缓存 Key 全数换宿引发彻底击穿雪崩**；一致性哈希构建 **0 ~ `2^32 - 1` 逻辑闭环**，只顺时针移交给下个邻居节点，增删仅扰动相邻一小段数据（1/N）；配合为每台物理机生出 **100~300 个虚拟节点**彻底击碎少量物理机引起严重负载不均的**数据倾斜**！",
        """```text
一致性哈希实战两关键细节：
1. 节点增减局部迁动：加入新节点 X 后，只需重新分配映射环上“原前驱节点到 X 之间”的那一段区段 Key；其余几台机器持有的绝大多数热点缓存安然无恙！
2. 虚拟节点（Virtual Nodes）不仅彻底消除机器数较少时的环不对称极化现象，还能顺手支持根据服务器硬件异构差异做加权分配（例如 64G 高配新机配 300 虚拟节点，老 16G 机只配 75 节点）！
```""",
        "- **追问：一致性哈希环算法和前面讲到的 Redis Cluster 16384 固定预分槽设计谁更适合大规模持久化有状态集群？** Redis Cluster 的 **Hash Slots 槽位预分区架构**更胜一筹！一致性哈希在节点变化后需要重新算环区段定位、而且单物理机扩容还得自己配虚拟节点数量对齐；而固定分 16384 槽把所有数据先死板绑定进固定桶里，迁移数据时永远是以明确的整数“整个小槽”为单位批量成块点对点同步搬家，运维透明、控制极致可控！",
    ),
    "curated://mq-kafka-zero-loss-ack": (
        2.5, 2,
        "Kafka 实现端到端高可靠“精准一次语义（EOS）”由两层协作铸就：单分区内依赖生产者开关 **`enable.idempotence=true`（由 Broker 为每个 Producer 签发 `PID + 单调自增 SequenceNumber`）**拦截重传产生的消息重复或乱序；跨多分区协同原子提交读写偏移靠 **`Transaction Coordinator` 事务协调器两阶段标记控制帧**！",
        """```text
注意区分工业界真·精准一次落地局限：
Kafka 原生宣传的 Exactly-Once 严格仅仅限定在 **“Kafka 进 -> 处理算 -> Kafka 出（Read-Process-Write 流闭环场景，如 Flink/Kafka Streams 内部）”** 内完美成立！
如果最后消费端是“读取 Kafka 写入外部异构 MySQL/Redis 数据库”，即便 Kafka 自个事务做得再好，依旧需要通过 Flink TwoPhaseCommitSinkFunction 或极简高效的“消费端幂等去重表”完成业务端真正的防重！
```""",
        "- **追问：Consumer 读一个开启了 Kafka 事务的生产者发出的数据，如果对方写了一半突然回滚 abort 了怎么办？** 消费端务必把隔离级别从默认的 `read_uncommitted` 切换改为 **`isolation.level=read_committed`**！Broker 侧会一直截住并过滤掉未正式 COMMIT 甚至标记 ABORT 废弃的消息帧，只放行完整提交完毕的安全数据给下游消费！",
    ),
    "curated://mq-dead-letter-retry": (
        2.4, 1,
        "线上消费端报错切忌就地无限 `while(true)` 同步死等阻塞整条队列（如果是外部三方接口短暂宕机连试十几次都是必败还打死 CPU）；标准体系遵循：**轻度短暂瞬态抖动本地限次数退避快速重试 -> 退回梯度延时重试队列（指数级延迟如 10s -> 30s -> 2m -> 10m）-> 逾上限彻底流放进独立**死信队列（DLQ）**发告警并挂起工单人工查明后精准补偿重投**！",
        """```text
指数退避 vs 防毒丸死循环核心设计：
- 可恢复异常（网络超时/限流）：抛入梯级延时重试队列退避等下游缓过劲再重投。
- 不可恢复硬性毒丸异常（JSON 报文彻底残缺、必填枚举非标、反序列化爆炸）：重试一百次也必定照错！直接跳过耗时无用重试，立即甩入 DLQ 死信保留现场上下文并立即钉钉/飞书告警开发介入！
```""",
        "- **追问：怎么处理“消息入死信 DLQ 积压太多但线上修复了 Bug 代码后”的安全重新拉起？** 不要无脑一口气直接全放回去再次挤爆刚刚恢复的数据库！后台运维管理平台应对 DLQ 做分组筛选按并发限流开关以稳妥速率（如 200 TPS）逐步放回原业务补偿队列回放。",
    ),
    "curated://dist-rpc-protocol-serialization": (
        2.5, 2,
        "Dubbo / gRPC 等内网微服务通信相对常规 RESTful HTTP+JSON 快得多，本质四板斧：1) 基于定长二进制字节流私有协议/HTTP2 多路复用帧剔除冗长 HTTP 字符头；2) **Protobuf / Hessian2 二进制紧凑编码**缩减 60%+ 字节且免除大量正则字符扫描反射解析；3) Netty 高并发长连接池彻底消除频繁建连；4) 内置轻量负载路由直连省去冗余七层 Nginx 转发中转！",
        """| 维度 | HTTP/1.1 + JSON | Dubbo3 (Triple/gRPC HTTP2) + Protobuf |
|---|---|---|
| 载荷体积与编解码耗时 | 字段名重复发字符串、文本解析慢，体积偏大 | 字段编号代替长名字、紧凑 Varint 变长整型编码，体积极小序列化快 5~10 倍 |
| 通信与连接开销 | 串行堵塞（除非升 HTTP2），常需过多网关路由中转 | 纯长连接双向异步流式/多路复用、服务发现直连对端节点（省掉中心代理一跳！） |
| 适用生态边界 | 对外公网 API、前端浏览器交互（可读性强通用极佳） | **内部微服之间高并发超低延迟高吞吐高频调用！** |""",
        "- **追问：既然 Dubbo + Protobuf 这么快，为什么外网 OpenAPI 和前后端交互依旧坚持用看似臃肿的 JSON？** 因为 JSON 纯文本跨一切前端/各语言极友好、无需下发繁琐强绑定 `.proto` IDL 接口编译文件、浏览器调试工具可读性满分，以及开启 Gzip/Brotli 后在公网慢链路上体积差异被极大拉平。",
    ),
    "curated://dist-tracing-opentelemetry": (
        2.2, 1,
        "微服务纵横交织调几十跳，靠肉眼翻 20 台机日志无异大海捞针；基于 Google Dapper 思想演进的 **OpenTelemetry (OTel)** 通过贯穿全局唯一 `TraceId` 与局部父子调用 **`SpanId / ParentSpanId`** 串联整棵火焰耗时树；并在百万并发下依靠**动态采样（异常/超慢耗时 100% 尾采样 Tail-based + 正常请求按 1%~5% 采样）**实现全保真告警又控死存储费用。",
        """```text
全链路追踪四大核心工程要点：
1. 跨网络透传：HTTP 用 W3C TraceContext 标准头 `traceparent`；MQ 发消息把 TraceId 塞进 Message Header；跨异步线程靠 TTL/上下文包装器透传！
2. 头部采样 vs 尾部采样（核心考题！）：
   - Head-based（首入口一进门就随机抛硬币留 1%）：极大概率把那 1% 的真实 500 报错和 5 秒超时全漏采了！
   - Tail-based（尾部采样）：先把极近十几秒全链路 Span 全汇集进 Collector 内存短等整条完整链路跑完：一旦发现整条链路报错或耗时 >1s -> 整条 Trace 100% 完整落盘保存！其余正常秒过仅采样 1%！
```""",
        "- **追问：业务代码里使用 Logback 打日志想直接把全链路 `TraceId` 印到每一行方便 `grep` 查怎么接入零侵入？** 在微服务入口网关及拦截器里拿现成的 `MDC.put(\"traceId\", traceId)`，并在日志配置文件 `pattern` 中加入 `%X{traceId}` 即可全自动在每行常规业务报错中无缝附带全局串联追踪号（注意 `finally` 配对 `MDC.clear()`）！",
    ),
    "curated://dist-etcd-vs-nacos": (
        2.1, 1,
        "云原生 Kubernetes 与服务治理核心基座 **Etcd**（基于 Go + Raft 强一致共识 + 底层 `BoltDB` MVCC 多版本并发索引支持严格全序精确历史 Watch 增量回溯），主打超高稳固强 CP 配置存储与分布式选主；对比 **Nacos** 更偏面向 Java 微服务海量业务动态实例高可用注册与丰富控制台生态。",
        """| 对比选型 | Etcd (v3) | Nacos 2.x |
|---|---|---|
| 核心立足点 | 云原生底层强 CP 协调底座（K8s 所有核心集群态存储大脑） | 面向百万微服务上层开发（兼具 AP 注册发现与海量配置下发中心） |
| 数据一致性与 Watch 可靠性 | 严格 Raft 全 CP + BoltDB **`revision` 版本递增递增流订阅绝不漏通知**！ | 支持动态切 CP/AP；海量心跳服务发现场景支撑极限体量与控制台友好了不少 |
| 存储体量预警 | 严禁往里倒几个 G 大文件！默认单库软上限仅 `2GB~8GB`（主打轻量小配置元态） | 配置同样以轻量规则为主，大规模海量历史态另行拆分 DB |""",
        "- **追问：为什么早期 Etcd v2 Watch 机制可能丢事件而 v3 采用全局单调递增 `revision` 版本彻底解决了？** Etcd v2 只存很有限历史窗口且基于 HTTP 轮询长连接断了一瞬间就易漏变更；v3 利用底层 BoltDB MVCC 为全库每次变更赋全局严格递增 `revision`（就像日志偏移位），客户端断网重连只需带上断线前最后收到的 `revision+1` 发 `Watch` 请求，服务端立马把断网期间错失全部版本一五一十原序补推干净！",
    ),
    "curated://sys-seckill-architecture": (
        4.9, 15,
        "应对瞬间百万请求抢几十件超热点商品的核心建筑哲学就是：**“层层漏斗极限拦截、把 99% 无效抢购挡在最终关系型数据库外面！”** 链路从前端防重灰置 & 验证码限流 -> CDN 静动态彻底分离 -> 网关流控 -> **Redis Lua 预扣减库存（极速判库存+防一人多单防重）** -> 确认抢到资格只向 MQ 扔一条轻量小消息异步丝滑写入 MySQL 创建真实订单完成核销。",
        """```text
10 万 QPS 秒杀 5 层漏斗防御图：
L1 前端+边缘CDN：所有详情页/图片静态化推上全网 CDN，倒计时未到按钮置灰，开抢后防连点随机弹出防脚本行为挑战；
L2 网关接入限流：对单 UID / 单 IP 频度拦截，放行约目标库存量若干倍进内网；
L3 Redis 内存抗核爆：用分片或单热前缀在 Redis 预存库存，**Lua 原子一次完成“判断每人限购1单校验 + DECR库存 >= 0”**，抢光立刻全网瞬返已售罄！
L4 异步 MQ 削峰：拿到资格者立刻向 Kafka/RocketMQ 发单据并先返前端“排队处理中...”；
L5 消费组匀速落 DB：按数据库承受稳妥并发从容建单扣减真实 DB 行，并配兜底关单还原库存与本地多级库存校对机制！
```""",
        "- **追问：万一客户明明看 Redis 扣减成功收到入队，紧接着 RabbitMQ/Kafka 却因为极罕见抖动丢了这条异步消息或者后台建 DB 失败了，这件库存岂不是“永远少买一件（少卖现象）”且那客户空欢喜？** 解决：1) 发送端用异步加本地重试/缓存落表（或发半事务）；2) **后台建定时巡检对账补偿作业或 Redis 记录预扣流水与真实订单超时未核销归还**：若过了 2 分钟某条 Redis 预占明细在 MySQL 根本没找到对应正主订单，自动定时恢复加回库存并提示重试！",
    ),
    "curated://sys-short-url-service": (
        3.5, 4,
        "高并发短链服务的核心是高效极短全局唯一编码与极快跳转（302 重定向便于埋点统计流量，301 更省源站负载）：方案一通过分布式发号器取全局严格递增整数转为 **62 进制字符**（仅 6 位即可支撑 **`62^6 ≈ 568 亿` 条短链绝零碰撞**！）；方案二利用 MurmurHash 生成 32 位哈希转 Base62 配合布隆过滤器 / DB 唯一索引拼加固定盐解决极微概率碰撞。",
        """```text
面试高分亮点设计细节：
1. 为什么选用 Base62 (0-9, a-z, A-Z) 而不是 Base64？去掉了 URL 中极易转义干扰出问题的 '+' 和 '/'，极其美观直接嵌入短信不折行！
2. 301 vs 302 抉择：业务运营绝大多数选 **302 Temporary Redirect**！因为 **301 会被浏览器彻底死缓存在用户本地**，后续用户再次点这个短链根本不会向你发任何请求——你再也收不到日活点击统计 UV 数据，也无法动态改动背后原跳转目标！
3. 防恶意黑客大量同一长网址疯狂发生成请求刷爆存储？加一道长链防重映射/布隆判断复用（或同用户近一小时同 URL 复用同一条短码），并用异步队列汇集日志入 ClickHouse 做大盘统计分析不拖慢实时跳转 302 速度！
```""",
        "- **追问：发号器自增转出来的 62 进制短链连续生成就是 `000001, 000002, 000003`，竞争对手一眼就能直接靠递增摸走你们今天总共发了多少广告，怎么办？** 只需不按步长 +1 发号（每次随机步长跳增 `rand(1,50)`），或者将拿到连号二进制做一层可逆轻量位混洗加密（如 Feistel 置换网络）再转 Base62——既绝对全网数学意义零冲突无碰撞，看上去又是完全乱序看不穿的加密随机码！",
    ),
    "curated://sys-feed-timeline": (
        3.3, 3,
        "社交朋友圈 / 微博亿级 Feed 信息流本质是应对海量粉丝数极度悬殊的“扩散写 vs 聚合读”架构难题：**普通普通用户（粉丝数 < 1万）用推模式（写扩散，发动态瞬间向好友收件箱推送，读毫秒直拉）；大 V 明星（几千万粉丝！）绝不能推模式否则发一条动态瞬间阻塞拖爆写库，改走拉模式（读扩散，看时再去大 V 发件箱按需合并读）；工业标准必走“推拉混合结合态”**！",
        """| 流模型 | 写操作写入放大 | 读取查看主页流速 | 工程落地综合权衡 |
|---|---|---|---|
| 纯推模式（Fan-out-on-Write） | 大 V 千万粉发一条触发千万次写（写入爆炸！） | **极快 O(1)**，自己收件箱按序拿前 20 条即可 | 微信朋友圈（好友死限 5000 人封顶！）或**仅针对普通少粉用户使用** |
| 纯拉模式（Fan-out-on-Read） | 极快（发者只写自己发件箱 1 次） | 慢（刷主页关注了 300 人得去扫并排序 300 个桶！） | 绝很少单独全程这么用 |
| **推拉完美混合模式** | 正常人写发时直接推送；超大 V 仅记录自己箱等真来活跃拉取 | 读时取自身“已收全量箱 + 几个特别关注的大 V 箱”内存轻量多路归并 | **微博 / 小红书 / 现代社交 Feed 唯一主流选型** |""",
        "- **追问：使用推模式如果一个普通僵尸号半年都不上线登录看一次 App，他刚加的一堆活跃博主每发一条依然给他 Redis 收件箱辛辛苦苦灌满了几千条是不是极其浪费天价内存？** 正是！所以极关键优化就是引入**“活跃用户过滤（Active User Pruning）”**：Redis 收件箱仅给最近 7 天~30 天真正上线过、活跃概率极高的粉丝实时投喂推信；半年冷僵尸根本先不推，哪天突然真回归上线了再现场由读路径拉一把重建即可省掉 70%+ 废数据内存！",
    ),
    "curated://sys-hotspot-leaderboard": (
        3.4, 4,
        "支撑百万实时变动的玩家/主播排行榜优选 **Redis `ZSet` (跳表)** 原生 `O(log N)` 动态排名与区间查切；应对“**分数一模一样时怎么严格让先达到该高分的人永远排在前面**”的经典死角考题，利用 IEEE-754 double / 自定义 **位拼接编码 `Score = (真实整数分 * 10^10) + (MaxTimestamp - 达成时间秒/毫秒)`** 一招精准化解同分排位难题！",
        """```python
# 完美解决“分数相同，先达成高分者优先排在前面”高精度不失真编码诀窍：
# 留意：Redis ZSet double score 尾数只有 **53 位二进制精度 (最大安全整数 ≈ 9e15)**！
# 不要直接乘 10^13 毫秒会把高分整数溢出精度抹掉！
# 正确安全拆位（例：分数 max 1000万 占用前几位数，时间戳用相对活动起点的倒计时秒数占 8 位）：
encoded_score = points * 100_000_000 + (99_999_999 - elapsed_seconds_since_event_start)
```""",
        "- **追问：千万级以上超大榜单（如全服总榜），单个亿级 ZSet Key 会直接成为超巨 BigKey 打死单分片怎么分拆？** 划分**分数段桶分片统计**（例如 `[0~1000)`、`[1000~5000)` 各建独立桶与实时总人数统计计数器），日常只需重点高频更新排最顶层前 1 万名所在的那个精锐活跃小桶，低分段只查分桶偏移区间估算即可彻底解放集群瓶颈！",
    ),
    "curated://sys-im-push-architecture": (
        3.1, 3,
        "高并发即时通讯（IM）痛点在于“弱网反复闪断如何确保百万消息**绝不丢失、绝不重复、绝不乱序**”：采用 **Gateway 长连接网关层（Netty 千万连接承载）+ 全局分布式接入会话路由表（Redis 记录 UID -> 所在 Gateway 机器IP）+ 客户端与服务端双层 ACK + 基于单会话严格单调递增 `SeqId` 落盘时序库结合**实现铁打不变的高可靠通信！",
        """```text
IM 不丢不重不乱序铁三角（必须精准背出）：
1. 不丢失（双端 ACK + 离线信箱）：发方等网关回 ACK 未到重发；网关投给收方等待回发业务层 ACK 才确认删去“待收未确认区”，对手关机掉网直接先存异步离线信箱等重连一次性按序推回！
2. 不重复（全局客户端唯一 `client_msg_id`）：在弱网重试发送同一句话时靠后台和接收端本地 SQLite 按 `client_msg_id` 唯一去重拦截决不重弹两回！
3. 不乱序（单会话严格单调 `server_seq`）：千万不要靠发信端本地错乱的手机时间排序！一切全收拢进后台单一会话协调分派递增 seqId（101, 102, 103...），收方手机发现收到 101 直接跳到了 103，先悄悄缓存等补拉回 102 再并排显示！
```""",
        "- **追问：如果是容纳了 5000 人的超高活跃微信/粉丝大群，一个人在群里发了一句“抢红包了”，后台难道要把消息复制写入 5000 个人的离线邮箱吗？** 绝对不用笨写放大（Write Amplification）！**“大群聊必走写扩散改读扩散（群消息统一单写 1 份存入群公用信箱），只向在线且正活跃成员推一句轻指令增量提示（Sync Notify），成员自己带各自本地读游标 `last_read_seq` 去公用大信箱顺滑翻页拉最新增量”**！",
    ),
    "curated://sys-multi-level-downgrade": (
        3.2, 3,
        "系统级高可用架构遵循“防雪崩核心铁律：不把依赖局部故障传遍整棵树”——靠**限流护航入口 -> 舱壁模式线程池隔离（防非核心评论拖垮核心交易线程）-> 熔断器断尾自保（Half-Open 试探恢复）-> 有损降级兜底静态直出**以及**单元化/两地三中心异地多活**消除单机房光缆挖断系统全军覆没危机！",
        """| 防雪崩四大核心支柱 | 工程落地典型设计 |
|---|---|
| 舱壁隔离 (Bulkhead) | 如评论查询服务、积分推荐模块分别切走极小固定独立线程池/信号量；就算推荐挂绝不会占满结算订单线程池！ |
| 熔断降级 (Circuit Breaker) | 统计窗口内报错/慢响应飙超 50% -> **Open 打开状态拒绝真调**，毫秒快速返预设降级默认值（如推荐页切走本地热门榜单）；等 10s 后进半开试探，健康再恢复闭合！ |
| 异地多活关键痛点 | 数据库跨省物理光速距离决定延时起跳 > 30ms（强全局一致跨省事务彻底写不动！）-> 核心靠**按用户归属划分“逻辑单元（Cell / Sharding by UID 机房绑定路由）”**：上海用户永远直打上海机房全套闭环，深圳永远去深圳单元，异地之间只异步双向抄送对账备灾！ |""",
        "- **追问：什么是核心系统的“降级演习（混沌工程 Chaos Engineering）”，在双十一之前常怎么压？** 在生产非高峰甚至全链路压测直接人为在受控范围故障注入：随机拔掉某非核心服务网线、往推荐接口故意加 3 秒超时延迟、或停掉单条缓存分片，真实检验自动降级兜底页、熔断告警与线程池隔离有没有真的按预设接管保住主交易不挂！",
    ),
    "curated://sys-distributed-config-lock-mq-combo": (
        3.3, 3,
        "设计高并发千万级优惠券领用核销架构，核心重灾区在**防总量超发、防并发刷出“一人多领”、防核销一券多用**与避免海量无索引发券写库拖死数据库：依赖 **Redis Lua 预扣券总配额 + 同活动每用户 `Hash/Set` / Lua 单人限领拦截 + MQ 异步落发券明细流水**，并采用 **DB 主键/唯一键与核销乐观状态机**压阵。",
        """```text
千万级优惠券不超发、防多人连抢四步架构设计：
1. 领券前端与风控拦截：检验账号实名等级与单日领频限流防羊毛党机器刷接口。
2. Redis 原子抢资格核心（单段 Lua 搞定）：
   检查总余量 Key (`coupon:stock:{actId} > 0`) 且 个人已领计数 (`coupon:user:{uid}:{actId} < max_limit`) -> 同刻扣减库存在 Redis 递增个人占位。
3. MQ 异步入库发券：抢到即向 MQ 扔消息，后台 Consumer 异步 `INSERT INTO user_coupon (..., UNIQUE(user_id, act_id, seq_no))` 持久化并返给前端。
4. 核销防并发展现唯一一致性：下单锁券校验与核销务必直接靠数据库状态机 CAS：`UPDATE user_coupon SET status='USED', order_id=? WHERE id=? AND user_id=? AND status='UNUSED'`（单靠外部缓存不保底最终钱款核销！）。
```""",
        "- **追问：要是遇到那种亿级超级大促全网统一送 1 亿张“全场通用立减 5 元现金券”，难道要一次性向 MySQL `user_coupon` 插 1 亿行，或者 Redis 里给每人建一亿个计数键吗？** 对这种全员无差别普惠大券，根本不用提前预发给每人 insert 一亿行废表！**直接采用“懒派发 / 活动规则模板态”**：只要后台建立 1 条全场券模板规则记录，等哪个真用户真正走进结算收银台准备实际领用下单的一刹那，现场才懒触发检查规则并发放与瞬时核销！",
    ),
    "curated://sys-scan-qrcode-login": (
        2.5, 2,
        "PC 网页二维码扫码登录的本质是“**未登录桌面端持有匿名临时 `qr_id` 不断确认 -> 已持有效长期登录态 Token 的移动端 App 扫描并替其完成身份背书绑定签发新 PC 端票据**”；完整闭环严密流转：**生成待扫描(`PENDING`) -> 手机扫码锁住(`SCANNED` 并防被别人抢二次扫) -> 手机点确认授权(`CONFIRMED` 下发临时换取态凭据) / 超时作废(`EXPIRED`)**！",
        """```text
扫码安全防篡改与状态流转闭环（重点防偷换二维码与拦截）：
1. PC 打开页面向后台申请一个 2 分钟过期且带随机签名加密串的 `uuid`，存入 Redis (`qr:{uuid}` = `{status: PENDING}`)，界面展示并开启轮询（或短时挂起长轮询 / WebSocket 收推送）。
2. 已登录 App 扫一扫识别出 `uuid`，带自己本身合法的 `App-AccessToken` 请求确认扫中 -> 后台把态改 `SCANNED` 并记录扫描人初步头像回传让 PC 显示“已扫，待手机确认”。
3. 手机用户点“确认登录” -> 后台核验手机 Token 真伪，生成 PC 专属独立新 Token 写回该状态变成 `CONFIRMED` -> PC 端下一次查询拿到认证成功随即完成跳转登录并顺手销毁该 `uuid` 防复用！
```""",
        "- **追问：高阶安全考题：如果黑客恶意偷偷把别人电脑屏幕上正在等待的登录二维码截图，诱导另一受害者用自己手机扫了进去（中间人钓鱼偷袭），系统在体验和协议上怎么尽可能防御风险？** 1) App 端弹出确认页必须显著醒目标出“准备登录目标机器所在城市 IP（如上海/异常异地风险红字提示）、系统浏览器与设备指纹”让受害人立刻生疑；2) 二维码严格压低生命时长（如仅 60 秒自动失效切换新码）；3) 极其重要敏感业务额外要求扫完在移动端输二次密码/人脸才下发确认！",
    ),
    "curated://sys-delay-order-timeout": (
        3.5, 4,
        "电商 30 分钟超时自动关单推荐架构：**RocketMQ 任意精准延时消息 / 时间轮调度**（绝不依赖每分钟强扫百万全表的定时任务，也不靠易丢事件的 Redis Key 过期通知！）。难点在“**第 29 分 59.999 秒用户恰好成功付款，与定时任务触发超时关单碰撞**”——标准解法：全链路靠数据库基于**严格单调条件流转状态机**加锁裁决，并建立支付网关与业务端互相兜底（支付成功撞上已关单则自动原路发起全额退款或挽回激活）！",
        """```text
支付撞上超时关单终极破局流程（工程零丢钱铁则）：
1. 关单任务触发执行：`UPDATE orders SET status='CLOSED' WHERE order_id=? AND status='UNPAID'`。
   - 若影响行数=1（关单成功）且接着恰好同时外部微信/支付宝异步回调成功到达 -> 支付回调接口调 `UPDATE orders SET status='PAID' WHERE order_id=? AND status='UNPAID'` 受影响行数为 0！
   - **此时支付回调明确探测出这单刚刚已经关单了！** 二话不说立刻发起一笔**关单前向支付渠道二次查询核对并自动原地发起原路退全款（或发通知转人工异常退款单处理）**，绝对不允许系统吞了用户真钱却白白显示已取消！
```""",
        "- **追问：关单执行前为什么最好还要去调用微信/支付宝的官方查单接口 confirm 一遍状态才能放心真正去关单并释放库存？** 极大概率在 29分58秒 用户其实真把钱交给了微信，只是那条异步 Webhook 回调因为网络波动卡晚了 3 秒才走到你服务器！如果系统关单前主动多发一次 Query API 确认对方已真实扣过钱就直接替用户补标“已支付”并顺畅发货，不仅省了一通白忙退款投诉还能完美成交订单一笔大单！",
    ),
    "curated://sys-logging-audit-system": (
        2.3, 1,
        "亿级全平台日志采集审计必须摆脱早期直推 Logstash 耗尽业务机 CPU 的笨路子：经典采用 **`Filebeat`（极轻 Go 采集守护监控磁盘文件顺着读取断点） -> `Kafka`（抗住万台并发峰值暴击与解耦下游） -> `Flink / Logstash` 清洗脱敏结构化字段 -> 写入 `Elasticsearch` (热数据全文正则检索近 7 天) 或极度省空间十倍的 `ClickHouse / SLS` (亿级聚合分析低成本落盘冷存)**！",
        """| 采集/存储环节点 | 选型取舍与架构防护 |
|---|---|
| 边缘节点采集 | 选 **Filebeat / Vector** (内存占仅几十 MB 零侵入业务应用直接监听滚动日志文件)，彻底避开业务 JVM 直接走 TCP 打日志网络卡堵死业务线程！ |
| 缓冲与清洗层 | 加 Kafka 削峰填谷：万一大促夜间突然异常狂报亿级报错日志，Kafka 稳稳兜住避免直接打死下游脆弱的 ES 集群！ |
| 存储冷热分层 | 近 7~14 天高频查错进 **Elasticsearch**（按天建 Rollover 索引到期即直接整块 `DROP Index` 零碎片删库）；超低查询频次极大数据审计进 **ClickHouse / OSS 对象存储 Parquet** 省成本 **80%+**！ |""",
        "- **追问：如果在采集链路上某台业务服务器突然因为意外狂刷 `NullPointerException` 一秒产出十万条相同报错日志导致磁盘被自己写爆，怎么加防护栏？** 1) Logback / Log4j2 必须配置基于日期与大小双上限的 `SizeAndTimeBasedRollingPolicy` 并限制 **`totalSizeCap`（比如单机日志封顶总和 10GB 自动抹最老文件）**绝不允许撑爆物理磁盘拖垮服务；2) Filebeat 加限速发往 Kafka 与敏感核心字段（手机号/身份证/银行卡号）脱敏过滤正则。",
    ),
}
