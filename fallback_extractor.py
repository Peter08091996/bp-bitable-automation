from __future__ import annotations

import re
from pathlib import Path
from typing import Any


SECTION_PATTERNS = {
    "product": ["CORE PRODUCT", "PRODUCT WORKFLOW", "PLATFORM LOOP", "核心产品", "产品命题"],
    "market": ["CHINA MARKET CEILING", "GLOBAL CEILING", "市场口径", "中国市场", "全球天花板"],
    "traction": ["GLOBAL PULL", "COMMUNITY", "社群"],
    "business_model": ["BUSINESS MODEL", "商业模式"],
    "team": ["TEAM", "团队"],
    "financing": ["VALUATION BRIDGE", "融资计划及估值"],
    "competitors": ["COMPARE", "产品对标"],
    "channel": ["CHANNEL LOGIC", "KOL投放"],
}


def fallback_extract(text: str, filename: str) -> dict[str, Any]:
    sections = split_sections(text)
    project_name = guess_project_name(text, filename)
    company_name = guess_company_name(text, filename)
    product_text = best_section(sections, "product") or first_sentence(text)
    traction_text = best_section(sections, "traction")
    market_text = best_section(sections, "market")
    financing_text = best_section(sections, "financing")
    team_text = best_section(sections, "team")

    industry = guess_industry(text)
    stage = "成长期" if re.search(r"(MAU|注册用户|融资|客户|收入|FDA|临床)", text, re.I) else "待初筛"

    project = {
        "项目名称": project_name,
        "公司名称": company_name,
        "产品名称": project_name if project_name != company_name else "",
        "孵化类型": "待定",
        "项目阶段": stage,
        "行业方向": industry,
        "信息状态": "待复核",
        "一句话简介": one_liner(text, product_text),
        "核心产品/服务": compact(product_text, 1000),
        "业务亮点": compact("\n".join([traction_text, best_metrics(text)]), 1000),
        "技术/壁垒": compact(best_section(sections, "product") + "\n" + find_sentences(text, ["壁垒", "引擎", "平台", "专利", "技术"]), 1000),
        "目标客户/应用场景": compact(find_sentences(text, ["用户", "客户", "学生", "机构", "医院", "学校", "B 端", "G 端", "C 端"]), 1000),
        "市场情况": compact(market_text, 1500),
        "进展数据": compact(best_metrics(text), 1000),
        "商业模式": compact(best_section(sections, "business_model"), 1200),
        "团队摘要": compact(team_text, 1500),
        "竞品/对标": compact(best_section(sections, "competitors"), 800),
        "融资与估值": compact(financing_text, 1200),
        "知识产权/资质": compact(find_sentences(text, ["专利", "软著", "FDA", "NMPA", "资质", "认证"]), 800),
        "孵化服务需求": "",
        "待确认事项": "需人工确认公司主体、联系人、融资历史、融资金额、估值口径和孵化诉求。",
        "AI置信度": 55,
    }

    team_members = extract_team_members(team_text, project_name, filename)
    financing_events = extract_financing_events(financing_text, project_name, filename)

    return {
        "project": project,
        "team_members": team_members,
        "financing_events": financing_events,
        "follow_up": {
            "跟进状态": "待初筛",
            "下一步": "复核抽取信息，并向项目方补充工商信息、联系人、融资材料和孵化服务需求。",
            "负责人": "",
            "备注": "规则抽取结果，建议用 LLM 模式复核。",
        },
        "summary": project["一句话简介"],
    }


