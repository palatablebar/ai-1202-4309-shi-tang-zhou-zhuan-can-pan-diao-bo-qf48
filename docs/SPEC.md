# 食堂周转餐盘调拨接口与数据说明

园区餐饮调度员查询食堂周转餐盘调拨建议时，使用 `POST /api/route-trays`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "调 配盘子",
  "facts": {
    "needed": 130,
    "reading_age": 600,
    "consistent_schema": "wash-v2",
    "minimum_time": 12
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/route-trays/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号；站表回退后重提的批全部落在恢复出的新版号上，整批用该版重做稀有词检索和排位。

## 批量派单

批量接口把整批查询作为一批调拨单协调派站，再逐单出具与单查一致的回执：

- 派单顺序看各单还有哪些站能接：可接站点越少的单越先派，并列时保持提报顺序，不按提报顺序硬派，也不让大单插队。
- 同站容量上限为扣除排队占用后的余盘减去批内已派件数。装不下的单改派到仍可接的站，无站可接则留空（`rows` 为空，`status=insufficient_evidence`）。因批内已派而装不下的站记入 `filters.CAPACITY_COMMITTED`。
- 开批前（批内最早请求时间与当前时间取较早者）已停线或检疫到期的站，整批都不派单，分别记入 `filters.STATION_BLOCKED`、`SANITATION_CHECK_EXPIRED`。
- 各单回执 `rows` 中首个为派定站，其余为派单时仍可接的备选。响应在 `decisions` 之外给出 `batch` 清单：开批时间 `opened_at`、发布版号、各单派站结果（`station` 为 `null` 表示留空，`options` 为仍可接站点）、整批剔除的站点 `excluded_stations` 及各站批内已派件数 `committed`。批内已派件数只作用于本批，不写回站点台账。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `needed` | 整数 | `130` |
| `reading_age` | 整数 | `600` |
| `consistent_schema` | 字符串 | `"wash-v2"` |
| `minimum_time` | 整数 | `12` |

查询也接受 ` 调拨量=值`，可直接提供 `needed`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `sanitation_capacity` 展示本版业务目录。运行状态的 `traffic.return_plan` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `稀有词匹配与查询覆盖` 文本检索和 `exact` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
