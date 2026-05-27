from __future__ import annotations

import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

import cgi
import html
import json
import os
import re
import shutil
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from config import ROOT, UPLOAD_DIR, env_bool, feishu_app_token, load_env
from extractors import ExtractionError, SUPPORTED_EXTENSIONS, extract_text
from fallback_extractor import fallback_extract
from llm import LLMError, llm_extract
from schema_utils import load_schema, normalize_result
from sync import feishu_is_configured, sync_to_feishu


load_env()
UPLOAD_DIR.mkdir(exist_ok=True)


class BPHandler(BaseHTTPRequestHandler):
    server_version = "BPBitableAutomation/0.1"

    def do_GET(self) -> None:
        if self.path in {"/", "/index.html"}:
            self.respond_html(render_index())
        elif self.path == "/health":
            self.respond_json({"ok": True})
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        if self.path not in {"/upload", "/api/upload"}:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        wants_json = self.path == "/api/upload" or "application/json" in self.headers.get("Accept", "")
        try:
            result = self.handle_upload()
        except Exception as exc:
            if wants_json:
                self.respond_json({"ok": False, "error": str(exc)}, status=500)
            else:
                self.respond_html(render_error(exc), status=500)
            return

        if wants_json:
            self.respond_json({"ok": True, **result})
        else:
            self.respond_html(render_result(result))

    def handle_upload(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("请使用 multipart/form-data 上传文件。")

        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={"REQUEST_METHOD": "POST", "CONTENT_TYPE": content_type},
        )
        file_item = form["bp_file"] if "bp_file" in form else None
        if file_item is None or not getattr(file_item, "filename", None):
            raise ValueError("没有收到 BP 文件。")

        filename = safe_filename(file_item.filename)
        if Path(filename).suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"暂不支持该文件类型。支持：{', '.join(sorted(SUPPORTED_EXTENSIONS))}")

        upload_path = unique_path(UPLOAD_DIR / filename)
        with upload_path.open("wb") as output:
            shutil.copyfileobj(file_item.file, output)

        doc = extract_text(upload_path)
        schema = load_schema()
        extractor_used = "rule_based"
        try:
            if os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY"):
                raw = llm_extract(doc.text, doc.filename)
                extractor_used = "llm"
            else:
                raw = fallback_extract(doc.text, doc.filename)
        except LLMError:
            raw = fallback_extract(doc.text, doc.filename)
            extractor_used = "rule_based_after_llm_error"

        normalized = normalize_result(raw, doc.filename, schema)
        dry_run = env_bool("DRY_RUN", default=not feishu_is_configured())
        sync_result = {"mode": "dry_run", "message": "未写入飞书；配置 Feishu 后可自动入库。"}
        if not dry_run:
            sync_result = {"mode": "feishu", **sync_to_feishu(normalized, doc.text, doc.filename)}

        return {
            "extractor": extractor_used,
            "source_file": doc.filename,
            "text_chars": len(doc.text),
            "upload_path": str(upload_path),
            "dry_run": dry_run,
            "sync": sync_result,
            "data": normalized,
        }

    def respond_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def respond_html(self, html_text: str, status: int = 200) -> None:
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        print("%s - %s" % (self.address_string(), fmt % args))


