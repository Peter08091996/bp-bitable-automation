from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from config import TABLE_IDS_PATH, feishu_app_token
from extractors import truncate
from feishu import FeishuClient, cell_to_text
from schema_utils import infer_material_type, now_ms


TABLE_ENV = {
    "projects": "FEISHU_PROJECTS_TABLE_ID",
    "materials": "FEISHU_MATERIALS_TABLE_ID",
    "team_members": "FEISHU_TEAM_TABLE_ID",
    "pipelines": "FEISHU_PIPELINES_TABLE_ID",
    "incubation_needs": "FEISHU_NEEDS_TABLE_ID",
    "financing_events": "FEISHU_FINANCING_TABLE_ID",
    "risks": "FEISHU_RISKS_TABLE_ID",
    "followups": "FEISHU_FOLLOWUPS_TABLE_ID",
}

TEXT_APPEND_FIELDS = {
    "当前进展",
    "知识产权/资质",
    "平台/资源需求",
    "关键风险",
    "待确认事项",
    "来源文件汇总",
}

CONFLICT_WATCH_FIELDS = {
    "公司名称",
    "项目简称/产品",
    "研发阶段",
    "融资阶段",
    "融资金额/估值",
}


def load_table_ids(path: Path = TABLE_IDS_PATH) -> dict[str, str]:
    ids: dict[str, str] = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        ids.update({key: value for key, value in data.items() if isinstance(value, str)})
    for key, env_name in TABLE_ENV.items():
        if os.environ.get(env_name):
            ids[key] = os.environ[env_name]
    return ids


def feishu_is_configured() -> bool:
    client = FeishuClient()
    return bool(feishu_app_token() and client.ready() and (os.environ.get("FEISHU_PROJECTS_TABLE_ID") or TABLE_IDS_PATH.exists()))


def sync_to_feishu(result: dict[str, Any], source_text: str, source_file: str) -> dict[str, Any]:
    app_token = feishu_app_token()
    if not app_token:
        raise RuntimeError("缺少 FEISHU_BASE_APP_TOKEN 或 FEISHU_BASE_URL。")
    table_ids = load_table_ids()
    if "projects" not in table_ids:
        raise RuntimeError("缺少项目总览 table_id。请先运行 scripts/setup_feishu_base.py。")

    client = FeishuClient()
    project = dict(result["project"])
    project["最近材料日期"] = now_ms()
    project["来源文件汇总"] = source_file
    project = compact_record(project)

    project_record = upsert_project(client, app_token, table_ids["projects"], project)
    created: dict[str, Any] = {"project_record_id": project_record.get("record_id")}

    if "materials" in table_ids:
        material_fields = {
            "材料标题": f"{project['项目名称']} - {source_file}",
            "项目名称": project["项目名称"],
            "材料类型": infer_material_type(source_file),
            "文件名": source_file,
            "上传时间": now_ms(),
            "文本字符数": len(source_text),
            "抽取状态": "已抽取",
            "AI摘要": result.get("summary", ""),
            "抽取JSON": truncate(json.dumps(result, ensure_ascii=False, indent=2), 90000),
            "原文摘录": truncate(source_text, 90000),
        }
        record = client.upsert_by_text_field(app_token, table_ids["materials"], "材料标题", material_fields["材料标题"], compact_record(material_fields))
        created["material_record_id"] = record.get("record_id")

    created["team_record_ids"] = create_rows(
        client,
        app_token,
        table_ids,
        "team_members",
        [team_fields(item, project["项目名称"], source_file) for item in result.get("team_members", [])],
        "成员条目",
    )
    created["pipeline_record_ids"] = create_rows(
        client,
        app_token,
        table_ids,
        "pipelines",
        [pipeline_fields(item, project["项目名称"], source_file, index) for index, item in enumerate(result.get("pipelines", []), start=1)],
        "管线条目",
    )
    created["need_record_ids"] = create_rows(
        client,
        app_token,
        table_ids,
        "incubation_needs",
        [need_fields(item, project["项目名称"], source_file, index) for index, item in enumerate(result.get("incubation_needs", []), start=1)],
        "需求条目",
    )
    created["financing_record_ids"] = create_rows(
        client,
        app_token,
        table_ids,
        "financing_events",
        [financing_fields(item, project["项目名称"], source_file, index) for index, item in enumerate(result.get("financing_events", []), start=1)],
        "条目",
    )
    created["risk_record_ids"] = create_rows(
        client,
        app_token,
        table_ids,
        "risks",
        [risk_fields(item, project["项目名称"], source_file, index) for index, item in enumerate(result.get("risks", []), start=1)],
        "问题",
    )

    if "followups" in table_ids:
        follow_up = dict(result.get("follow_up") or {})
        fields = {
            "跟进标题": f"{project['项目名称']} - {infer_material_type(source_file)}复核",
            "项目名称": project["项目名称"],
            "状态": follow_up.get("状态", "待初筛"),
            "下一步": follow_up.get("下一步", "复核抽取信息。"),
            "负责人": follow_up.get("负责人", ""),
            "备注": follow_up.get("备注", ""),
        }
        record = client.upsert_by_text_field(app_token, table_ids["followups"], "跟进标题", fields["跟进标题"], compact_record(fields))
        created["followup_record_id"] = record.get("record_id")

    return created


