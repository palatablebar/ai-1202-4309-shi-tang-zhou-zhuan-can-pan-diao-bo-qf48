> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 食堂周转餐盘调拨

园区餐饮调度员处理食堂周转餐盘调拨建议，服务给出按洗消周转余量给出的站点排序。适用记录、词典及运营事件存放在本地 SQLite 文件中。查询响应包含对象修订号与处置原因。

## 运行与核对

```bash
PYTHONPATH=src python3 -m trayloop demo
python3 -m unittest
```

`demo` 使用临时台账，输出 `normal`、`degraded`、`updated` 与 `restored` 四个阶段。`initial_import.quarantine` 给出异常行号。`versions` 对应本次使用的词典、索引和业务裁决版号。`business_result` 是园区餐饮调度员需要读取的结果。

## 常用命令

```bash
PYTHONPATH=src python3 -m trayloop bootstrap
PYTHONPATH=src python3 -m trayloop status
```

`bootstrap` 把随附数据写入空台账。`route-trays --input 文件` 读取一条 JSON 查询，`import`、`publish`、`rollback`、`signal` 接受同样的输入方式。`--input -` 从标准输入读取。请求结构见 [接口与数据说明](docs/SPEC.md)。

## 启动服务

```bash
docker compose up -d --build
docker compose exec -T app python3 -m trayloop bootstrap
curl -fsS http://127.0.0.1:18208/healthz
curl -fsS http://127.0.0.1:18208/routes
```

本机可执行 `PYTHONPATH=src python3 -m trayloop serve`。HTTP 维护端点使用环境变量 `SERVICE_OPERATOR_TOKEN`，其他已配置身份使用各自的令牌。示例查询存于 `sample_data/wash-station-feed.json` 的 `normal` 字段。测试可用 Python 3.11 自带的 `unittest`，已有 pytest 的环境也可直接执行 `pytest -q`。
