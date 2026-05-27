from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from config import SCHEMA_PATH


CORE_PROJECT_FIELDS = [
    "一句话简介",
    "核心产品/管线",
    "当前进展",
    "研发阶段",
    "商业模式",
    "融资阶段",
    "知识产权/资质",
    "平台/资源需求",
    "疾病/应用场景",
]

OLD_TO_NEW_PROJECT_FIELDS = {
    "产品名称": "项目简称/产品",
    "核心产品/服务": "核心产品/管线",
    "业务亮点": "当前进展",
    "进展数据": "当前进展",
    "目标客户/应用场景": "疾病/应用场景",
    "融资与估值": "融资金额/估值",
    "孵化服务需求": "平台/资源需求",
    "信息完整度": "资料完整度",
    "信息状态": "入库状态",
}


def load_schema(path: Path = SCHEMA_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def table_by_key(schema: dict[str, Any], key: str) -> dict[str, Any]:
    for table in schema["tables"]:
        if table["key"] == key:
            return table
    raise KeyError(key)


def schema_options(schema: dict[str, Any], table_key: str, field_name: str) -> list[str]:
    table = table_by_key(schema, table_key)
    for field in table["fields"]:
        if field["field_name"] == field_name:
            return [item["name"] for item in field.get("property", {}).get("options", [])]
    return []


def normalize_result(result: dict[str, Any], filename: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    schema = schema or load_schema()
    project = dict(result.get("project") or {})
    for old_key, new_key in OLD_TO_NEW_PROJECT_FIELDS.items():
        if old_key in project and not project.get(new_key):
            project[new_key] = project.get(old_key)

    if not project.get("项目名称"):
        project["项目名称"] = guess_name_from_filename(filename)
    project.setdefault("公司名称", "")
    project.setdefault("项目简称/产品", project.get("产品名称", ""))
    project.setdefault("项目来源", [infer_material_type(filename)])
    project.setdefault("入库状态", "待复核")
    project.setdefault("孵化类型", "待定")
    project.setdefault("项目阶段", "待初筛")
    project.setdefault("细分赛道", "")
    project.setdefault("疾病/应用场景", project.get("目标客户/应用场景", ""))
    project.setdefault("核心产品/管线", project.get("核心产品/服务", ""))
    project.setdefault("一句话简介", "")
    project.setdefault("当前进展", project.get("业务亮点") or project.get("进展数据") or "")
    project.setdefault("研发阶段", guess_research_stage(project))
    project.setdefault("商业模式", "")
    project.setdefault("融资阶段", guess_financing_stage(project))
    project.setdefault("融资金额/估值", project.get("融资与估值", ""))
    project.setdefault("知识产权/资质", "")
    project.setdefault("平台/资源需求", project.get("孵化服务需求", ""))
    project.setdefault("关键风险", "")
    project.setdefault("待确认事项", "工商信息、联系人、融资历史、当前融资需求需人工复核。")
    project.setdefault("负责人", "")
    project.setdefault("下一步", "")
    project.setdefault("优先级", "P2-观察")
    project["来源文件汇总"] = filename

    project["项目来源"] = normalize_multi_select(project.get("项目来源"), schema_options(schema, "projects", "项目来源"), fallback=infer_material_type(filename))
    project["行业方向"] = normalize_multi_select(project.get("行业方向"), schema_options(schema, "projects", "行业方向"), fallback="其他")
    project.setdefault("推荐评级", recommended_rating(project))
    for single_field in ["入库状态", "孵化类型", "项目阶段", "研发阶段", "融资阶段", "推荐评级", "优先级"]:
        options = schema_options(schema, "projects", single_field)
        if options:
            default = recommended_rating(project) if single_field == "推荐评级" else ("P2-观察" if single_field == "优先级" else options[0])
            project[single_field] = normalize_single_select(project.get(single_field), options, default)

    project["AI置信度"] = clamp_number(project.get("AI置信度"), 0, 100, default=65)
    project["资料完整度"] = clamp_number(project.get("资料完整度"), 0, 100, default=score_completeness(project))

    for key, value in list(project.items()):
        if isinstance(value, str):
            project[key] = value.strip()

    normalized = {
        "project": project,
        "team_members": normalize_team_members(result.get("team_members"), project["项目名称"], filename),
        "pipelines": normalize_child_rows(result.get("pipelines"), project["项目名称"], filename),
        "incubation_needs": normalize_child_rows(result.get("incubation_needs"), project["项目名称"], filename),
        "financing_events": normalize_financing_rows(result.get("financing_events"), project["项目名称"], filename),
        "risks": normalize_child_rows(result.get("risks"), project["项目名称"], filename),
        "follow_up": normalize_follow_up(result.get("follow_up"), project),
        "summary": str(result.get("summary") or project.get("一句话简介") or "").strip(),
        "raw_model_result": result,
    }
    if not normalized["pipelines"] and project.get("核心产品/管线"):
        normalized["pipelines"] = [{
            "项目名称": project["项目名称"],
            "管线/产品名称": project.get("项目简称/产品") or project["项目名称"],
            "适应症/应用场景": project.get("疾病/应用场景", ""),
            "研发阶段": project.get("研发阶段", "未披露"),
            "研发内容": project.get("核心产品/管线", ""),
            "技术优势": project.get("当前进展", ""),
            "关键数据/设备": "",
            "知识产权": project.get("知识产权/资质", ""),
            "下一里程碑": project.get("下一步", ""),
            "来源文件": filename,
        }]
    return normalized


def normalize_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def normalize_multi_select(value: Any, options: list[str], fallback: str = "其他") -> list[str]:
    if value is None:
        values: list[str] = []
    elif isinstance(value, list):
        values = [str(item).strip() for item in value if str(item).strip()]
    else:
        values = [item.strip() for item in re.split(r"[,，/、;；\n]", str(value)) if item.strip()]

    matched = [item for item in values if item in options]
    if not matched:
        for item in values:
            if "AI" in item.upper() or "人工智能" in item:
                matched.append("人工智能")
            if "教育" in item or "学习" in item:
                matched.append("教育科技")
            if "诊断" in item or "IVD" in item.upper():
                matched.append("IVD")
            if "药" in item or "DPN" in item.upper():
                matched.append("创新药")
            if "合成" in item:
                matched.append("合成生物")
        matched = list(dict.fromkeys(item for item in matched if item in options))
    return matched or ([fallback] if fallback in options else options[:1])


def normalize_single_select(value: Any, options: list[str], default: str) -> str:
    if value in options:
        return str(value)
    text = str(value or "")
    for option in options:
        if option in text:
            return option
    return default


def clamp_number(value: Any, minimum: int, maximum: int, default: int) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def score_completeness(project: dict[str, Any]) -> int:
    filled = sum(1 for key in CORE_PROJECT_FIELDS if str(project.get(key) or "").strip())
    return round(filled / len(CORE_PROJECT_FIELDS) * 100)


def recommended_rating(project: dict[str, Any]) -> str:
    text = "\n".join(str(project.get(key) or "") for key in ["当前进展", "融资金额/估值", "知识产权/资质", "平台/资源需求"])
    if any(mark in text for mark in ["MAU", "注册", "收入", "FDA", "临床", "融资", "客户", "专利", "IND"]):
        return "B-继续跟进"
    return "C-观察"


def guess_name_from_filename(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[\-_]+", " ", stem)
    stem = re.sub(r"\(\d+\)", "", stem)
    return stem.strip() or "未命名项目"


def now_ms() -> int:
    return int(time.time() * 1000)


def infer_material_type(filename: str) -> str:
    lower = filename.lower()
    if any(mark in filename for mark in ["入孵", "申请", "入驻"]):
        return "入孵申请"
    if any(mark in lower for mark in ["bp", "deck", "pitch"]):
        return "BP"
    return "项目材料"


def guess_research_stage(project: dict[str, Any]) -> str:
    text = "\n".join(str(project.get(key) or "") for key in ["核心产品/管线", "当前进展", "研发阶段"])
    if "IND" in text or "临床试验申请" in text:
        return "IND准备"
    if "临床前" in text or "毒理" in text or "药代" in text:
        return "临床前"
    if "上市" in text:
        return "注册/上市"
    if "临床III" in text or "III期" in text:
        return "临床III期"
    if "临床II" in text or "II期" in text:
        return "临床II期"
    if "临床I" in text or "I期" in text:
        return "临床I期"
    if "验证" in text:
        return "概念验证"
    if any(word in text for word in ["AI", "学习", "用户", "MAU"]):
        return "非生物医药"
    return "未披露"


def guess_financing_stage(project: dict[str, Any]) -> str:
    text = str(project.get("融资金额/估值") or project.get("融资与估值") or "")
    for stage in ["Pre-A", "A轮", "天使轮", "种子轮"]:
        if stage in text:
            return stage
    if text.strip() == "无" or "没有融资" in text:
        return "未融资"
    if "融资" in text:
        return "未披露"
    return "未披露"


def normalize_team_members(value: Any, project_name: str, filename: str) -> list[dict[str, Any]]:
    rows = normalize_list(value)
    out = []
    for item in rows:
        name = item.get("姓名") or item.get("成员") or item.get("name")
        if not str(name or "").strip():
            continue
        out.append({
            "项目名称": item.get("项目名称") or project_name,
            "姓名": str(name).strip(),
            "职位/角色": item.get("职位/角色") or item.get("角色") or "",
            "教育背景": item.get("教育背景") or "",
            "工作经历": item.get("工作经历") or item.get("背景") or "",
            "荣誉/资源": item.get("荣誉/资源") or "",
            "联系方式": item.get("联系方式") or item.get("地区/联系方式") or "",
            "来源文件": item.get("来源文件") or filename,
        })
    return out


def normalize_child_rows(value: Any, project_name: str, filename: str) -> list[dict[str, Any]]:
    rows = normalize_list(value)
    for item in rows:
        item.setdefault("项目名称", project_name)
        item.setdefault("来源文件", filename)
    return rows


def normalize_financing_rows(value: Any, project_name: str, filename: str) -> list[dict[str, Any]]:
    rows = normalize_list(value)
    out = []
    for item in rows:
        out.append({
            "项目名称": item.get("项目名称") or project_name,
            "类型": item.get("类型") or ("当前融资计划" if item.get("资金用途") else "其他"),
            "轮次": item.get("轮次", ""),
            "金额": item.get("金额") or item.get("融资金额") or "",
            "估值": item.get("估值", ""),
            "投资方/客户": item.get("投资方/客户") or item.get("投资方") or "",
            "时间": item.get("时间", ""),
            "商业模式/资金用途": item.get("商业模式/资金用途") or item.get("资金用途") or "",
            "来源文件": item.get("来源文件") or filename,
        })
    return out


def normalize_follow_up(value: Any, project: dict[str, Any]) -> dict[str, Any]:
    follow_up = dict(value or {})
    return {
        "状态": follow_up.get("状态") or follow_up.get("跟进状态") or "待初筛",
        "下一步": follow_up.get("下一步") or project.get("下一步") or "复核抽取信息，补齐联系人、融资口径和入孵诉求。",
        "负责人": follow_up.get("负责人", ""),
        "备注": follow_up.get("备注", ""),
    }
