"""Java Core / JVM / JUC / Spring 74 题星级标定与深度补充内容映射表。

归属赛道：
- ``java_backend``（对应 ``top200_java_core.py`` 中的 74 道 Java 基础、JVM、JUC 并发与 Spring 微服务题目）。

数据结构字段说明（``CORE_DEEP_SPECS`` 字典）：
- 键（``str``）：对应题目的 ``source_ref``（如 ``"curated://java-hashmap-17-18"``）。
- 值（5 元组 ``tuple[float, int, str, str, str]``）：
  1. ``base_weight`` (float): 校准后的基础重要度权重（1.0 ~ 5.0）。
  2. ``recent_freq`` (int): 校准后的近期面经出现频次。
  3. ``summary`` (str): 一句话核心结论（将重构为四段式答题第一段）。
  4. ``code_or_table`` (str): 关键源码、JVM 参数或版本对比表（重构为“关键实现与参数对照”小节）。
  5. ``followup_extra`` (str): 大厂连环追问与并发/GC 踩坑核对要点（追加至“面试官连环追问与工程兜底”小节）。

调用关系：
- 由 ``backend/app/interview/top200_deepening.py`` 合并进 ``DEEP_SPECS_200``，供 ``seed_data.py`` 聚合时执行星级校准与四段式内容重构。
"""

from __future__ import annotations

