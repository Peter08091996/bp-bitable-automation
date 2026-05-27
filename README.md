# BP 自动入库到飞书多维表格

这个工具把旧的企业孵化“大宽表”拆成更轻的多维表格结构，并提供一个本地上传页面：上传 BP 后抽取项目关键信息，再自动写入飞书 Base。

## 表结构

核心设计是 8 张表：

- `项目总览`：一条记录对应一个项目，用于筛选、看板和统计。
- `材料库`：一条记录对应一份 BP、入孵申请或其他项目材料，保留抽取 JSON 和原文摘录。
- `团队与联系人`：拆出成员、职位、教育背景、工作经历和资源。
- `研发管线`：拆出产品/管线、适应症、研发阶段、技术优势、专利和里程碑。
- `入孵需求`：拆出办公室、实验室、设备、平台资源、环评/危废等运营需求。
- `融资与商业`：拆出融资、估值、商业模式、客户/订单等条目。
- `风险与待确认`：记录材料缺失、信息冲突、技术/合规/融资风险。
- `跟进任务`：自动生成复核任务，供日常跟进。

详细字段见 [docs/飞书多维表格设计.md](docs/飞书多维表格设计.md)，机器可读 Schema 见 [schema/base_schema.json](schema/base_schema.json)。

## 快速开始

```bash
cd /Users/peter/Desktop/项目档案/bp-bitable-automation
cp .env.example .env
```

然后编辑 `.env`：

- `FEISHU_BASE_URL` 或 `FEISHU_BASE_APP_TOKEN`：你的多维表格地址或 app token。
- `FEISHU_APP_ID` / `FEISHU_APP_SECRET`：飞书开放平台自建应用凭证。
- `DEEPSEEK_API_KEY` 或 `OPENAI_API_KEY`：可选。未配置时使用离线规则抽取，能预览但准确度较低。
- `OPENAI_BASE_URL` / `OPENAI_MODEL`：默认已配置为 DeepSeek 的 `https://api.deepseek.com` 和 `deepseek-v4-flash`。
- `DRY_RUN=true`：先预览不写入。确认后改成 `false`。

## 初始化飞书 Base

在飞书开放平台给自建应用开通多维表格读写权限，并在目标 Base 里通过“添加文档应用”把这个应用加为协作者后运行：

```bash
/Users/peter/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 scripts/setup_feishu_base.py
```

脚本会创建或复用这五张表，并把 table_id 保存到 `.runtime/table_ids.json`。

## 启动上传工具

```bash
/Users/peter/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 app.py
```

打开：

```text
http://127.0.0.1:8765
```

支持上传：PDF、DOCX、PPTX、TXT、Markdown、CSV、XLSX。

## 单文件抽取测试

```bash
/Users/peter/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 scripts/test_extract.py /path/to/bp.pdf
```

如需强制使用 LLM：

```bash
/Users/peter/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 scripts/test_extract.py /path/to/bp.pdf --llm
```

## 运行逻辑

1. 上传 BP 文件。
2. 本地抽取文本。
3. 如果配置了 `OPENAI_API_KEY`，调用 LLM 结构化抽取；否则使用规则抽取。
4. 归一化字段和选项。
5. 按项目名称合并到 `项目总览`：同一项目多份材料不会新建重复项目；材料、团队、管线、需求等拆表保存。
6. `DRY_RUN=true` 时只显示结果；`DRY_RUN=false` 且飞书配置完整时写入 Base。

## 备注

飞书写入使用的是服务端 OpenAPI：新增数据表、字段和记录。第一次接入如果返回权限错误，通常是自建应用没有开通多维表格权限，或者没有被添加到目标 Base 的协作者里。