def safe_filename(filename: str) -> str:
    name = Path(filename).name
    name = re.sub(r"[^\w.\-\u4e00-\u9fff（）()]+", "_", name)
    return name or "bp_file"


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(1, 1000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("上传文件重名过多。")


def config_status() -> dict[str, bool | str | None]:
    return {
        "LLM_PROVIDER": os.environ.get("LLM_PROVIDER") or ("deepseek" if os.environ.get("DEEPSEEK_API_KEY") else "openai-compatible"),
        "LLM_API_KEY": bool(os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY")),
        "LLM_BASE_URL": os.environ.get("OPENAI_BASE_URL", ""),
        "LLM_MODEL": os.environ.get("OPENAI_MODEL", ""),
        "FEISHU_APP_ID": bool(os.environ.get("FEISHU_APP_ID")),
        "FEISHU_APP_SECRET": bool(os.environ.get("FEISHU_APP_SECRET")),
        "FEISHU_BASE_APP_TOKEN": bool(feishu_app_token()),
        "DRY_RUN": env_bool("DRY_RUN", default=not feishu_is_configured()),
    }


def render_index() -> str:
    status = config_status()
    status_rows = "".join(
        f"<li><code>{html.escape(str(key))}</code>: {'已配置' if value is True else '未配置' if value is False else html.escape(str(value))}</li>"
        for key, value in status.items()
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>BP 自动入库</title>
  <style>
    :root {{ color-scheme: light; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    body {{ margin: 0; background: #f6f7f9; color: #1f2937; }}
    main {{ max-width: 880px; margin: 48px auto; padding: 0 24px; }}
    h1 {{ font-size: 28px; margin: 0 0 8px; letter-spacing: 0; }}
    p {{ line-height: 1.65; }}
    form, section {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 24px; margin-top: 18px; }}
    input[type=file] {{ display: block; width: 100%; padding: 14px; border: 1px dashed #9ca3af; border-radius: 8px; background: #fafafa; }}
    button {{ margin-top: 16px; padding: 10px 16px; border: 0; border-radius: 6px; background: #155eef; color: #fff; font-size: 15px; cursor: pointer; }}
    code {{ background: #eef2ff; padding: 2px 5px; border-radius: 4px; }}
    li {{ margin: 6px 0; }}
  </style>
</head>
<body>
<main>
  <h1>BP 自动入库</h1>
  <p>上传 PDF、DOCX、PPTX、TXT 或 XLSX 后，工具会抽取项目核心信息；配置飞书后会自动写入多维表格。</p>
  <form method="post" action="/upload" enctype="multipart/form-data">
    <input type="file" name="bp_file" accept=".pdf,.docx,.pptx,.txt,.md,.csv,.xlsx" required>
    <button type="submit">上传并抽取</button>
  </form>
  <section>
    <h2>当前配置</h2>
    <ul>{status_rows}</ul>
  </section>
</main>
</body>
</html>"""


def render_result(result: dict[str, Any]) -> str:
    data = html.escape(json.dumps(result["data"], ensure_ascii=False, indent=2))
    sync = html.escape(json.dumps(result["sync"], ensure_ascii=False, indent=2))
    project_name = html.escape(result["data"]["project"].get("项目名称", ""))
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>抽取结果</title>
  <style>
    body {{ margin: 0; background: #f6f7f9; color: #1f2937; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    main {{ max-width: 1080px; margin: 36px auto; padding: 0 24px; }}
    a {{ color: #155eef; }}
    pre {{ white-space: pre-wrap; word-break: break-word; background: #111827; color: #e5e7eb; padding: 18px; border-radius: 8px; overflow: auto; }}
    section {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 20px; margin-top: 18px; }}
  </style>
</head>
<body>
<main>
  <a href="/">返回上传</a>
  <h1>{project_name}</h1>
  <p>抽取方式：<code>{html.escape(result["extractor"])}</code>；文本字符数：{result["text_chars"]}</p>
  <section><h2>同步结果</h2><pre>{sync}</pre></section>
  <section><h2>抽取 JSON</h2><pre>{data}</pre></section>
</main>
</body>
</html>"""


def render_error(exc: Exception) -> str:
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><body>
<main style="max-width:760px;margin:40px auto;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
<a href="/">返回上传</a>
<h1>处理失败</h1>
<pre style="white-space:pre-wrap;background:#fee2e2;padding:16px;border-radius:8px;">{html.escape(str(exc))}</pre>
</main></body></html>"""


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer((host, port), BPHandler)
    print(f"BP 自动入库工具已启动：http://{host}:{port}")
    print(f"工作目录：{ROOT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