# (base_weight, recent_freq, summary, code_or_table, followup_extra)
CORE_DEEP_SPECS: dict[str, tuple[float, int, str, str, str]] = {
    "curated://java-hashmap-17-18": (
        5.0, 18,
        "JDK 1.8 采用数组 + 链表 + 红黑树与尾插法，以树化阈(8/64)退化阈(6)兼顾查询退化与并发死链规避。",
        """| 维度 | JDK 1.7 | JDK 1.8 |
|---|---|---|
| 底层结构 | 数组 + 单向链表 | 数组 + 链表 + 红黑树 |
| 插入方式 | 头部插入（并发易成环死链） | 尾部插入（保持顺序不成环） |
| Hash 扰动 | 4 次位运算 + 5 次异或 | `(h = key.hashCode()) ^ (h >>> 16)` |
| 扩容重算 | 全部重新 `indexFor` | `(e.hash & oldCap) == 0` 决定原地或 `+ oldCap` |""",
        "- **追问：为何转红黑树前还要求桶数组长度 >= 64？** 数组较小时碰撞往往源于容量过小而非 Hash 退化，优先 `resize()` 成本远低于维护红黑树旋转与树节点（`TreeNode` 占用约为普通 `Node` 两倍）。",
    ),
    "curated://java-string-immutable": (
        4.3, 8,
        "String 通过 `private final` 字符数组与类 `final` 禁止子类篡改，保障字符串常量池复用、Hash 缓存及安全校验。",
        """```java
// JDK 9+ Compact Strings：按内容动态选择 LATIN1（1字节）或 UTF16（2字节）
public final class String {
    private final byte[] value;
    private final byte coder; // 0 = LATIN1, 1 = UTF16
    private int hash;         // 惰性缓存 hashCode，HashMap Key 直接 O(1) 读取
}
```""",
        "- **追问：`String.intern()` 在 JDK 6 vs JDK 7+ 差异？** JDK 6 将字符串字面量复制到永久代常量池；JDK 7+ 常量池移至堆中，`intern()` 若堆已有对象则只记录堆引用，显著降低重复创建开销。",
    ),
    "curated://java-equals-hashcode": (
        4.1, 7,
        "散列集合先比对 `hashCode` 定位桶位再调 `equals` 判等；只重写 `equals` 会导致逻辑相等对象因哈希不同而丢失。",
        """```java
@Override
public boolean equals(Object o) {
    if (this == o) return true;
    if (!(o instanceof User that)) return false;
    return Objects.equals(id, that.id);
}
@Override
public int hashCode() { return Objects.hash(id); }
```""",
        "- **追问：可变字段参与 `hashCode` 会有何线上事故？** 对象放入 `HashMap`/`HashSet` 后若修改该字段，`hashCode` 变化会导致后续 `get()`/`remove()` 算错桶下标，彻底检索不到且产生内存泄漏。",
    ),
    "curated://java-dynamic-proxy": (
        4.5, 10,
        "JDK 动态代理基于接口实现与 `InvocationHandler` 反射调度，CGLIB 基于 ASM 继承目标类生成子类字节码；Spring Boot 2+ 默认优先使用 CGLIB。",
        """| 特性 | JDK 动态代理 | CGLIB 动态代理 |
|---|---|---|
| 生成方式 | 实现目标接口 + `Proxy.newProxyInstance` | ASM 生成目标类的子类覆盖方法 |
| 限制 | 必须至少实现一个接口 | 无法代理 `final` 类与 `final/private` 方法 |
| JDK 17+ | 开箱可用 | 深度反射部分包需模块参数，FastClass 机制需注意 |""",
        "- **追问：为什么同类内部 `this.methodB()` 调用不会走 AOP 代理？** 代理逻辑织入在代理壳对象（Proxy）上，内部 `this` 指向原始目标对象，绕过了代理拦截器；需通过 `AopContext.currentProxy()` 或拆分 Service 解决。",
    ),
    "curated://java-reflection-annotation": (
        3.4, 4,
        "反射通过运行时解析 `Class` 元数据动态访问成员，牺牲 JIT 内联优化与访问检查换取 IoC/ORM 框架通用解耦能力。",
        """```java
Method m = UserService.class.getDeclaredMethod("find", Long.class);
m.setAccessible(true); // 跳过语言访问检查，可触发高频 Inflation(>15次) 动态字节码生成优化
Object res = m.invoke(service, 42L);
```""",
        "- **追问：Spring 如何降低启动期反射耗时？** 结合 ASM/字节码元数据预扫描（`ClassReader` 不触发类初始化）、ReflectionUtils 缓存 Method 句柄与 Spring AOT 编译期生成反射注册代码。",
    ),
    "curated://java-generics-erasure": (
        3.2, 3,
        "Java 泛型在编译期完成类型安全校验并擦除为上界类型（默认 `Object`），继承体系中由编译器插入强转与 Bridge Method 维持多态。",
        """```java
// PECS 原则：Producer Extends（只读协变），Consumer Super（只写逆变）
public static <T> void copy(List<? super T> dest, List<? extends T> src) {
    for (T item : src) dest.add(item);
}
```""",
        "- **追问：运行时完全拿不到泛型参数吗？** 局部变量被擦除，但父类继承的泛型（如 `TypeReference<List<User>>`）与字段声明仍保留在字节码 `Signature` 属性中，可通过 `ParameterizedType` 反射提取。",
    ),
    "curated://java-arraylist-linkedlist": (
        3.5, 4,
        "`ArrayList` 依赖连续数组支持 `O(1)` 随机访问与 `1.5x` 扩容；`LinkedList` 双向链表节点内存翻倍且缓存不友好，工程中几乎全场景不如 `ArrayList`/`ArrayDeque`。",
        """| 操作 | ArrayList | LinkedList |
|---|---|---|
| 随机访问 `get(i)` | `O(1)` (`RandomAccess`) | `O(n)` 折半遍历 |
| 尾部追加 `add(e)` | 均摊 `O(1)`，扩容 `Arrays.copyOf` | `O(1)`（每次新分配 `Node`） |
| 空间占用 | 连续数组，CPU L1 预取友好 | 每节点额外前后双指针对象头 |""",
        "- **追问：`Arrays.asList` 返回的 List 为什么不能 `add/remove`？** 它返回的是 `Arrays$ArrayList` 静态内部类而非 `java.util.ArrayList`，底层直接包装原数组且未重写 `add`/`remove`，调用直接抛 `UnsupportedOperationException`。",
    ),
    "curated://java-integer-cache-bigdecimal": (
        3.1, 3,
        "Integer 默认缓存 `-128 ~ 127` 常量对象，金融金额与精确计数必须禁止 `double` 改用字符串构造的 `BigDecimal`。",
        """```java
// 正确：字符串构造 BigDecimal 防止二进制浮点误差传递
BigDecimal price = new BigDecimal("0.10");
BigDecimal tax = price.multiply(new BigDecimal("0.06")).setScale(2, RoundingMode.HALF_UP);
// 判等用 compareTo() == 0，不用 equals()（equals 要求 scale 标度也一致）
```""",
        "- **追问：为何不能用 `new BigDecimal(0.1)`？** 字面量 `0.1` 在传入前已被 IEEE-754 转为精确度损坏的二进制近似值 `0.10000000000000000555...`，必须传入字符串或 `BigDecimal.valueOf(double)`。",
    ),
    "curated://java-interface-abstract": (
        2.3, 1,
        "抽象类表达 `is-a` 共性状态与模板复用，接口表达 `can-do` 能力契约且支持多实现；JDK 8+ 增强了默认与静态方法但依然无实例字段。",
        """| 对比项 | Interface | Abstract Class |
|---|---|---|
| 继承限制 | 类可多实现，接口可多继承 | 单继承 |
| 状态字段 | 仅 `public static final` 常量 | 允许普通实例字段与构造器 |
| JDK8~17 演进 | `default`、`static`、`private` 方法；可配合 `sealed` | `sealed abstract class ... permits ...` |""",
        "- **追问：`default` 方法发生多接口菱形冲突怎么办？** 编译器强制实现类重写该方法，内部可用 `InterfaceA.super.foo()` 显式指定委派目标。",
    ),
    "curated://java-deep-shallow-copy": (
        2.0, 1,
        "浅拷贝仅复制基本字段与引用指针，深拷贝递归克隆全部引用对象图；高频大对象复制推荐编译器生成代码的 MapStruct。",
        """| 复制方式 | 拷贝深度 | 性能与工程建议 |
|---|---|---|
| `Object.clone()` 默认 | 浅拷贝 | 需逐层 `clone()`，维护繁琐已过时 |
| `BeanUtils.copyProperties` | 浅拷贝 | 反射内省较慢，Spring 版/Apache 版参数顺序相反易踩坑 |
| MapStruct | 编译期字节码直接 getter/setter | **零反射**，可配置自定义深拷贝映射方法 |""",
        "- **追问：序列化深拷贝需要注意什么？** 传统 Java `ObjectOutputStream` 耗时且需全链路 `Serializable`；若用 JSON 序列化需注意精度丢失、`LocalDateTime` 格式与泛型擦除问题。",
    ),
    "curated://java-fail-fast-safe": (
        3.2, 3,
        "Fail-Fast 通过结构修改计数 `modCount` 迅速暴露并发修改异常；Fail-Safe 基于底层副本快照遍历允许边改边读但存在弱一致性。",
        """```java
// 正确：使用 Iterator.remove()（会同步更新 expectedModCount）或 removeIf()
Iterator<String> it = list.iterator();
while (it.hasNext()) {
    if ("invalid".equals(it.next())) it.remove();
}
```""",
        "- **追问：`CopyOnWriteArrayList` 遍历时发生写入能看到新元素吗？** 不能，迭代器持有创建瞬间的数组快照引用，后续写入会复制出新数组，因此表现为弱一致性。",
    ),
    "curated://java-treemap-linkedhashmap": (
        3.3, 4,
        "`LinkedHashMap` 在 HashMap 基础上维护全集双向链表实现插入序或访问序（`O(1)` LRU）；`TreeMap` 基于红黑树按键排序支持区间检索。",
        """```java
// 极简线程不安全版 O(1) LRU：accessOrder = true 开启访问重排
Map<Integer, Integer> lru = new LinkedHashMap<>(16, 0.75f, true) {
    @Override
    protected boolean removeEldestEntry(Map.Entry<Integer, Integer> eldest) {
        return size() > 1000;
    }
};
```""",
        "- **追问：`TreeMap` 对 Key 有何硬性要求？** Key 必须实现 `Comparable` 接口或在构造时传入 `Comparator`，否则插入即抛 `ClassCastException`（且不支持 `null` Key）。",
    ),
    "curated://java-spi-mechanism": (
        3.0, 2,
        "Java SPI 通过读取 `META-INF/services/` 配置文件并利用 `Thread.currentThread().getContextClassLoader()` 打破双亲委派实现插件动态加载。",
        """```text
标准 JDK SPI 痛点：ServiceLoader 一次性反射实例化全部配置类，无法按需获取或注入依赖。
Spring Boot 3：读取 META-INF/spring/org.springframework.boot.autoconfigure.AutoConfiguration.imports + @Conditional 按需装配。
Dubbo SPI：KV 键值对按 name 按需实例化 + 自适应 @Adaptive + IoC/AOP 包装。
```""",
        "- **追问：JDBC `DriverManager` 为什么必须用线程上下文类加载器？** `DriverManager` 在 `rt.jar` 由 Bootstrap 加载，无法反向加载厂商在 AppClassLoader 中的驱动实现，故委派 `TCCL` 绕过双亲委派。",
    ),
    "curated://java-io-nio-netty": (
        4.0, 7,
        "BIO 阻塞一请求一线程，NIO 基于非阻塞 Channel + Direct Buffer + Selector 多路复用实现单线程调度万级连接，Netty 在此基础上封装主从 Reactor 线程模型与零拷贝。",
        """| 模型 | 线程阻塞行为 | 典型核心组件 | 适用场景 |
|---|---|---|---|
| BIO | Read/Accept 双阻塞 | `ServerSocket` | 连接数 < 1000 简单短连接 |
| NIO | Selector 事件驱动非阻塞 | `Buffer`/`Channel`/`Selector` | 高并发万级长连接（IM、网关、RPC） |
| AIO | 内核完成后回调通知 | `AsynchronousSocketChannel` | Windows IOCP 原生支持，Linux 模拟提升有限 |""",
        "- **追问：Netty 如何做到零拷贝？** 1) 堆外 `DirectByteBuf` 省去 JVM 堆到内核 Copy；2) `CompositeByteBuf` 逻辑聚合切片不合并内存；3) `FileRegion` 底层调用 `sendfile` 系统调用。",
    ),
    "curated://java-exception-hierarchy": (
        2.0, 1,
        "Throwable 分 Error 与 Exception；受检异常强制捕获易污染接口，业务开发优先使用自定义 RuntimeException + `@RestControllerAdvice` 统一兜底。",
        """```java
// try-with-resources 编译后自动生成 finally + addSuppressed 保留主异常不被覆盖
try (Connection conn = ds.getConnection();
     PreparedStatement ps = conn.prepareStatement(sql)) {
    return ps.executeQuery();
}
```""",
        "- **追问：异常实例化为什么昂贵？** 默认构造函数会调用 `fillInStackTrace()` 抓取当前线程完整调用栈；高频预期内风控拦截应重写此方法返回 `this` 避免无谓栈抓取。",
    ),
    "curated://java-stream-lambda": (
        2.4, 1,
        "Lambda 并非编译为匿名内部类，而是借助字节码 `invokedynamic` + 运行时生成轻量实现；`parallelStream` 默认共用全局 `ForkJoinPool.commonPool()` 须严防 IO 阻塞。",
        """```java
// 危险：IO 型任务混用默认公共池会拖垮同进程所有并行流与 CompletableFuture
// 正确：CPU 密集独立大计算可并行；含 DB/RPC 调用必须传专用 Executor
CompletableFuture.supplyAsync(() -> rpcClient.query(), ioBizExecutor);
```""",
        "- **追问：Lambda 为什么要求捕获的局部变量必须是 `final` 或 `effectively final`？** 局部变量存在栈帧随时销毁，Lambda 实际拷贝了值的副本到堆对象；禁止改写是为了消除内外修改不同步的幻觉。",
    ),
    "curated://java-blockingqueue-compare": (
        3.4, 4,
        "四大阻塞队列在锁粒度、内存结构与容量边界截然不同，选错无界队列是线上 `ThreadPoolExecutor` 触发 OOM 的头号诱因。",
        """| 队列 | 底层与锁设计 | 边界特性 | 典型用途 |
|---|---|---|---|
| `ArrayBlockingQueue` | 数组 + 单把 `ReentrantLock` | **强有界**，可选公平锁 | 严格背压与内存可控线程池 |
| `LinkedBlockingQueue` | 链表 + **put/take 双锁分离** | 默认 `Integer.MAX_VALUE` 无界风险 | 吞吐优先，构造时必传容量 |
| `SynchronousQueue` | 无容量直接交接（Cas/DualStack） | 容量=0，不存任务 | `CachedThreadPool` 瞬时并发 |
| `DelayQueue` | `PriorityQueue` 小顶堆 | 无界，仅到期可出队 | 单机定时关闭/延迟重投 |""",
        "- **追问：`LinkedBlockingQueue` 为什么吞吐比 `ArrayBlockingQueue` 常更高？** 它分离了 `putLock` 与 `takeLock`，允许生产者入队与消费者出队真正并行，仅在计数变更时用 `AtomicInteger` 同步。",
    ),
    "curated://java-virtual-threads": (
        3.5, 4,
        "JDK 21 虚拟线程（M:N 调度）将阻塞切换成本从内核线程 1MB 栈降至 KB 级 Continuation 挂起，用同步写法即可撬动百万级并发 IO。",
        """```java
// JDK 21 推荐：每任务一个虚拟线程，严禁再用池化限制虚拟线程并发
try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
    executor.submit(() -> httpClient.send(req, BodyHandlers.ofString()));
}
// 注意：JDK 21~23 中在 synchronized 块内阻塞 IO 会导致 Carrier Thread Pinning，应改用 ReentrantLock
```""",
        "- **追问：虚拟线程适合 CPU 密集型计算吗？** 不适合。它不增加底层物理核数，只会通过极低上下文挂起成本放大 IO 阻塞期间的载体线程利用率；JDK 24 JEP 491 已解决 `synchronized` 固定载体线程问题。",
    ),
    "curated://java-overloading-overriding": (
        1.2, 0,
        "重载是编译期静态分派（参数列表不同），重写是运行时动态分派（签名相同遵循两同两小一大）；构造器与 `static/private/final` 方法不可重写。",
        """| 维度 | 重载（Overload） | 重写（Override） |
|---|---|---|
| 绑定阶段 | 编译期静态分派（看声明类型） | 运行期 `invokevirtual` 动态分派（看实际实例） |
| 方法签名 | 同名、参数类型/个数/顺序必不同 | 方法名与参数列表完全一致 |
| 返回值与异常 | 返回值可不同，对重载判定无影响 | 返回值/抛出受检异常 <= 父类，访问权限 >= 父类 |""",
        "- **追问：父子类字段也会被多态重写吗？** 不会，Java 字段不存在动态多态（只有隐藏 Hiding），通过父类引用访问字段恒读父类定义。",
    ),
    "curated://java-priorityqueue-heap": (
        2.1, 1,
        "`PriorityQueue` 基于数组完全二叉树（小顶堆）实现 `O(log N)` 入队出队与 `O(1)` 取极值，但非线程安全且不保证遍历顺序。",
        """```java
// 经典海量数据 Top-K（求最大的 K 个数，维护容量 K 的小顶堆，时间复杂度 O(N log K)）
PriorityQueue<Integer> minHeap = new PriorityQueue<>(k);
for (int x : nums) {
    if (minHeap.size() < k) minHeap.offer(x);
    else if (x > minHeap.peek()) { minHeap.poll(); minHeap.offer(x); }
}
```""",
        "- **追问：并发环境优先队列替代方案？** 使用基于跳表的无界非阻塞队列 `PriorityBlockingQueue`（注意无界导致内存风险），或在业务上通过 `ScheduledThreadPoolExecutor` 的内部 `DelayedWorkQueue` 实现延迟排序。",
    ),
    "curated://jvm-gc-g1-zgc": (
        4.9, 16,
        "GC 演进核心是用空间换停顿可控：CMS 并发清理易碎片化并退化 SerialOld；G1 分区增量混合回收可控 STW；ZGC 通过染色指针与读屏障实现亚毫秒级极低停顿。",
        """| 收集器 | 堆管理 | STW 量级 | 核心技术 |
|---|---|---|---|
| CMS | 分代连续空间（老年代并发清除） | 数十~数百 ms（退化秒级） | 增量更新 + 易产生碎片 |
| G1 | 等大 Region + Remembered Set | 可控停顿（`-XX:MaxGCPauseMillis=200`） | SATB 原始快照 + 局部复制整理 |
| ZGC (JDK21分代) | 动态 Page + 无物理边界 | **< 1ms**（与堆大小解耦） | 染色指针（Colored Pointers）+ 读屏障 |""",
        "- **追问：ZGC 为什么能做到并发转移（Relocation）几乎不 STW？** 业务线程读取到携带旧地址标记位的染色指针时，触发轻量级**读屏障（Load Barrier）**慢路径立即自愈转发并修正指针（Self-Healing），无需全局暂停。",
    ),
    "curated://jvm-memory-areas": (
        4.4, 9,
        "线程私有区（程序计数器、虚拟机栈、本地方法栈）随线程消亡无 GC；线程共享区（堆、元空间）承接对象实例与类元数据存储，直接内存受 `DirectByteBuffer` 管理。",
        """| 区域 | 线程归属 | 存储内容 | 典型异常 |
|---|---|---|---|
| 虚拟机栈 | 私有 | 栈帧（局部变量表/操作数栈/动态链接/返回地址） | `StackOverflowError` / `OutOfMemoryError` |
| 堆（Heap） | 共享 | 对象实例、数组、JDK7+ 字符串常量池 | `OOM: Java heap space` |
| 元空间 | 共享（本地内存） | Klass 类元信息、字段方法描述、运行时常量池 | `OOM: Metaspace` |
| 直接内存 | 共享（Native） | NIO `ByteBuffer.allocateDirect` 堆外缓冲 | `OOM: Direct buffer memory` |""",
        "- **追问：为什么程序计数器（PC Register）是唯一不会 OOM 的区域？** 它仅固定占用极少字长空间记录当前线程下一条字节码行号（Native 方法为空），随栈帧切换覆写，不动态增长。",
    ),
    "curated://jvm-classloading-parent": (
        4.4, 9,
        "类加载历经加载、验证/准备/解析（链接）与初始化；双亲委派优先委派父类加载器加载以防止核心类篡改和重复加载。",
        """```java
// 破坏双亲委派四大典型：
// 1. SPI 线程上下文类加载器 (JDBC/SLF4J)
// 2. Tomcat WebAppClassLoader：隔离多应用同名不同版本依赖，优先加载自身 /WEB-INF/classes
// 3. OSGi 网状模块化动态热插拔
// 4. 自定义热加载（先卸载旧 ClassLoader 再创建新实例 loadClass）
```""",
        "- **追问：类加载中“准备”和“初始化”对 `static` 赋值有何区别？** `static int a = 123` 在准备阶段仅赋零值 `0`，到初始化 `<clinit>` 才赋 `123`；而 `static final` 基础常量/字面量在准备阶段直接赋 `123`。",
    ),
    "curated://jvm-tri-color-marking": (
        4.1, 7,
        "并发标记期间用户线程修改引用图可能同时触发两个条件导致漏标（白对象被黑对象新引用且灰对象删断其引用）；CMS 用增量更新破坏前者，G1 用 SATB 破坏后者。",
        """| 策略 | 拦截时机 | 解决原理 | 代表收集器 |
|---|---|---|---|
| 增量更新（Incremental Update） | 写后屏障记录黑对象新插入的白引用 | 将黑对象退回灰色，Remark 阶段重新扫描其子图 | CMS |
| SATB（Snapshot At The Beginning） | 写前屏障捕获灰对象即将断开的白引用 | 压入 SATB 队列视同起始快照存活（本轮多保留浮动垃圾待下轮清理） | G1 / Shenandoah |""",
        "- **追问：为什么 G1 选择 SATB 而不是增量更新？** G1 每个 Region 有各自跨区 RSet，SATB 只需关注旧引用删除入栈，Final Remark 时不必像 CMS 那样重新扫描整个老年代黑对象树，效率极高。",
    ),
    "curated://jvm-oom-troubleshoot": (
        4.8, 14,
        "线上排障遵循“先保命留现场、再定位指标、后还原 Dump”；CPU 飙升看 `top -Hp + printf %x + jstack`，OOM 靠启动预设 HeapDump 与 MAT 支配树定位大对象引用链。",
        """```bash
# CPU 100% 标准 4 连命令：
top -Hp <pid>                        # 1. 找到飙升的线程 tid
printf "%x\n" <tid>                  # 2. 转为 16 进制 nid
jstack <pid> | grep -A 30 <nid_hex>  # 3. 检查 DEADLOCK / 死循环 / 狂暴 GC 线程
# 堆泄漏抓取：启动必配 -XX:+HeapDumpOnOutOfMemoryError -XX:HeapDumpPath=/logs/dump.hprof
```""",
        "- **追问：`jmap -dump:live` 为什么千万慎用于生产高流量节点？** 带 `live` 会主动触发一次漫长 Full GC，直接导致线上超时雪崩；应先摘流或直接 `-XX:+HeapDumpOnOutOfMemoryError` 自动导出，或用 Arthas `profiler` 低开销采样。",
    ),
    "curated://jvm-object-layout-tlab": (
        3.2, 3,
        "HotSpot 对象由对象头（MarkWord + 压缩 Klass 指针 + 数组长度）、实例数据与 8 字节对齐填充组成；TLAB 为每线程预划堆小块缓冲区实现无锁极速 `new`。",
        """| 区域（64位开启 `-XX:+UseCompressedOops`） | 字节大小 | 关键信息 |
|---|---|---|
| MarkWord | 8 Byte | HashCode、GC 分代年龄（4bit，最大15）、锁状态标志、线程 ID |
| Klass Word | 4 Byte（未压缩 8B） | 指向元空间中当前类 `InstanceKlass` 元数据 |
| 指针压缩上限 | < 32GB 堆有效 | 将 8 字节指针偏移乘 8 寻址，超过 32GB 压缩失效反而浪费内存 |""",
        "- **追问：如果对象重写了 `hashCode()` 并已计算过，调用 `synchronized` 加锁后 HashCode 存在哪？** 偏向锁被撤销升级轻量级/重量级锁时，MarkWord 原 HashCode 被拷贝保存到线程栈帧的 Lock Record（Displaced Mark Word）或 ObjectMonitor 中。",
    ),
    "curated://jvm-four-references": (
        3.4, 4,
        "强引用永不回收，软引用 OOM 前清理，弱引用下一次 GC 即回收，虚引用仅配合 `ReferenceQueue` 在对象彻底释放前接收异步清理通知。",
        """| 引用类型 | GC 回收时机 | 典型工业案例 |
|---|---|---|
| 强引用 Strong | 可达即不收，宁可 OOM | `Object obj = new Object()` |
| 软引用 Soft | 内存不足即将 OOM 前回收 | 早期图片/局部计算结果内存缓存 |
| 弱引用 Weak | 无论内存充足否，GC 发现即收 | `WeakHashMap`、`ThreadLocalMap$Entry` 的 Key |
| 虚引用 Phantom | 随时可收，形同没有，只接队列通知 | NIO `DirectByteBuffer` 的 `Cleaner` 释放堆外内存 |""",
        "- **追问：为什么不用 `finalize()` 而用虚引用/JDK 9 `Cleaner`？** `finalize()` 会复活对象、执行单线程极慢且无顺序保证，容易阻塞 Finalizer 队列造成 OOM，已被 JDK 18 正式标记弃用。",
    ),
    "curated://jvm-gc-algorithms-cms": (
        3.1, 3,
        "三大基础算法各有取舍：新生代存活少用标记-复制，老年代存活多用标记-整理/清除；CMS 虽追求低停顿但存在 CPU 抢占、浮动垃圾与碎片化四大先天硬伤。",
        """```text
CMS 4 核心步骤（仅针对老年代）：
1. Initial Mark（初始标记，STW）：仅标 GC Roots 直连对象，极快
2. Concurrent Mark（并发标记，与业务并行）：Tracing 全老年代（易产生浮动垃圾与漏标）
3. Remark（重新标记，STW）：修正并发期间变更（增量更新写屏障日志）
4. Concurrent Sweep（并发清除）：就地释放产生内存碎片，需配合 -XX:+UseCMSInitiatingOccupancyOnly
```""",
        "- **追问：JDK 14 为何彻底移除 CMS？** 随着服务器动辄 16G~64G+ 大内存，CMS 单线程退化 SerialOld 的 Full GC 停顿可达数十秒不可控，被默认 G1 和 ZGC 全面替代。",
    ),
    "curated://jvm-gc-roots-promotion": (
        3.5, 4,
        "GC Roots 包含栈帧局部变量、静态引用、常量池引用、JNI 引用及同步锁持有对象；对象经历 15 次（默认）或动态年龄判定达标后晋升老年代。",
        """```text
晋升老年代 4 条核心规则：
1. 年龄达标：默认 MaxTenuringThreshold=15（CMS 默认为 6）。
2. 动态年龄判定：Survivor 中同龄及以上对象体积累计 > Survivor 空间一半（TargetSurvivorRatio），大于等于该年龄者直接晋升！
3. 大对象直入：超过 -XX:PretenureSizeThreshold 或 G1 Humongous（> Region 一半）跳过新生代直接分配老年代。
4. 分配担保：Eden 存活对象过大，Survivor 装不下直接通过担保机制进入老年代。
```""",
        "- **追问：跨代引用（老年代对象引用新生代对象）每次 Minor GC 都要扫全老年代吗？** 不需要，HotSpot 维护 **Card Table（卡表，每 512B 为一卡页）+ 写屏障**，若老年代修改引用指向新生代即把对应卡置为 Dirty，Minor GC 只扫脏卡即可。",
    ),
    "curated://jvm-jit-escape-analysis": (
        2.5, 2,
        "HotSpot 通过分层编译与方法/回边计数器识别热点代码交由 C1/C2 编译本地机器码，配合逃逸分析实施栈上分配、标量替换和锁消除极致提速。",
        """| 优化技术 | 触发前提 | 实际效果 |
|---|---|---|
| 栈上分配 / 标量替换 | 对象未逃逸出方法体 | 把聚合对象拆散为基本数据类型直接分配到栈帧/寄存器，**零 GC 压力** |
| 锁消除 | 同步锁对象仅单线程可见 | 编译期直接抹除无意义加锁指令（如局部 `StringBuffer.append`） |
| 方法内联 | 小热点方法 `< FreqInlineSize` | 消除方法调用压栈开销，是开启后续逃逸分析的基石 |""",
        "- **追问：什么是 JIT 逆优化（Deoptimization）？** 当运行期动态加载新子类打破了早前的“单态调用内联/无逃逸”假设时，JVM 会捕获并在 SafePoint 退回解释执行以保证语义正确。",
    ),
    "curated://jvm-metaspace-oom": (
        2.3, 1,
        "元空间直接消费本地物理内存存放类元数据，默认上限无限易耗尽宿主机内存触发系统 OOM Kill；生产必配 `-XX:MetaspaceSize` 与 `-XX:MaxMetaspaceSize`。",
        """```bash
# 生产容器标准元空间保护参数（务必显式限制上限）
-XX:MetaspaceSize=256m -XX:MaxMetaspaceSize=512m
# 注意：MetaspaceSize 并非初始分配大小，而是触发首次元空间 Full GC 的扩容高水位阈值
```""",
        "- **追问：最容易打爆 Metaspace 的业务 Bug 是什么？** 循环动态创建无缓存的 CGLIB 代理类、Groovy/Aviator 动态脚本未复用 `Script` 实例、频繁构建独立 URLClassLoader。",
    ),
    "curated://jvm-safepoint-stopwatch": (
        2.0, 1,
        "SafePoint 是字节码中允许挂起所有业务线程做精确 GC 扫描的检查点；`int` 计数的超大循环默认无轮询点可能拖慢全体线程等待停顿（长 TTSP）。",
        """| 现象参数 | 诊断含义 | 排查解决 |
|---|---|---|
| `TTSP` (Time To SafePoint) 飙长 | 某个单线程迟迟停不到安全点，卡死其他已暂停线程 | 开启 `-XX:+SafepointTimeout -XX:SafepointTimeoutDelay=500` 定位卡顿线程栈 |
| 大文件 MappedByteBuffer 缺页 | IO/缺页卡在内核态期间线程被计为未达 SafePoint | 减少超大 `counted loop`，尽量改 `long` 索引或升级 ZGC/并发轮询 |""",
        "- **追问：正在做阻塞 IO（如 `Socket.read()`）的线程怎么停下？** 运行原生 JNI 或阻塞挂起的线程处于 **SafeRegion（安全区域）**，出区域恢复执行时若发现全局正处 STW 才自我挂起。",
    ),
    "curated://jvm-arthas-tuning": (
        3.5, 4,
        "Arthas 线上无侵入诊断主打 `dashboard/thread/trace/watch/jad` 五连招；G1 调优核心是严防人为强写 `-Xmn` 破坏停顿自适应预测，合理调整目标停顿时间。",
        """```bash
# Arthas 常用四板斧（无需重启应用）：
thread -n 3 -i 2000                                # 3秒采样CPU占比最高前3线程
trace com.app.OrderService create '#cost > 50'    # 抓耗时超50ms的方法内部逐行瓶颈
watch com.app.OrderService create '{params,returnObj,throwExp}' -x 2  # 动态窥视入参返值
jad --source-only com.app.OrderService             # 反编译确认线上运行代码是否最新包
```""",
        "- **追问：为什么 G1 官方明确反对手工配置 `-Xmn`？** G1 需要根据历史回收耗时动态伸缩新生代 Region 比例以达成 `MaxGCPauseMillis` 目标，锁死 `-Xmn` 会直接剥夺 G1 的自适应停顿控制能力。",
    ),
    "curated://jvm-stringtable-memory": (
        1.5, 0,
        "JDK 7+ 将 StringTable 从永久代迁入堆并支持 GC 回收，可通过 `-XX:StringTableSize` 调大桶容量降低 Hash 冲突；JDK 9 起 Compact Strings 默认省一半内存。",
        """```bash
# 查看字符串常量池分布（排查海量重复 String 占用过多堆内存）
jcmd <pid> VM.stringtable -verbose
# 若大量重复动态长字符串，JDK8 G1 可尝试开启字符串去重（底层共用同一个 char[]）
-XX:+UseStringDeduplication
```""",
        "- **追问：`StringTableSize` 太小会带来什么退化？** 默认仅 60013（JDK 8 早期更小），百万级 `intern()` 会使链表长到数百引发线性比较耗时剧增，并拖慢 YGC 期间 `StringTable` 引用根扫描。",
    ),
    "curated://jvm-memory-leak-cases": (
        3.4, 4,
        "Java 存在 GC 仍可能发生内存泄漏——即“无用对象依然被长生命周期 GC Root 强引用持有”，常见于静态集合、未 `remove()` 的 ThreadLocal 与未关闭资源连接。",
        """| 泄漏高发场景 | 根因引用链 | 排查工具关注点 |
|---|---|---|
| 静态 Map / 无限缓存 | `static Map` 永生持引用 | MAT Dominator Tree Retained Heap 第一大户 |
| 线程池中 `ThreadLocal` | 核心线程永不销毁持有 `Value` | `finally { tl.remove(); }` 强制清理 |
| 连接/流未关闭 & 监听器未注销 | `Connection/EventBus` 列表不断追加 | 检查 `Leak suspects` 与 `try-with-resources` |""",
        "- **追问：如何快速区分线上是“内存太小”还是“真·内存泄漏”？** 观察 Prometheus/GC 日志趋势：若每次 Full GC 后 Old Gen 存活底线（Bottom Baseline）持续单调攀升呈锯齿上坡线，基本实锤存在内存泄漏。",
    ),
    "curated://jvm-g1-tuning-mixed": (
        3.0, 3,
        "G1 频繁退化或长时间停顿多由并发标记太晚（IHOP 过高）导致晋升失败（Evacuation Failure），退化触发单线程 Full GC（JDK 10 起转为并行 Full GC）。",
        """```bash
# G1 核心调优基准参数组：
-XX:+UseG1GC -XX:MaxGCPauseMillis=200
-XX:InitiatingHeapOccupancyPercent=35   # 提前于默认值(45%)触发并发标记，防晋升来不及
-XX:G1HeapRegionSize=16m                # 若平均对象较大，调大 Region 避免轻易变 Humongous
```""",
        "- **追问：巨型对象（Humongous Object）过多会导致什么问题？** 若单个对象超 Region 50% 即划入连续的 Humongous Region 且直接计入老年代占用，哪怕刚朝生夕死也会快速拉爆 IHOP 频繁触发并发标记和碎片化。",
    ),
    "curated://jmm-volatile-cas": (
        4.9, 16,
        "JMM 通过工作内存与主内存抽象规范并发可见性与指令重排序；`volatile` 利用内存屏障保障可见与有序但不保证复合原子性；CAS 无锁自旋常配合版本号防 ABA。",
        """```java
// DCL 单例双检锁为何 INSTANCE 必须加 volatile？
private static volatile Singleton INSTANCE;
public static Singleton getInstance() {
    if (INSTANCE == null) {
        synchronized (Singleton.class) {
            // 禁止 new 分配内存、初始化、赋引用发生指令重排导致半初始化对象暴露
            if (INSTANCE == null) INSTANCE = new Singleton();
        }
    }
    return INSTANCE;
}
```""",
        "- **追问：除了 `AtomicStampedReference` 加版本号，工程上还如何优化高并发 CAS 空转 CPU？** 限制自旋次数后转阻塞、退避休眠（Thread.onSpinWait）或改用分段累加思想的 `LongAdder` 分散写热点。",
    ),
    "curated://threadpool-executors": (
        5.0, 18,
        "线程池以“核心线程 -> 阻塞队列 -> 非核心线程 -> 拒绝策略”漏斗式调度实现线程复用与并发削峰，生产一律禁止使用会触发无界 OOM 的 `Executors` 工厂方法。",
        """```java
ThreadPoolExecutor pool = new ThreadPoolExecutor(
    core, max, 60L, TimeUnit.SECONDS,
    new LinkedBlockingQueue<>(1024),            // 必选有界队列防 OOM
    new NamedThreadFactory("biz-worker"),       // 带语义线程名方便 jstack 定位
    new ThreadPoolExecutor.CallerRunsPolicy()   // 核心业务兜底背压不轻易丢弃
);
// CPU 密集：N + 1；IO 密集：N * (1 + WT/CT) 或结合压测动态配置（DynamicTp）
```""",
        "- **追问：`CallerRunsPolicy` 在高并发接口中可能引爆什么隐患？** 若调用方本身是 Tomcat HTTP 工作线程，耗时任务回退给 Tomcat 线程执行会迅速占满 Web 连接池导致全接口不可用；重要任务可改写策略落库/投 MQ 延时补偿。",
    ),
    "curated://aqs-concurrenthashmap": (
        4.9, 16,
        "AQS 以 `volatile int state` + CLH 双向队列（自旋 + `LockSupport.park`）支撑 ReentrantLock 等并发组件；`ConcurrentHashMap` 1.8 放弃分段锁改用桶头节点 `synchronized` + CAS。",
        """| 组件 | JDK 1.7 设计 | JDK 1.8 设计 |
|---|---|---|
| `ConcurrentHashMap` 锁粒度 | `Segment[]` 继承 ReentrantLock 分段锁 | 单个桶头节点 `synchronized`（桶数增加锁并发度自然放大） |
| 扩容并发协助 | 每段独立扩容无协助 | 多线程 CAS 抢 `transferIndex` 步长 **协同并发迁移** |
| AQS 核心钩子 | `tryAcquire` / `tryRelease` / `tryAcquireShared` | 模板方法模式解耦队列阻塞与资源判定逻辑 |""",
        "- **追问：为什么 `ConcurrentHashMap` 1.8 把桶锁从 ReentrantLock 换回 `synchronized`？** JDK 6+ `synchronized` 已极大优化无开销且每个对象天然内置，不必在每个桶头节点额外继承分配 `ReentrantLock` 节省大量内存。",
    ),
    "curated://juc-synchronized-upgrade": (
        4.5, 10,
        "JDK 6 为减少内核态切换对 `synchronized` 引入“无锁 -> 偏向锁 -> 轻量级锁 -> 重量级锁”单向升级；因高并发撤销开销大，JDK 15 默认禁用偏向锁。",
        """| 锁状态 | MarkWord 存储 | 加解锁代价 | 核心机制 |
|---|---|---|---|
| 偏向锁（JDK15已废弃） | 线程 ID + 偏向标志 | 极低（仅同线程重入） | 发生第二线程竞争需等待 SafePoint 暂停做批量重偏向/撤销，得不偿失 |
| 轻量级锁 | 指向栈帧 Lock Record 指针 | 较快（用户态 CAS 自旋） | 多线程交替短执行，自适应自旋失败立即膨胀 |
| 重量级锁 | 指向堆 C++ `ObjectMonitor` | 较重（内核态 mutex 挂起） | cxq / EntryList / WaitSet 队列管理彻底阻塞与唤醒 |""",
        "- **追问：重量级锁升级能再降级回轻量级吗？** 运行期间原则上不降级（MarkWord 只在 SafePoint 无人持有 Monitor 且满足极少条件时才做极罕见清理，工程视角视作只升不降）。",
    ),
    "curated://juc-reentrantlock-compare": (
        4.2, 8,
        "`ReentrantLock` 在 API 层面扩展了可中断 `lockInterruptibly()`、超时 `tryLock(timeout)`、公平锁开关与多组 `Condition` 精确唤醒队列，底层依托 AQS 实现。",
        """```java
ReentrantLock lock = new ReentrantLock();
Condition notEmpty = lock.newCondition(), notFull = lock.newCondition();
if (lock.tryLock(200, TimeUnit.MILLISECONDS)) {
    try { /* 防死锁超时拿锁临界区 */ } finally { lock.unlock(); }
}
```""",
        "- **追问：公平锁性能为什么远差于非公平锁？** 公平锁不管锁刚释放时当前线程是否正活跃在 CPU 缓存里，强制入队并唤醒队头挂起线程，带来海量额外线程上下文切换开销。",
    ),
    "curated://juc-threadlocal-leak": (
        4.7, 13,
        "`Thread` 独占 `ThreadLocalMap` 以当前 `ThreadLocal` 实例为弱引用 Key（开放寻址线性探测）；因线程池复用使 Value 强引用长存，必须主动 `remove()` 防止内存泄漏与串号。",
        """```java
try {
    UserContext.set(currentUser);
    chain.doFilter(request, response);
} finally {
    UserContext.clear(); // 内部调用 ThreadLocal.remove()，防线程池下一请求读到脏数据或 OOM
}
// 异步线程池传递方案：使用阿里开源 TransmittableThreadLocal (TTL) 包装 Executor
```""",
        "- **追问：为什么 `ThreadLocalMap` 把 Key 设计成弱引用仍无法自动防 Value 泄漏？** GC 清掉了弱引用 Key 变为 `null`，但 `Entry -> Value` 仍被存活工作线程的 `ThreadLocalMap` 强引用死锁着；`set/get` 顺便清理仅限有后续触发。",
    ),
    "curated://juc-completablefuture": (
        4.0, 7,
        "`CompletableFuture` 通过零阻塞异步编排链（`thenCompose/thenCombine/allOf`）并行收敛多路 RPC 结果，核心铁律是**自定义业务隔离线程池**并完善 `exceptionally` 兜底。",
        """```java
CompletableFuture<UserInfo> uF = CompletableFuture.supplyAsync(() -> userRpc.get(uid), bizPool);
CompletableFuture<OrderList> oF = CompletableFuture.supplyAsync(() -> orderRpc.list(uid), bizPool);
CompletableFuture.allOf(uF, oF).orTimeout(500, TimeUnit.MILLISECONDS)
    .thenApply(v -> assemble(uF.join(), oF.join()))
    .exceptionally(ex -> fallbackView(ex));
```""",
        "- **追问：`thenApply` 与 `thenCompose` 核心区别？** `thenApply` 对结果同步映射 `T -> U` 对应 Stream `map`；`thenCompose` 用于串联下一个返回 `CompletableFuture<U>` 的异步任务（扁平化避免嵌套 Future），对应 `flatMap`。",
    ),
    "curated://juc-countdownlatch-cyclicbarrier": (
        3.3, 3,
        "`CountDownLatch` 是线程等待一组异步任务倒计数归零的一次性门闩；`CyclicBarrier` 是多方互等集齐后才齐步跨栏且可 `reset()` 循环复用；`Semaphore` 控制系统总并发许可证槽位。",
        """| 同步器 | AQS 模式 | 复用能力 | 典型落地场景 |
|---|---|---|---|
| `CountDownLatch` | 共享锁减 `state` 至 0 | 一次性消耗 | 微服务聚合页等待多个下游子任务并行结束 |
| `CyclicBarrier` | ReentrantLock + Condition | 自动重置，支持多次屏障 | 压测齐射发令枪、分片汇总对账多阶段同步 |
| `Semaphore` | 共享许可颁发与释放 | 随时动态 `release()` 归还 | 下游数据库连接/第三方昂贵 API 并发限流槽位 |""",
        "- **追问：`CountDownLatch` 等待某个子线程抛异常没调用 `countDown()` 会怎样？** 主线程将永久死等！故 `countDown()` 必须置于 `finally` 且主线程尽量调用带超时版本的 `await(3, TimeUnit.SECONDS)`。",
    ),
    "curated://juc-deadlock-avoid": (
        3.4, 4,
        "死锁源于互斥、请求与保持、不剥夺、循环等待四大必要条件；破局只需强行统一加锁全局有序（锁排序），或通过 `tryLock(timeout)` 及时失败回退。",
        """```java
// 经典转账按账号 Hash/ID 严格升序加锁打破“循环等待”：
int firstId = Math.min(from.id, to.id), secondId = Math.max(from.id, to.id);
synchronized (lockOf(firstId)) {
    synchronized (lockOf(secondId)) { transferMoney(from, to, amount); }
}
```""",
        "- **追问：如果两对象 `System.identityHashCode` 万一发生碰撞怎么防止按序加锁退化？** 引入第三把全局唯一 `tieLock`，当两个对象哈希值完全相同时先抢下 `tieLock` 串行拿锁。",
    ),
    "curated://juc-longadder-atomic": (
        3.2, 3,
        "`AtomicLong` 高并发下全线程拼抢同一根内存地址 CAS 导致大量缓存行失效空转；`LongAdder` 基于 Striped64 思路分散热点到 `Cell[]` 数组分片累加，读时汇总。",
        """| 指标器 | 核心原理 | 适用并发态势 | 数据视图强一致？ |
|---|---|---|---|
| `AtomicLong` | 单 `volatile long value` 全局 CAS | 低中并发争抢 | 强一致（即读写立可见） |
| `LongAdder` | 无争用写 `base`；遇碰撞扩容分片 `Cell[]` 并用 `@Contended` 防伪共享 | 高并发写密集监控埋点/QPS统计 | 弱一致（`sum()` 无全局锁，高并发边改边加仅反映近似值） |""",
        "- **追问：既然 `LongAdder` 快很多，能拿它生成全局唯一自增订单 ID 吗？** 绝对不行，`sum()` 遍历合并瞬间可能有其他线程正改动各分片 `Cell`，并发发号必出现重复或跳过；精确发号需用 `AtomicLong`。",
    ),
    "curated://juc-reentrantreadwritelock-stamped": (
        2.4, 1,
        "读写锁读读共享读写互斥，需严格遵守写锁降级读锁规则；`StampedLock` 引入无锁版本号乐观读（`tryOptimisticRead`）极致提升极少写场景吞吐，但**不可重入也不支持 Condition**。",
        """```java
long stamp = lock.tryOptimisticRead(); // 无锁获取戳记
double curX = x, curY = y;
if (!lock.validate(stamp)) {         // 检查期间是否被写线程改写过
    stamp = lock.readLock();         // 发生写冲突才退化加悲观读锁
    try { curX = x; curY = y; } finally { lock.unlockRead(stamp); }
}
```""",
        "- **追问：`ReentrantReadWriteLock` 为什么只允许写锁降级为读锁，而严禁读锁升级写锁？** 若两个持有读锁的线程同时试图升级为写锁，双方都在死等对方先释放读锁，立刻引发永久死锁。",
    ),
    "curated://juc-thread-lifecycle-wait-sleep": (
        2.5, 2,
        "Java Thread 定义了 NEW/RUNNABLE/BLOCKED/WAITING/TIMED_WAITING/TERMINATED 六种状态；核心差异在于 `sleep` 抱锁睡，`wait` 则必须先拿 Monitor 且会**立即释放锁**入WaitSet。",
        """| 方法 | 所属类 | 是否释放已持有的锁 | 唤醒唤醒方式 |
|---|---|---|---|
| `Thread.sleep(ms)` | `Thread` 静态方法 | **不释放锁** | 到时自动恢复进入 RUNNABLE |
| `Object.wait()` | `Object` 实例方法 | **立即释放锁**入 WaitSet | 另一线程持有同锁调 `notify/notifyAll` |
| `t.join()` | `Thread` 实例方法 | 内部基于 `wait()` 阻塞当前调用方 | 等目标线程结束发通知 |""",
        "- **追问：为什么 `wait()` 必须包在 `while` 循环里检查条件，绝不能只用 `if`？** 存在“虚假唤醒（Spurious Wakeup）”以及多个消费者被同时唤醒后条件已被前一个线程抢先消费更改的竞态风险。",
    ),
    "curated://juc-copyonwritearraylist": (
        2.1, 1,
        "`CopyOnWriteArrayList` 通过加锁写入时完整拷贝新数组再原子的替换数组引用，实现极快无锁读且绝不抛并发修改异常；代价是极高写内存开销与弱一致性。",
        """```java
// 写操作底层伪代码：复制 N+1 长度新数组 -> 改值 -> volatile setArray(newElements)
// 适用黑名单、配置规则、事件监听器列表等“读 99.9% / 写极少”场景
```""",
        "- **追问：为什么高并发电商购物车绝对不能用 `CopyOnWriteArrayList`？** 若列表有几万条元素每次写入全量 `Arrays.copyOf`，极速撑爆 Young Gen 引发频繁 Full GC 卡死。",
    ),
    "curated://juc-locksupport-park": (
        2.2, 1,
        "`LockSupport` 是 JUC 阻塞原语（AQS 内部基石），基于每线程二元许可（Permit 最多为 1）实现线程级精准阻塞与先唤醒后阻塞（`unpark` 先于 `park` 照样有效不卡死）。",
        """| 维度 | `wait / notify` | `LockSupport.park / unpark` |
|---|---|---|
| 前置锁依赖 | 必须在 `synchronized` 同步块内使用 | **无需持有任何对象锁** |
| 调用顺序容错 | `notify` 早于 `wait` 会导致信号丢失永久死等 | `unpark` 可先于 `park`（发放 1 个 Permit） |
| 唤醒精度 | `notify` 随机唤醒 WaitSet 中任意一个 | 直接精准指定唤醒某个特定 `Thread` |""",
        "- **追问：`park()` 在响应中断（`Thread.interrupt()`）后如何表现？** 它会立刻清醒返回且**不抛 `InterruptedException`**（同时保留线程中断标志位 `true`），由上层代码如 AQS 自行检测处置。",
    ),
    "curated://juc-forkjoin-workstealing": (
        1.5, 0,
        "`ForkJoinPool` 针对可拆分递归分治任务设计，各工作线程独立维持双端队列（Deque），空闲线程通过“工作窃取”从忙碌队列尾部偷任务并行消弭负载不均。",
        """```text
本地线程：FIFO/LIFO 对自己队列头部（Top）Push/Pop，利用 CPU 缓存热数据；
闲置线程（Stealer）：从其他忙线程队列另一端底部（Base）CAS 偷取最老的大块任务，天然错开方向减少锁竞争！
```""",
        "- **追问：实际工程还有哪些常用组件内置了 `ForkJoinPool`？** Java 8 `Collection.parallelStream()`、`Arrays.parallelSort()` 以及 `CompletableFuture` 未传自定义池时的默认 `asyncPool`。",
    ),
    "curated://juc-false-sharing": (
        1.3, 0,
        "CPU 以 64 字节缓存行（Cache Line）为单位同步；若两个独立热点变量同处同一行且被不同核心频繁写，引发 MESI 缓存行不断失效回写即伪共享（False Sharing）。",
        """```java
// 解决方案：JDK 8+ @Contended（需 -XX:-RestrictContended 开启，Disruptor/LongAdder Cell 已采用）
// 或手写 7 个 long 填充字段隔离左右热点变量独占独立 64B Cache Line
@jdk.internal.vm.annotation.Contended
volatile long value;
```""",
        "- **追问：LMAX Disruptor RingBuffer 为什么那么快？** 不仅用了无锁 CAS 与环形数组预分配，核心就在 `Sequence` 游标指针前后大量填充了 `p1..p7` `long` 占位符彻底消除生产/消费者指针伪共享。",
    ),
    "curated://juc-concurrenthashmap-size": (
        2.5, 2,
        "`ConcurrentHashMap` 的 `size()` 借助类 `LongAdder` 的 `baseCount + counterCells` 分段累加返回弱一致瞬时近似总数；`computeIfAbsent` 在同桶计算触发递归调用会**陷入死锁**。",
        """```java
// 典型生产 Bug（JDK 8 已确认修复方向但递归同桶依旧致命）：
map.computeIfAbsent("Aa", k -> map.computeIfAbsent("BB", k2 -> 1));
// 当两个 Key hashCode 碰撞落入同一个槽位时，外层持有该桶头节点锁同步执行内层，内层再次抢同一把 Node 锁 -> 自旋/阻塞死锁！
```""",
        "- **追问：如何原子实现多步复合读改写且不锁死？** 单次仅读取并无嵌套更新才用 `computeIfAbsent`；需要外部复杂初始化最好用 `CompletableFuture`/先本地构造后 `putIfAbsent`。",
    ),
    "curated://juc-futuretask-state": (
        1.2, 0,
        "`FutureTask` 内部维护 7 种单向迁移状态机 (`NEW -> COMPLETING -> NORMAL/EXCEPTIONAL/CANCELLED/INTERRUPTED`)，并用无锁 `Treiber Stack` 挂载等待 `get()` 结果的多组线程。",
        """| 取消参数 | 目标任务尚未运行 | 目标任务正在运行中 |
|---|---|---|
| `cancel(false)` | 置位 `CANCELLED` 永不执行 | 允许跑到正常结束，仅 `get()` 抛 `CancellationException` |
| `cancel(true)` | 置位 `CANCELLED` 永不执行 | 向工作线程发送 `Thread.interrupt()` 试图尽早中断停机 |""",
        "- **追问：为何多个线程并发调同一个 `FutureTask.get()` 都可以被唤醒拿返回值？** `FutureTask` 内部用 `WaitNode` 链表存储了所有等待者，任务进入终态完成时遍历该链表调用 `LockSupport.unpark` 逐个放行。",
    ),
    "curated://spring-bean-lifecycle": (
        4.8, 14,
        "Spring Bean 历经“构造实例化 -> 属性注入 -> Aware 感知 -> BPP 前置 -> 初始化 -> BPP 后置(AOP代理产生处) -> 使用 -> 销毁”严密流水线。",
        """```text
完整关键节点顺序（`AbstractAutowireCapableBeanFactory.doCreateBean`）：
1. createBeanInstance (构造器反射实例化)
2. populateBean (@Autowired / @Value 属性填充)
3. Aware 接口回调 (BeanNameAware / ApplicationContextAware)
4. BeanPostProcessor.postProcessBeforeInitialization (@PostConstruct 在此执行!)
5. InitializingBean.afterPropertiesSet() & 自定义 init-method
6. BeanPostProcessor.postProcessAfterInitialization (动态代理 Proxy 真正替换生成在此!)
7. DisposableBean.destroy() & @PreDestroy
```""",
        "- **追问：如果 Bean 既在属性里依赖循环需要提前暴露代理，AOP 是什么时候生成的？** 正常的在步骤 6；若发生循环依赖，`SmartInstantiationAwareBeanPostProcessor.getEarlyBeanReference()` 会提前在三级缓存工厂里提前构造 Proxy 返回。",
    ),
    "curated://spring-circular-dependency": (
        4.7, 13,
        "Spring 依靠三级缓存打破 Setter 注入循环依赖：`singletonFactories` 存放 `ObjectFactory` 延迟生成代理钩子，确保即便有 AOP 动态代理也不会违背单实例全链路一致原则。",
        """| 缓存层级 | Map Name | 存储内容 | 核心作用 |
|---|---|---|---|
| 一级缓存 | `singletonObjects` | 完全初始化完毕的成品 Bean | 直接供外部 `getBean` 复用 |
| 二级缓存 | `earlySingletonObjects` | 半成品原始对象或提前代理对象 | 避免多个循环路径重复多次调工厂产生不同 Proxy |
| 三级缓存 | `singletonFactories` | `() -> getEarlyBeanReference(...)` 工厂 | 延迟决策：无循环依步骤6正常代理；遇循环则提前触发代理解耦 |""",
        "- **追问：为什么构造器注入的循环依赖以及 Prototype 多例 Bean 无法解决？** 构造器传参发生在一级对象实例化之前，连半成品对象指针都还没放进三级缓存；Prototype 不缓存实例无法复用；Spring Boot 2.6+ 已默认全面禁开循环依赖需靠 `@Lazy` 或代码重构解耦。",
    ),
    "curated://spring-transactional-invalid": (
        5.0, 17,
        "`@Transactional` 基于 AOP 代理拦截管理数据库 `Connection` 事务提交回滚，凡绕过代理、方法非 public、异常类型吞没、数据源未托管或传播误配均会导致失效。",
        """| 高发失效情景 | 根本原因 | 工程正确修法 |
|---|---|---|
| 同类 `this.innerMethod()` 自调用 | 没走 Proxy 切面增强逻辑 | 拆到独立 Bean 或注入自身 / `AopContext` |
| 捕获异常未抛出 / 抛出受检异常 | 默认仅对 `RuntimeException/Error` 回滚 | 设置 `rollbackFor = Exception.class` 或主动手动标回滚 |
| 异步新起线程调内部方法 | 事务连接绑定在 `ThreadLocal`，跨线程脱离上下文 | 异步独立开启物理新事务或靠本地消息表最终一致 |
| MyISAM 存储引擎 | 引擎层物理不支持事务 | 统一 InnoDB |""",
        "- **追问：大事务（方法中套 RPC HTTP / 文件上传 + DB 写入）会直接打垮服务吗？** 会！大事务长期霸占数据库连接池和行锁导致接口超时阻塞、主从延迟和 Undo Log 膨胀；铁律是“事务外查、远程调用，紧邻 DB 写操作再用编程式 `TransactionTemplate` 缩小粒度”。",
    ),
    "curated://springboot-autoconfig": (
        4.4, 9,
        "自动装配靠 `@EnableAutoConfiguration` 借助 `AutoConfigurationImportSelector` 加载外部 Starter 中 `.imports` 配置类，并经由 `@ConditionalOnClass/MissingBean` 精准过滤生效。",
        """```java
// Spring Boot 3.x 新规范文件路径：META-INF/spring/org.springframework.boot.autoconfigure.AutoConfiguration.imports
// 装配三板斧：
@AutoConfiguration
@ConditionalOnClass(RedisOperations.class)    // 类路径有引入 Redis 客户端才加载
@EnableConfigurationProperties(MyProps.class) // 绑定 application.yml 配置项
public class MyAutoConfig {
    @Bean @ConditionalOnMissingBean             // 用户未手动自定义覆盖时提供默认兜底
    public MyTemplate myTemplate() { ... }
}
```""",
        "- **追问：Spring Boot 3 和 2.7 在自动装配清单文件上有何重要进化？** 2.7 开始逐步废弃大杂烩的 `META-INF/spring.factories` 并于 3.0 正式强制迁移至独立按需扫描的 `AutoConfiguration.imports`，降低启动无谓解析损耗。",
    ),
    "curated://spring-ioc-aop-basics": (
        4.0, 7,
        "IoC 通过容器接管对象依赖配置实现面向接口解耦，DI 为落地手段；AOP 基于动态代理把鉴权、日志、事务等横切逻辑以切面通知织入业务无侵入。",
        """| 概念 | 工程释义 | 常用场景 |
|---|---|---|
| Aspect / Advice | 切面类与执行时机（Around / Before / AfterReturning / AfterThrowing） | 接口统一切面记录入出参及 `@annotation` 限流幂等 |
| JoinPoint / Pointcut | 允许拦截的方法接入点与 `execution` / `@annotation` 表达式过滤规则 | 精准圈定需要代理拦截的一批 Service |""",
        "- **追问：BeanFactory 和 FactoryBean 有什么本质区别？** `BeanFactory` 是 Spring 最顶层 IoC **容器工厂接口**；`FactoryBean<T>` 是一个被容器托管的**特殊生成器 Bean**（如 `SqlSessionFactoryBean`），调用 `getBean(\"name\")` 返回它生产出来的内部产品 `getObject()`，加前缀 `&` 才取到生成器自身。",
    ),
    "curated://spring-mvc-flow": (
        3.5, 4,
        "请求汇聚于前端控制器 `DispatcherServlet`，先后调度 `HandlerMapping` 匹配、`HandlerAdapter` 适配入参校验执行、`HandlerExceptionResolver` 异常兜底与响应序列化。",
        """```text
现代 REST JSON 主流程：
Request -> Filter -> DispatcherServlet -> Interceptor.preHandle
-> RequestMappingHandlerMapping (匹配 Controller Method)
-> RequestMappingHandlerAdapter (ArgumentResolver 绑定 JSON/Validation + 执行)
-> HttpMessageConverter (Jackson 转 JSON 直接写回 Response，跳过 ViewResolver)
-> Interceptor.postHandle / afterCompletion
```""",
        "- **追问：如果同时有 `@ControllerAdvice` 和全局自定义 ExceptionResolver 谁兜底接口异常？** `@RestControllerAdvice` + `@ExceptionHandler` 基于 `ExceptionHandlerExceptionResolver` 优先级最高，可直接标准化返回统一错误码 JSON。",
    ),
    "curated://spring-bean-scope-threadsafe": (
        3.2, 3,
        "Spring 默认 `singleton` 单例 Bean 容器仅保留一份无内置并发保护——若 Bean 含可写成员变量则**非线程安全**；必须坚持“Controller/Service 无状态”或借 `ThreadLocal` 隔离。",
        """| 作用域 | 创建与销毁特征 | 适用场景 |
|---|---|---|
| `singleton` | 容器全局唯一实例，复用省内存 | 绝大多数无状态 Service、DAO、Controller |
| `prototype` | 每次注入或 `getBean` 全新新建，Spring 不管其销毁 | 需存短时可变态的对象或非安全工具句柄 |
| `request/session` | 绑定单个 HTTP 请求或会话周期 | 链路鉴权/租户上下文透传（内部本质基于 Proxy+ThreadLocal） |""",
        "- **追问：若 Singleton Bean 里注入了一个 Prototype Bean 会不会也成单例？** 会！因为外层单例只在构造注入时请求了一次原型的生成并一直缓存引用；解法是注入 `ObjectProvider<T>` 每次 `getObject()` 现拉取，或使用 `@Lookup`。",
    ),
    "curated://mybatis-cache-dollar-hash": (
        3.5, 4,
        "`#{}` 编译为 JDBC `PreparedStatement` 参数占位符预编译彻底免疫 SQL 注入；`${}` 仅纯字符串拼接存在极高注入风险；二级缓存跨 SqlSession 但在分布式环境极易引发脏读普遍禁开。",
        """```xml
<!-- 正确：参数一律 #{}；动态排序列名必须用代码枚举白名单严格映射！ -->
SELECT id, title FROM jobs WHERE city = #{city}
ORDER BY <choose><when test="sort=='salary'">salary DESC</when><otherwise>id DESC</otherwise></choose>
```""",
        "- **追问：为什么 MyBatis 一级缓存（SqlSession 级别）在未配合 Spring 事务时看似“失效”？** 因为 MyBatis-Spring 整合后，若方法没加 `@Transactional`，每次 Mapper 执行完立即被关闭重建新 SqlSession，生命周期仅限单次查询自然命中不到缓存。",
    ),
    "curated://spring-nacos-register": (
        4.2, 8,
        "注册中心对比核心是 CAP 抉择：Eureka 坚持 AP；ZooKeeper 为 CP 选主断网期不可用；Nacos 支持临时实例 AP（Distro + 心跳/长连接探测）与持久实例 CP（Raft）自由切换。",
        """| 注册中心 | 一致性模型 | 客户端感知与探测机制 | 2.x 演进优势 |
|---|---|---|---|
| Eureka (停更) | AP | 30s 定时 HTTP 续约与拉取 + 自我保护阈值 | 极强容错但状态同步延迟高 |
| Nacos 2.x | **AP + CP 可选** | **gRPC 长连接双向推送** + Distro 协议同步 | 取消 1.x HTTP 5s 心跳轮询，百万连接无压力，上下线秒级推 |
| ZooKeeper | CP | 临时顺序节点 + Session Watch 推送 | Leader 重选举期间服务彻底停止注册发现 |""",
        "- **追问：Nacos 客户端挂了但注册中心还没摘除，下游调用方请求过去报错怎么办？** 结合 Ribbon/LoadBalancer 局部错误重试 + Sentinel 异常比例熔断 + 微服务发版接入 Graceful Shutdown 优雅先摘流下线。",
    ),
    "curated://spring-sentinel-ratelimit": (
        4.1, 7,
        "Sentinel 以滑动时间窗口（`LeapArray`）毫秒级精准计量 QPS，内部实现直接拦截、Warm Up 预热放行（令牌桶）、匀速排队（漏桶）三种流控整形与慢调用/异常比率自动熔断。",
        """| 限流算法 | 核心原理 | 应对突发流量能力 | 典型落地场景 |
|---|---|---|---|
| 滑动窗口 | 细分桶统计剔除过期边界，消除固定窗口“双倍突刺” | 受严格硬截断上限控制 | 核心 API 秒级精确限流防护（Sentinel 统计底座） |
| 漏桶 Leaky Bucket | 恒定水滴速率匀速流出，超容丢弃 | 几乎不容许突发，平滑输出 | 下游脆弱老系统保护、银行核心接口排队 |
| 令牌桶 Token Bucket | 均匀按速率发放令牌进桶，有存量即可抢空应对突刺 | **允许一定合理规模突发流量** | 网关入口层常规弹性防刷限流 |""",
        "- **追问：Sentinel 限流只管单机节点怎么办？** 若接入容器 K8s 弹性扩容，单机阈值算不清需结合 Sentinel Token Server 集群流控，或者直接在边缘统一网关 Redis + Lua 滑动窗口做全局精准扣减。",
    ),
    "curated://spring-gateway-filter": (
        3.2, 3,
        "Spring Cloud Gateway 核心依靠 `Route = Predicate + Filter` 统一承接认证鉴权、灰度路由与统一限流；放弃 Tomcat 阻塞线程栈采用 WebFlux + Netty 反应式非阻塞支撑极高网络吞吐。",
        """```java
// 网关踩坑警告：Reactor Netty 的 EventLoop 工作线程极其稀少（通常=CPU核数）
// 严禁在 GlobalFilter 里直接执行 JDBC 同步查库或 Thread.sleep()，会直接锁死全部并发连接！
// 解决：同步逻辑切走独立调度池或统一用 Reactive 响应式客户端读取 Redis/本地缓存
```""",
        "- **追问：网关鉴权后的 UserId 如何顺畅传递到所有内部微服务的 `ThreadLocal`？** GlobalFilter 验证 JWT 后向 `ServerHttpRequest.mutate().header(\"X-User-Id\", uid)` 写入透传请求头，上游业务微服务统一用 Servlet Interceptor 解析塞入线程上下文。",
    ),
    "curated://spring-openfeign-ribbon": (
        3.1, 3,
        "OpenFeign 为接口动态生成 JDK 代理，整合 LoadBalancer 实例轮询选择、RequestInterceptor 鉴权透传及重试超时控制，构成声明式微服务 HTTP 调用骨干。",
        """```yaml
spring:
  cloud:
    openfeign:
      client:
        config:
          default:
            connectTimeout: 2000   # 建立 TCP 握手耗时上限，防止连不上死卡
            readTimeout: 5000      # 服务端真正响应超时上限
      httpclient:
        hc5.enabled: true          # 启用 Apache HC5 / OkHttp 连接池复用，拒绝原生每次建连！
```""",
        "- **追问：OpenFeign 默认启用超时自动重试吗？如果是 POST 非幂等更新接口怎么办？** Spring Cloud OpenFeign 新版默认关掉了 Retryer；切忌在 `POST/PATCH` 更新订单扣款等未做幂等保证的请求开启自动重试，只对明确标明只读 `GET` 开启或全链接入防重 ID。",
    ),
    "curated://spring-apollo-nacos-config": (
        2.4, 1,
        "配置中心客户端需实现百万端极低空轮询高实时推送：Nacos 1.x / Apollo 采用客户端挂起 30s HTTP 长轮询（DeferredResult）；Nacos 2.x 演进为全双工 gRPC Stream 实时推送。",
        """```text
Nacos 长轮询关键细节：客户端发起请求时带上本机配置 MD5 值；
服务端比对若无变更不立即返回，而是存入延迟队列挂起 Hold 住连接最长 29.5s；
一旦后台修改发布立即触发事件通知唤醒对应长连接极速下发推变！Nacos2 升级为 gRPC 连接保持推送省掉重复建连。
```""",
        "- **追问：配置中心整个宕机时应用还能正常启动和读写配置吗？** 可以！客户端在内存及本地磁盘缓存目录（如 `~/nacos/config` Failover Snapshot）自动落盘配置快照，中心全灭期间能无感容灾降级本地加载。",
    ),
    "curated://spring-ai-langchain4j": (
        3.3, 3,
        "Java 企业侧落地大模型核心首选 Spring AI 与 LangChain4j：前者高度融入 Boot 自动装配生态提供 `ChatClient/VectorStore` 流式统一编程面；后者偏独立轻量工具箱支持强类型的 `AiServices` 动态接口代理。",
        """```java
// Spring AI 核心链式流式 RAG 调用模式
String answer = chatClient.prompt()
    .system("你是 Java 架构专家，回答须严谨附带出处")
    .advisors(new QuestionAnswerAdvisor(vectorStore)) // 挂接统一 RAG 检索切片拦截增强器
    .user(question)
    .call().content();
```""",
        "- **追问：Java 做 AI Agent 时怎么发挥 Java 原生强项与 Python 解耦？** 把大模型算力推理/复杂模型微调/ONNX 重任务放独立 Python 服务；Java 凭借完善微服务权限/并发线程/Spring事务调度稳健承接网关调度、工具审批和复杂长事务。",
    ),
    "curated://spring-filter-interceptor-aop": (
        3.3, 3,
        "HTTP 请求自外向内穿越五层拦截：`Filter` (Servlet 容器最外层) -> `DispatcherServlet` -> `HandlerInterceptor` (MVC 上下文) -> `@ControllerAdvice` -> `AOP 切面` -> `Controller` 业务逻辑。",
        """| 层级 | 隶属规范 | 能拿到的上下文核心能力 | 常见核心用处 |
|---|---|---|---|
| Filter | Tomcat/Servlet 规范 | 最原始 Request/Response 字节流 | CORS 跨域、TraceId、Xss/编码清洗 |
| Interceptor | Spring MVC 框架 | 命中具体 `HandlerMethod` 及注解反射 | 权限 RBAC 校验、登录态、耗时打点 |
| AOP Aspect | Spring Core/CGLIB | 拿到业务入参具体 Java 对象和返回值 | `@Transactional`、`@RepeatSubmit` 幂等、操作审计日志 |""",
        "- **追问：如果在 `Interceptor.preHandle` 返回 `false` 拦截掉了请求，全局异常处理 `@ControllerAdvice` 能捕到里面的异常吗？** 若是在 preHandle 直接写回 response 并 return false 不抛异常则不会走；若主动抛出业务异常，因在 DispatcherServlet try-catch 内部，依旧会被全局异常处理捕获返回统一 JSON！",
    ),
    "curated://spring-seata-at-tcc-saga": (
        4.0, 7,
        "分布式事务遵循“能用最终一致就不用强刚性锁”：Seata AT 借助前后镜像回滚最无侵入；TCC 靠三阶段逻辑预留性能高；高并发互联网核心链路首选本地消息表 / RocketMQ 事务消息保证最终一致。",
        """| 方案 | 一致性模型 | 代码侵入性 | 性能上限与代价 |
|---|---|---|---|
| Seata AT | 弱化两阶段提交 | 极低（靠 `undo_log` 自动反向生成回滚SQL） | 中（需锁全局行+写镜像，高并发热点行吞吐急降） |
| TCC (Try-Confirm-Cancel) | 业务预留资源冻结 | 极高（每个接口需写 3 个动作并处理空回滚/悬挂） | 较高，金融余额冻结首选 |
| MQ 本地消息表/半事务 | 异步最终一致 | 中 | **极高**（不持有长锁，异步重试 + 人工/定时对账兜底） |""",
        "- **追问：TCC 设计中经常听到的“空回滚”和“防悬挂”怎么防？** 统一建一张事务状态表记录 `(xid, branch_id, state)`：若 Cancel 先到还没 Try 过直接插入状态并成功返回防止空扣（**空回滚**）；随后超时的 Try 迟到查表发现已有 Cancel 记录则直接拒绝不再冻结（**防悬挂**）。",
    ),
    "curated://spring-boot-starter-custom": (
        2.2, 1,
        "手写企业通用 Starter 分四步：创建独立配置属性 `Properties`、实现核心逻辑 Bean、编写配合 `@Conditional` 的自动装配类并登记到 `AutoConfiguration.imports` 清单中。",
        """```java
// 通用防重幂等 Starter：定义 @Idempotent 切面 + Redisson 分布式锁实现
@AutoConfiguration
@ConditionalOnClass(RedissonClient.class)
@EnableConfigurationProperties(IdempotentProperties.class)
public class IdempotentAutoConfiguration {
    @Bean @ConditionalOnMissingBean
    public IdempotentAspect idempotentAspect(RedissonClient client) { ... }
}
```""",
        "- **追问：设计 Starter 时命名的官方避坑规范？** 官方约定 `spring-boot-starter-xxx` 留给官方包，第三方或公司内部统一命名为 `xxx-spring-boot-starter`（如 `oss-spring-boot-starter`）以免配置归属混淆。",
    ),
    "curated://spring-scheduled-xxljob": (
        3.0, 2,
        "`@Scheduled` 仅单机内存单线程默认串行执行，集群多实例并发同跑必然产生重复跑批；分布式场景必备 **XXL-JOB**：调度中心专注轻量触发，执行器分布式执行与分片拉取。",
        """| 维度 | `@Scheduled` 单机定时 | XXL-JOB 分布式调度 |
|---|---|---|
| 多实例重复执行问题 | 必须手动套分布式锁且无统一调度台 | 内置路由策略（轮询/故障转移/**分片广播**）自动隔离 |
| 亿级跑批慢问题 | 单台死磕几小时 | **分片广播 (`shardIndex/shardTotal`)**：10台实例并行各扫尾号 %10 |
| 调度中心高压瓶颈？ | 无中心节点 | 调度仅发轻量 HTTP 心跳触发与记录状态，计算资源耗尽全在业务执行器侧 |""",
        "- **追问：单机上两个不同 `@Scheduled` 任务默认为什么会相互堵塞？** Spring 默认单线程 `single-thread ScheduledExecutor`，一个任务慢跑死会卡住同进程所有其他定时任务，务必显式配置多线程 `ThreadPoolTaskScheduler`！",
    ),
    "curated://spring-security-jwt-oauth": (
        2.5, 2,
        "分布式微服务主流鉴权用“网关统一校验无状态 JWT 令牌”解耦后端 Session 共享；面临主动踢人下线痛点时配合 Redis 轻量级黑名单或采用短时效 AccessToken + RefreshToken 续签。",
        """```text
JWT（Header.Payload.Signature）三大命门：
1. Payload 仅是 Base64 编码绝不加密，严禁存放密码/身份证/敏感信息！
2. 本身无状态难主动吊销：用户改密或强制拉黑踢下线 -> 必须把 token/jti 写入短暂过期的 Redis 黑名单在网关检查。
3. 短有效期 AccessToken (15m) + Redis 托管 RefreshToken (7d) 兼顾低 Redis 查压力与安全撤回权。
```""",
        "- **追问：AccessToken 即将过期前并发到达 5 个请求同时触发 RefreshToken 怎么不相互踢失效？** 刷新接口加分布式短锁或在刷新成功后的宽限窗口（如旧 RefreshToken 延迟 10 秒再淘汰）允许并发顺滑置换。",
    ),
    "curated://spring-graceful-shutdown": (
        2.4, 1,
        "优雅上下线保证滚动发版零 502/断流：先发送摘流请求给注册中心停止接入新流量 -> 停顿等服务发现刷新 -> 容器触发 `server.shutdown=graceful` 等待在途活跃请求处理完再关闭连接池。",
        """```yaml
server:
  shutdown: graceful
spring:
  lifecycle:
    timeout-per-shutdown-phase: 30s  # 最多等30秒放行已进来的正在运行 HTTP 请求，新请求拒之门外
# K8s 必配 preStop 钩子：exec sleep 15s（等待 Service/Ingress/Nacos AP 异步摘流完全传播完毕再发 SIGTERM）
```""",
        "- **追问：只配 `server.shutdown: graceful` 为什么 K8s 滚动升级仍偶尔丢请求？** K8s `SIGTERM` 和从 Endpoints 摘流通知各 Ingress/Nacos 实例是并发进行的！若容器收到 `SIGTERM` 瞬间直接停接新请求但网关缓存还没刷新完就会炸 502；故必须在 K8s `preStop` Hook 里先摘流 `sleep 10~15s`。",
    ),
}
