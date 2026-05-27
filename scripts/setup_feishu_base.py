from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import RUNTIME_DIR, TABLE_IDS_PATH, feishu_app_token, load_env
from feishu import FeishuClient
from schema_utils import load_schema


def main() -> None:
    parser = argparse.ArgumentParser(description="在现有飞书多维表格中创建 BP 自动入库表结构。")
    parser.add_argument("--force-create", action="store_true", help="即使同名表已存在，也重新创建。")
    args = parser.parse_args()

    load_env()
    app_token = feishu_app_token()
    if not app_token:
        raise SystemExit("缺少 FEISHU_BASE_APP_TOKEN 或 FEISHU_BASE_URL。")

    client = FeishuClient()
    if not client.ready():
        raise SystemExit("缺少 FEISHU_APP_ID / FEISHU_APP_SECRET，或 FEISHU_ACCESS_TOKEN。")

    schema = load_schema()
    existing = {item.get("name"): item for item in client.list_tables(app_token)}
    table_ids: dict[str, str] = {}

    for table in schema["tables"]:
        table_payload = {
            "name": table["name"],
            "default_view_name": table.get("default_view_name", "全部"),
            "fields": table["fields"],
        }
        if not args.force_create and table["name"] in existing:
            table_id = existing[table["name"]]["table_id"]
            print(f"复用已有表：{table['name']} ({table_id})")
            ensure_missing_fields(client, app_token, table_id, table["fields"])
        else:
            created = client.create_table(app_token, table_payload)
            table_id = created["table_id"]
            print(f"创建表：{table['name']} ({table_id})")
            time.sleep(0.3)
        table_ids[table["key"]] = table_id

    RUNTIME_DIR.mkdir(exist_ok=True)
    TABLE_IDS_PATH.write_text(json.dumps(table_ids, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已保存 table_id 映射：{TABLE_IDS_PATH}")


def ensure_missing_fields(client: FeishuClient, app_token: str, table_id: str, wanted_fields: list[dict]) -> None:
    existing_names = {field.get("field_name") for field in client.list_fields(app_token, table_id)}
    for field in wanted_fields:
        if field["field_name"] in existing_names:
            continue
        if field.get("type") in {1001, 1002, 1003, 1004, 1005}:
            continue
        client.create_field(app_token, table_id, field)
        print(f"  补字段：{field['field_name']}")
        time.sleep(0.2)


if __name__ == "__main__":
    main()

