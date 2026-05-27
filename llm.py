from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from extractors import truncate


SYSTEM_PROMPT = """你是企业孵化项目材料信息抽取助手。
请从 BP、入孵申请、项目介绍等材料中抽取适合写入飞书多维表格的结构化信息。
要求：
1. 只输出 JSON，不要 Markdown。
2. 不确定的信息留空字符串或空数组，不要编造。
3. 行业方向只能尽量使用：IVD、创新药、细胞治疗、合成生物、类器官、医疗器械、科研服务、人工智能、教育科技、大数据、脑机接口、其他。
4. 项目来源只能使用：BP、入孵申请、项目材料、人工补充、其他。
5. 研发阶段只能使用：未披露、概念验证、临床前、IND准备、临床I期、临床II期、临床III期、注册/上市、商业化、非生物医药。
6. 推荐评级只能使用：A-优先推进、B-继续跟进、C-观察、D-暂缓。
7. 资料完整度和 AI置信度为 0-100 整数。
8. 如果同一材料中有实验室、设备、危废、办公室、平台资源等诉求，请拆成 incubation_needs。
9. 如果材料看起来是入孵申请，请项目来源填入孵申请；如果是公司 deck/BP，请填 BP。
"""


JSON_SHAPE = {
    "project": {
        "项目名称": "",
        "公司名称": "",
        "项目简称/产品": "",
        "项目来源": [],
        "入库状态": "待复核",
        "孵化类型": "待定",
        "项目阶段": "待初筛",
        "行业方向": [],
        "细分赛道": "",
        "疾病/应用场景": "",
        "核心产品/管线": "",
        "一句话简介": "",
        "当前进展": "",
        "研发阶段": "未披露",
        "商业模式": "",
        "融资阶段": "未披露",
        "融资金额/估值": "",
        "知识产权/资质": "",
        "平台/资源需求": "",
        "关键风险": "",
        "待确认事项": "",
        "资料完整度": 0,
        "AI置信度": 0,
        "推荐评级": "C-观察",
        "优先级": "P2-观察",
        "负责人": "",
        "下一步": "",
    },
    "team_members": [
        {"姓名": "", "项目名称": "", "职位/角色": "", "教育背景": "", "工作经历": "", "荣誉/资源": "", "联系方式": "", "来源文件": ""}
    ],
    "pipelines": [
        {"管线/产品名称": "", "项目名称": "", "适应症/应用场景": "", "研发阶段": "未披露", "研发内容": "", "技术优势": "", "关键数据/设备": "", "知识产权": "", "下一里程碑": "", "来源文件": ""}
    ],
    "incubation_needs": [
        {"需求类型": "其他", "项目名称": "", "需求明细": "", "数量/规格": "", "使用场景": "", "优先级": "待定", "状态": "待评估", "来源文件": ""}
    ],
    "financing_events": [
        {"类型": "其他", "项目名称": "", "轮次": "", "金额": "", "估值": "", "投资方/客户": "", "时间": "", "商业模式/资金用途": "", "来源文件": ""}
    ],
    "risks": [
        {"问题": "", "项目名称": "", "类型": "其他", "严重程度": "待定", "说明": "", "建议动作": "", "状态": "待确认", "来源文件": ""}
    ],
    "follow_up": {"状态": "待初筛", "下一步": "", "负责人": "", "备注": ""},
    "summary": "",
}


class LLMError(RuntimeError):
    pass


def llm_extract(text: str, filename: str) -> dict[str, Any]:
    api_key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise LLMError("DEEPSEEK_API_KEY / OPENAI_API_KEY 未配置。")

    provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
    default_base_url = "https://api.deepseek.com" if provider == "deepseek" or os.environ.get("DEEPSEEK_API_KEY") else "https://api.openai.com/v1"
    default_model = "deepseek-v4-flash" if provider == "deepseek" or os.environ.get("DEEPSEEK_API_KEY") else "gpt-4.1-mini"
    base_url = os.environ.get("OPENAI_BASE_URL", default_base_url).rstrip("/")
    model = os.environ.get("OPENAI_MODEL", default_model)
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "请按下面 JSON 形状抽取。字段名必须保持中文原样。\n"
                    f"JSON 形状：{json.dumps(JSON_SHAPE, ensure_ascii=False)}\n\n"
                    f"文件名：{filename}\n\nBP文本：\n{truncate(text, 50000)}"
                ),
            },
        ],
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise LLMError(f"LLM HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"LLM 请求失败：{exc.reason}") from exc

    content = data["choices"][0]["message"]["content"]
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMError("LLM 返回内容不是合法 JSON。") from exc