def upsert_project(client: FeishuClient, app_token: str, table_id: str, project: dict[str, Any]) -> dict[str, Any]:
    incoming_names = project_identity_values(project)
    for record in client.list_records(app_token, table_id):
        existing_names = project_identity_values(record.get("fields", {}))
        if incoming_names.intersection(existing_names):
            merged = merge_project_fields(record.get("fields", {}), project)
            return client.update_record(app_token, table_id, record["record_id"], compact_record(merged))
    return client.create_record(app_token, table_id, compact_record(project))


def project_identity_values(fields: dict[str, Any]) -> set[str]:
    names = set()
    for key in ["项目名称", "公司名称", "项目简称/产品"]:
        text = cell_to_text(fields.get(key)).strip()
        if text:
            names.add(text)
    return names


def merge_project_fields(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(incoming)
    conflict_notes = []
    for key, old_value in existing.items():
        old_text = cell_to_text(old_value).strip()
        new_value = incoming.get(key)
        new_text = value_to_text(new_value).strip()
        if key in {"项目来源", "行业方向"}:
            merged[key] = merge_multi_names(old_value, new_value)
        elif key in TEXT_APPEND_FIELDS:
            merged[key] = append_unique_text(old_text, new_text)
        elif key in CONFLICT_WATCH_FIELDS and old_text and new_text and old_text != new_text:
            merged[key] = old_text
            conflict_notes.append(f"{key} 不同材料存在差异：已有「{old_text}」；新材料「{new_text}」。")
        elif old_text and not new_text:
            merged[key] = old_text
    if conflict_notes:
        merged["待确认事项"] = append_unique_text(value_to_text(merged.get("待确认事项")), "\n".join(conflict_notes))
    return merged


def create_rows(
    client: FeishuClient,
    app_token: str,
    table_ids: dict[str, str],
    key: str,
    rows: list[dict[str, Any]],
    lookup_field: str,
) -> list[str]:
    if key not in table_ids:
        return []
    record_ids = []
    for row in rows:
        row = compact_record(row)
        lookup_value = row.get(lookup_field)
        if not lookup_value:
            continue
        record = client.upsert_by_text_field(app_token, table_ids[key], lookup_field, str(lookup_value), row)
        record_ids.append(record.get("record_id"))
    return record_ids


def team_fields(item: dict[str, Any], project_name: str, source_file: str) -> dict[str, Any]:
    name = item.get("姓名") or item.get("成员") or ""
    return {
        "成员条目": f"{project_name} - {name}",
        "项目名称": project_name,
        "姓名": name,
        "职位/角色": item.get("职位/角色") or item.get("角色", ""),
        "教育背景": item.get("教育背景", ""),
        "工作经历": item.get("工作经历") or item.get("背景", ""),
        "荣誉/资源": item.get("荣誉/资源", ""),
        "联系方式": item.get("联系方式") or item.get("地区/联系方式", ""),
        "来源文件": item.get("来源文件") or source_file,
    }


def pipeline_fields(item: dict[str, Any], project_name: str, source_file: str, index: int) -> dict[str, Any]:
    name = item.get("管线/产品名称") or item.get("管线条目") or f"管线{index}"
    return {
        "管线条目": f"{project_name} - {name}",
        "项目名称": project_name,
        "管线/产品名称": name,
        "适应症/应用场景": item.get("适应症/应用场景", ""),
        "研发阶段": item.get("研发阶段", "未披露"),
        "研发内容": item.get("研发内容", ""),
        "技术优势": item.get("技术优势", ""),
        "关键数据/设备": item.get("关键数据/设备", ""),
        "知识产权": item.get("知识产权", ""),
        "下一里程碑": item.get("下一里程碑", ""),
        "来源文件": item.get("来源文件") or source_file,
    }


def need_fields(item: dict[str, Any], project_name: str, source_file: str, index: int) -> dict[str, Any]:
    need_type = item.get("需求类型", "其他")
    detail = item.get("需求明细", "")
    return {
        "需求条目": f"{project_name} - {need_type} - {index}",
        "项目名称": project_name,
        "需求类型": need_type,
        "需求明细": detail,
        "数量/规格": item.get("数量/规格", ""),
        "使用场景": item.get("使用场景", ""),
        "优先级": item.get("优先级", "待定"),
        "状态": item.get("状态", "待评估"),
        "来源文件": item.get("来源文件") or source_file,
    }


def financing_fields(item: dict[str, Any], project_name: str, source_file: str, index: int) -> dict[str, Any]:
    entry_type = item.get("类型", "其他")
    return {
        "条目": f"{project_name} - {entry_type} - {index}",
        "项目名称": project_name,
        "类型": entry_type,
        "轮次": item.get("轮次", ""),
        "金额": item.get("金额") or item.get("融资金额", ""),
        "估值": item.get("估值", ""),
        "投资方/客户": item.get("投资方/客户") or item.get("投资方", ""),
        "时间": item.get("时间", ""),
        "商业模式/资金用途": item.get("商业模式/资金用途") or item.get("资金用途", ""),
        "来源文件": item.get("来源文件") or source_file,
    }


def risk_fields(item: dict[str, Any], project_name: str, source_file: str, index: int) -> dict[str, Any]:
    issue = item.get("问题") or f"{project_name} 待确认问题 {index}"
    return {
        "问题": issue,
        "项目名称": project_name,
        "类型": item.get("类型", "其他"),
        "严重程度": item.get("严重程度", "待定"),
        "说明": item.get("说明", ""),
        "建议动作": item.get("建议动作", ""),
        "状态": item.get("状态", "待确认"),
        "来源文件": item.get("来源文件") or source_file,
    }


def compact_record(fields: dict[str, Any]) -> dict[str, Any]:
    compacted = {}
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, str):
            value = truncate(value.strip(), 90000)
        if value == "" and key not in {"负责人", "备注", "联系方式"}:
            continue
        compacted[key] = value
    return compacted


def value_to_text(value: Any) -> str:
    if isinstance(value, list):
        return "\n".join(value_to_text(item) for item in value)
    if value is None:
        return ""
    return str(value)


def append_unique_text(old_text: str, new_text: str) -> str:
    old_text = old_text.strip()
    new_text = new_text.strip()
    if not old_text:
        return new_text
    if not new_text or new_text in old_text:
        return old_text
    return f"{old_text}\n{new_text}"


def merge_multi_names(old_value: Any, new_value: Any) -> list[str]:
    names = []
    for value in [old_value, new_value]:
        if isinstance(value, list):
            for item in value:
                text = cell_to_text(item).strip()
                if text:
                    names.append(text)
        else:
            text = cell_to_text(value).strip()
            if text:
                names.extend(part.strip() for part in re_split_multi(text))
    return list(dict.fromkeys(names))


def re_split_multi(text: str) -> list[str]:
    import re

    return [part for part in re.split(r"[,，/、;；\n]", text) if part.strip()]
