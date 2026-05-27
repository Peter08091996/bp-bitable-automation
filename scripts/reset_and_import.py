from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import RUNTIME_DIR, TABLE_IDS_PATH, feishu_app_token, load_env
from extractors import extract_text
from fallback_extractor import fallback_extract
from feishu import FeishuClient
from llm import LLMError, llm_extract
from schema_utils import load_schema, normalize_result
from sync import sync_to_feishu


def main() -> None:
    parser = argparse.ArgumentParser(description="清空当前飞书 Base，按新版结构重建并导入项目材料。")
    parser.add_argument("--skip-reset", action="store_true", help="不清空重建，只按当前 table_id 映射导入材料。")
    parser.add_argument("files", nargs="*", help="要导入的 BP 或入孵材料文件路径。")
    args = parser.parse_args()

    load_env()
    app_token = feishu_app_token()
    if not app_token:
        raise SystemExit("缺少 FEISHU_BASE_APP_TOKEN 或 FEISHU_BASE_URL。")

    client = FeishuClient()
    if not client.ready():
        raise SystemExit("缺少飞书应用凭证。")

    schema = load_schema()
    if not args.skip_reset:
        print("开始清空当前 Base 并重建结构...")
        reset_base(client, app_token, schema)
        print("新版表结构已创建。")
    else:
        print("跳过清空重建，使用现有 table_id 映射导入材料。")

    for file_path in args.files:
        import_file(file_path, schema)


def reset_base(client: FeishuClient, app_token: str, schema: dict) -> None:
    existing_tables = client.list_tables(app_token)
    keep_table_id = None
    if len(existing_tables) <= 1:
        created = client.create_table(app_token, {"name": "临时重构占位", "default_view_name": "占位视图", "fields": [{"field_name": "占位", "type": 1}]})
        keep_table_id = created["table_id"]
        existing_tables = client.list_tables(app_token)

    old_tables = list(existing_tables)
    for table in old_tables[1:]:
        client.delete_table(app_token, table["table_id"])
        print(f"删除旧表：{table.get('name')} ({table['table_id']})")
        time.sleep(0.25)

    table_ids: dict[str, str] = {}
    for table in schema["tables"]:
        payload = {
            "name": table["name"],
            "default_view_name": table.get("default_view_name", "全部"),
            "fields": table["fields"],
        }
        created = client.create_table(app_token, payload)
        table_ids[table["key"]] = created["table_id"]
        print(f"创建新表：{table['name']} ({created['table_id']})")
        time.sleep(0.25)

    remaining_old = old_tables[0] if old_tables else None
    if remaining_old:
        try:
            client.delete_table(app_token, remaining_old["table_id"])
            print(f"删除旧表：{remaining_old.get('name')} ({remaining_old['table_id']})")
        except Exception as exc:
            print(f"旧表 {remaining_old.get('name')} 未删除：{exc}")

    if keep_table_id:
        try:
            client.delete_table(app_token, keep_table_id)
            print(f"删除临时占位表：{keep_table_id}")
        except Exception:
            pass

    RUNTIME_DIR.mkdir(exist_ok=True)
    TABLE_IDS_PATH.write_text(json.dumps(table_ids, ensure_ascii=False, indent=2), encoding="utf-8")


def import_file(file_path: str, schema: dict) -> None:
    doc = extract_text(file_path)
    try:
        raw = llm_extract(doc.text, doc.filename)
        extractor = "llm"
    except LLMError as exc:
        print(f"LLM 抽取失败，使用规则兜底：{doc.filename} ({exc})")
        raw = fallback_extract(doc.text, doc.filename)
        extractor = "rule_based"

    result = normalize_result(raw, doc.filename, schema)
    sync_result = sync_to_feishu(result, doc.text, doc.filename)
    project = result["project"]
    print(
        json.dumps(
            {
                "file": doc.filename,
                "extractor": extractor,
                "project": project.get("项目名称"),
                "company": project.get("公司名称"),
                "source": project.get("项目来源"),
                "record": sync_result.get("project_record_id"),
                "materials": sync_result.get("material_record_id"),
                "team": len(sync_result.get("team_record_ids", []) or []),
                "pipelines": len(sync_result.get("pipeline_record_ids", []) or []),
                "needs": len(sync_result.get("need_record_ids", []) or []),
                "financing": len(sync_result.get("financing_record_ids", []) or []),
                "risks": len(sync_result.get("risk_record_ids", []) or []),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
