# 访问申请受理台（本地模拟）

Python 3.10+，仅标准库。资料、账户、购买全部本地模拟，无外部服务。

## 业务问题与对应实现

一张访问申请可列多条付费请求，报价室只支持**检查示例（离线校验）、查看
脱敏摘要（屏阅）、领取正式资料**。办公室要核提交给客户的批准答卷是否确实
建立在原请求上，防止把不同产品的操作集合并后按全表发权、防止替客户加开
下载，也防止把办不到的需求用升级默认改报。

| 题面要求 | 实现位置 |
| --- | --- |
| 约定好的可替换等价表达（操作说法、份/套/次、中文数字） | `desk/equivalence.py` |
| 产品、操作、份数逐行对齐；同产品重复操作、跨产品同名操作 | `desk/checker.py` 多集合对齐 |
| 同次选择互斥权益（正式摘要 vs 屏阅） | 目录 `mutex_groups` + 检查器互斥分支 |
| 表外说法/重名歧义/项号名称不符等失败分支可追查 | 稳定失败码，全部落 `finding` 表 |
| 检查器不发证、不改报，禁止默认升级 | `DifferenceChecker` 为纯函数 |
| 独立份额柜：可交资料、一次性品类、客户选择 | `desk/cabinet.py` |
| 历史票同名产品许可不能救新票（保护新甲案） | 权益按票号隔离，跨票兑换 `NO_ENTITLEMENT` |
| 掉包申请窗口停住 | `WINDOW_APPLICATION_MISMATCH` |
| 试卷批次不允给外部看，核准了也不兑现 | `RESTRICTED_EXAM_MATERIAL` |
| 新品可出验、兑现、查原受理回复 | 演示 T-NEW，台账 `ticket_view` |
| 缺货改屏阅只能走客户同意过的受理档 | `desk/profile.py` |
| 老读头凭普通逐行标记不能兑换档分支 | `ReaderKind` + `READER_CANNOT_READ_PROFILE` |
| 双展示合同核查同意的选择落在何处 | `Allocator.where_lands` |
| 原件、失败分支、同意、权益、回执可回查 | `desk/ledger.py`（SQLite） |

## 承诺机制：只实现“受理档”一种

题目给了两条保持旧报价承诺的路线，要求只实现一种，本仓库实现第二条：

1. **（未实现）逐行签认路线**：来源完整的逐行授权签认可继续办许多旧单，
   旧型号窗口按行读即可；但大票免费附的新检查项不足以达成目的时不能发，
   拆换新同价服务还得回客户端重新接受，无法支撑缺货自动改报。
2. **（已实现）可组合切换的受理档**：客户事先对档表达同意；缺货时资配方
   只在**同意过的档**内挑资源可行的分支（如把缺货的乙正式摘要换成同意过
   的乙屏阅）。分支权益带 `requires_profile_reader` 标记，老读头认不出即
   停住；客户未同意任何档时返回 `NO_CONSENTED_PROFILE`，不做默认升级。

原有的 `access_desk.py` 保留不动，代表只会按行读的旧型号窗口。

## 运行

```bash
python3 -m desk.demo              # 内存台账，串讲全部场景
python3 -m desk.demo --db run.db  # 落 SQLite，可事后回查
python3 -m unittest discover -s tests -v   # 43 个单元测试
python3 access_desk.py --help     # 旧型号逐行读头（保持兼容）
```

## 稳定失败码（失败分支即追查入口）

| 码 | 含义 |
| --- | --- |
| `TICKET_MISMATCH` | 答卷票号与申请票号不一致 |
| `UNKNOWN_ITEM` / `UNKNOWN_PRODUCT` | 项号/产品不在目录 |
| `PRODUCT_NAME_ITEM_CONFLICT` | 项号与产品名对不上 |
| `AMBIGUOUS_PRODUCT_NAME` | 同名多项且未给项号，无法判定 |
| `UNKNOWN_OP_EXPR` / `UNKNOWN_QTY_EXPR` | 表达不在等价约定表 |
| `OP_NOT_ALLOWED_FOR_PRODUCT` | 该产品业务上不允许此操作 |
| `DUPLICATE_LINE_NO` | 画格行号重复 |
| `R_EXTRA_APPROVAL` | 核准份数超出原请求（加开/跨产品合并/数量篡改） |
| `R_MISSING_APPROVAL` | 原请求未被完整核准 |
| `REQUEST_MUTEX_VIOLATION` / `REPLY_MUTEX_VIOLATION` | 同次选择互斥权益 |
| `DIFFERENCE_REPORT_FAILED` | 差异未过，资配方拒绝发证 |
| `NO_CONSENTED_PROFILE` / `NO_FEASIBLE_BRANCH` | 无同意档/档内无可行分支，不默认升级 |
| `NO_ENTITLEMENT` | 本票号无对应权益（历史票隔离） |
| `WINDOW_APPLICATION_MISMATCH` | 原申请无此项或档未获同意，窗口停住 |
| `RESTRICTED_EXAM_MATERIAL` | 仅有试卷批次，不允外部看 |
| `OUT_OF_STOCK` / `OUT_OF_SCREEN_SEAT` | 实物/屏阅席位无货 |
| `ALREADY_CLAIMED` | 一次性品类第二次领取 |
| `READER_CANNOT_READ_PROFILE` | 老读头无法读受理档分支 |

## 目录

```
desk/
  model.py        领域模型与 Finding
  equivalence.py  等价表达约定（唯一允许的替换来源）
  catalog.py      产品目录、允许操作、互斥组
  checker.py      真实批准差异检查（纯函数）
  profile.py      受理档、同意、资配方分支选择、合同落点
  cabinet.py      独立份额柜、窗口兑现、新老读头
  ledger.py       SQLite 台账
  demo.py         端到端场景串讲
tests/            单元测试
access_desk.py    旧型号逐行读头（未改动）
```