def split_sections(text: str) -> dict[str, str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    markers: list[tuple[str, int]] = []
    for idx, line in enumerate(lines):
        normalized = normalize_heading(line)
        for key, patterns in SECTION_PATTERNS.items():
            if any(heading_matches(normalized, pattern) for pattern in patterns):
                markers.append((key, idx))
                break

    sections: dict[str, list[str]] = {}
    for marker_index, (key, start) in enumerate(markers):
        end = markers[marker_index + 1][1] if marker_index + 1 < len(markers) else min(len(lines), start + 80)
        sections.setdefault(key, []).extend(lines[start:end])
    return {key: "\n".join(value) for key, value in sections.items()}


def normalize_heading(text: str) -> str:
    return re.sub(r"[^A-Z0-9\u4e00-\u9fff]+", "", text.upper())


def heading_matches(normalized_line: str, pattern: str) -> bool:
    normalized_pattern = normalize_heading(pattern)
    if not normalized_pattern:
        return False
    if normalized_line == normalized_pattern:
        return True
    return len(normalized_pattern) >= 6 and normalized_pattern in normalized_line and len(normalized_line) <= 80


def best_section(sections: dict[str, str], key: str) -> str:
    return sections.get(key, "").strip()


def guess_project_name(text: str, filename: str) -> str:
    product_match = re.search(r"\b(Paper2Gal)\b", text, re.I)
    if product_match:
        return product_match.group(1)
    for pattern in [r"项目名称[:：]\s*([^\n]+)", r"产品名称[:：]\s*([^\n]+)", r"公司名称[:：]\s*([^\n]+)"]:
        match = re.search(pattern, text)
        if match:
            return clean_name(match.group(1))
    return clean_name(Path(filename).stem)


def guess_company_name(text: str, filename: str) -> str:
    if re.search(r"\bMIRAKO\b", text, re.I) or "mirako" in filename.lower():
        return "MIRAKO"
    match = re.search(r"([\u4e00-\u9fffA-Za-z0-9（）()·]+(?:公司|科技|生物|医药|医疗)[\u4e00-\u9fffA-Za-z0-9（）()·]*)", text)
    return clean_name(match.group(1)) if match else ""


def clean_name(value: str) -> str:
    value = re.sub(r"\(\d+\)", "", value)
    value = re.sub(r"[_\-]+", " ", value)
    value = value.replace("company deck", "").replace("Company Deck", "")
    return value.strip(" -_：:()（）")


def guess_industry(text: str) -> list[str]:
    tags = []
    checks = [
        ("IVD", ["IVD", "诊断", "检测"]),
        ("创新药", ["创新药", "药物", "肿瘤", "临床"]),
        ("细胞治疗", ["细胞治疗", "CAR-T"]),
        ("合成生物", ["合成生物", "细胞肉", "培养肉"]),
        ("类器官", ["类器官"]),
        ("医疗器械", ["医疗器械", "器械"]),
        ("科研服务", ["科研服务", "测序", "组学"]),
        ("人工智能", ["AI", "人工智能", "Agent", "生成式"]),
        ("教育科技", ["学习", "教育", "学生"]),
        ("大数据", ["数据", "大数据"]),
        ("脑机接口", ["脑机"]),
    ]
    for tag, needles in checks:
        if any(needle.lower() in text.lower() for needle in needles):
            tags.append(tag)
    return tags or ["其他"]


def one_liner(text: str, product_text: str) -> str:
    for line in product_text.splitlines():
        if len(line) >= 15 and not line.startswith("[Page") and "Source:" not in line:
            return compact(line, 180)
    return compact(first_sentence(text), 180)


def first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"[。.!?？]", text)
    return parts[0] if parts else text[:120]


def find_sentences(text: str, keywords: list[str]) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    hits = [line for line in lines if any(keyword.lower() in line.lower() for keyword in keywords)]
    return "\n".join(hits[:12])


def best_metrics(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    metric_lines = []
    for idx, line in enumerate(lines):
        if re.search(r"(\d+(\.\d+)?\s*(万|亿|%|美元|人民币|usd|MAU|注册|粉|用户|家|w|k))", line, re.I):
            window = lines[max(0, idx - 1) : min(len(lines), idx + 2)]
            metric_lines.append(" ".join(window))
    return "\n".join(dict.fromkeys(metric_lines[:16]))


def extract_team_members(team_text: str, project_name: str, filename: str) -> list[dict[str, str]]:
    members = []
    for line in team_text.splitlines():
        match = re.match(r"([A-Za-z0-9\u4e00-\u9fff·]{2,20})[，,]\s*(\d{2})岁[，,]\s*([^\n]+)", line.strip())
        if match:
            members.append({
                "成员": match.group(1),
                "项目名称": project_name,
                "角色": "",
                "背景": line.strip(),
                "地区/联系方式": match.group(3),
                "来源文件": filename,
            })
    return members[:20]


def extract_financing_events(financing_text: str, project_name: str, filename: str) -> list[dict[str, str]]:
    events = []
    for line in financing_text.splitlines():
        if any(word in line for word in ["融资", "估值", "需求资金", "投资"]):
            events.append({
                "融资条目": compact(f"{project_name} - {line}", 120),
                "项目名称": project_name,
                "轮次": "",
                "融资金额": "",
                "估值": "",
                "投资方": "",
                "时间": "",
                "资金用途": line,
                "来源文件": filename,
            })
    return events[:10]


def compact(text: str, limit: int) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text or "").strip()
    return text if len(text) <= limit else text[: limit - 8].rstrip() + "...[截断]"
