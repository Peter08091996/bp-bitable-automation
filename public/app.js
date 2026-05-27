const STORAGE_KEY = "bp-tool-config-v1";
const MAX_TEXT_CHARS = 52000;

const state = {
  projects: [],
  materials: [],
  team_members: [],
  pipelines: [],
  incubation_needs: [],
  financing_events: [],
  risks: [],
  followups: []
};

const el = {};

document.addEventListener("DOMContentLoaded", () => {
  Object.assign(el, {
    apiKey: document.getElementById("apiKey"),
    baseUrl: document.getElementById("baseUrl"),
    model: document.getElementById("model"),
    rememberKey: document.getElementById("rememberKey"),
    fileInput: document.getElementById("fileInput"),
    processBtn: document.getElementById("processBtn"),
    clearConfig: document.getElementById("clearConfig"),
    clearData: document.getElementById("clearData"),
    status: document.getElementById("status"),
    projectRows: document.getElementById("projectRows"),
    jsonOutput: document.getElementById("jsonOutput"),
    projectCount: document.getElementById("projectCount"),
    materialCount: document.getElementById("materialCount"),
    teamCount: document.getElementById("teamCount"),
    needCount: document.getElementById("needCount"),
    copyJson: document.getElementById("copyJson"),
    downloadJson: document.getElementById("downloadJson"),
    downloadCsv: document.getElementById("downloadCsv")
  });

  if (window.pdfjsLib) {
    pdfjsLib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
  }

  loadConfig();
  bindEvents();
  render();
});

function bindEvents() {
  el.processBtn.addEventListener("click", processSelectedFiles);
  el.clearConfig.addEventListener("click", clearConfig);
  el.clearData.addEventListener("click", clearData);
  el.copyJson.addEventListener("click", copyJson);
  el.downloadJson.addEventListener("click", downloadJson);
  el.downloadCsv.addEventListener("click", downloadCsvZip);
}

function loadConfig() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    if (saved.apiKey) {
      el.apiKey.value = saved.apiKey;
      el.rememberKey.checked = true;
    }
    if (saved.baseUrl) el.baseUrl.value = saved.baseUrl;
    if (saved.model) el.model.value = saved.model;
  } catch {
    localStorage.removeItem(STORAGE_KEY);
  }
}

function saveConfig() {
  const config = {
    baseUrl: el.baseUrl.value.trim(),
    model: el.model.value.trim()
  };
  if (el.rememberKey.checked) config.apiKey = el.apiKey.value.trim();
  localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
}

function clearConfig() {
  localStorage.removeItem(STORAGE_KEY);
  el.apiKey.value = "";
  el.baseUrl.value = "https://api.deepseek.com";
  el.model.value = "deepseek-v4-flash";
  el.rememberKey.checked = false;
  setStatus("已清除本机保存的 API 设置。", "ok");
}

function clearData() {
  for (const key of Object.keys(state)) state[key] = [];
  el.fileInput.value = "";
  render();
  setStatus("已清空本页抽取结果。", "ok");
}

async function processSelectedFiles() {
  const files = Array.from(el.fileInput.files || []);
  if (!files.length) {
    setStatus("请先选择至少一个材料文件。", "error");
    return;
  }
  if (!el.apiKey.value.trim()) {
    setStatus("请填写自己的 DeepSeek API Key。", "error");
    return;
  }

  saveConfig();
  el.processBtn.disabled = true;

  try {
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      setStatus(`正在处理 ${index + 1}/${files.length}：${file.name}`);
      const text = await extractFileText(file);
      if (!text.trim()) throw new Error(`${file.name} 没有抽取到可用文本。`);
      const raw = await callDeepSeek(text, file.name);
      const normalized = normalizeResult(raw, file, text);
      mergeResult(normalized);
      render();
    }
    setStatus(`完成：已处理 ${files.length} 份材料。`, "ok");
  } catch (error) {
    setStatus(formatError(error), "error");
  } finally {
    el.processBtn.disabled = false;
  }
}

async function extractFileText(file) {
  const suffix = file.name.split(".").pop().toLowerCase();
  const buffer = await file.arrayBuffer();
  if (suffix === "pdf") return extractPdf(buffer);
  if (suffix === "docx") return extractDocx(buffer);
  if (suffix === "pptx") return extractPptx(buffer);
  if (suffix === "xlsx") return extractXlsx(buffer);
  return new TextDecoder("utf-8").decode(buffer);
}

async function extractPdf(buffer) {
  if (!window.pdfjsLib) throw new Error("PDF 解析库加载失败。");
  const pdf = await pdfjsLib.getDocument({ data: buffer }).promise;
  const pages = [];
  for (let i = 1; i <= pdf.numPages; i += 1) {
    const page = await pdf.getPage(i);
    const content = await page.getTextContent();
    pages.push(`[Page ${i}]\n${content.items.map((item) => item.str).join(" ")}`);
  }
  return pages.join("\n\n");
}

async function extractDocx(buffer) {
  if (!window.mammoth) throw new Error("DOCX 解析库加载失败。");
  const result = await mammoth.extractRawText({ arrayBuffer: buffer });
  return result.value || "";
}

async function extractPptx(buffer) {
  const zip = await JSZip.loadAsync(buffer);
  const slideNames = Object.keys(zip.files)
    .filter((name) => /^ppt\/slides\/slide\d+\.xml$/.test(name))
    .sort((a, b) => Number(a.match(/slide(\d+)/)[1]) - Number(b.match(/slide(\d+)/)[1]));
  const chunks = [];
  for (const name of slideNames) {
    const xml = await zip.files[name].async("text");
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    const text = Array.from(doc.getElementsByTagName("a:t")).map((node) => node.textContent).join("\n");
    if (text.trim()) chunks.push(text);
  }
  return chunks.join("\n\n");
}

async function extractXlsx(buffer) {
  const zip = await JSZip.loadAsync(buffer);
  const shared = [];
  if (zip.files["xl/sharedStrings.xml"]) {
    const xml = await zip.files["xl/sharedStrings.xml"].async("text");
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    for (const item of Array.from(doc.getElementsByTagName("si"))) {
      shared.push(Array.from(item.getElementsByTagName("t")).map((node) => node.textContent).join(""));
    }
  }
  const sheetNames = Object.keys(zip.files).filter((name) => /^xl\/worksheets\/sheet\d+\.xml$/.test(name));
  const chunks = [];
  for (const name of sheetNames) {
    const xml = await zip.files[name].async("text");
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    const values = [];
    for (const cell of Array.from(doc.getElementsByTagName("c"))) {
      const v = cell.getElementsByTagName("v")[0]?.textContent;
      if (!v) continue;
      values.push(cell.getAttribute("t") === "s" ? shared[Number(v)] || "" : v);
    }
    if (values.length) chunks.push(values.join("\n"));
  }
  return chunks.join("\n\n");
}

async function callDeepSeek(text, filename) {
  const baseUrl = el.baseUrl.value.trim().replace(/\/$/, "");
  const endpoint = baseUrl.endsWith("/chat/completions") ? baseUrl : `${baseUrl}/chat/completions`;
  const payload = {
    model: el.model.value.trim() || "deepseek-v4-flash",
    temperature: 0.1,
    response_format: { type: "json_object" },
    messages: [
      { role: "system", content: window.BP_SYSTEM_PROMPT },
      {
        role: "user",
        content: [
          "请按下面 JSON 形状抽取，字段名必须保持中文原样。",
          `JSON 形状：${JSON.stringify(window.BP_EXTRACTION_SHAPE)}`,
          `文件名：${filename}`,
          `材料文本：\n${truncate(text, MAX_TEXT_CHARS)}`
        ].join("\n\n")
      }
    ]
  };

  const response = await fetch(endpoint, {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${el.apiKey.value.trim()}`,
      "Content-Type": "application/json"
    },
    body: JSON.stringify(payload)
  });

  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`DeepSeek 请求失败：HTTP ${response.status}\n${detail}`);
  }

  const data = await response.json();
  return parseJsonContent(data.choices?.[0]?.message?.content || "");
}

function parseJsonContent(content) {
  const cleaned = content.replace(/^```json\s*/i, "").replace(/^```\s*/i, "").replace(/```$/i, "").trim();
  try {
    return JSON.parse(cleaned);
  } catch (error) {
    throw new Error(`模型返回的内容不是合法 JSON：${error.message}`);
  }
}

function normalizeResult(raw, file, text) {
  const project = { ...(raw.project || {}) };
  applyOldFieldMapping(project);
  project["项目名称"] = project["项目名称"] || project["公司名称"] || guessName(file.name);
  project["公司名称"] = project["公司名称"] || "";
  project["项目简称/产品"] = project["项目简称/产品"] || project["产品名称"] || "";
  project["项目来源"] = normalizeArray(project["项目来源"] || inferMaterialType(file.name));
  project["入库状态"] = project["入库状态"] || "待复核";
  project["行业方向"] = normalizeArray(project["行业方向"] || "其他");
  project["研发阶段"] = project["研发阶段"] || "未披露";
  project["融资阶段"] = project["融资阶段"] || "未披露";
  project["推荐评级"] = project["推荐评级"] || "C-观察";
  project["优先级"] = project["优先级"] || "P2-观察";
  project["来源文件汇总"] = file.name;
  project["资料完整度"] = Number(project["资料完整度"] || scoreCompleteness(project));
  project["AI置信度"] = Number(project["AI置信度"] || 65);

  const projectName = project["项目名称"];
  return {
    project,
    materials: [{
      "材料标题": `${projectName} - ${file.name}`,
      "项目名称": projectName,
      "材料类型": inferMaterialType(file.name),
      "文件名": file.name,
      "上传时间": new Date().toISOString(),
      "文本字符数": text.length,
      "抽取状态": "已抽取",
      "AI摘要": raw.summary || project["一句话简介"] || "",
      "抽取JSON": JSON.stringify(raw, null, 2),
      "原文摘录": truncate(text, 30000)
    }],
    team_members: normalizeRows(raw.team_members, projectName, file.name, teamRow),
    pipelines: normalizeRows(raw.pipelines, projectName, file.name, pipelineRow),
    incubation_needs: normalizeRows(raw.incubation_needs, projectName, file.name, needRow),
    financing_events: normalizeRows(raw.financing_events, projectName, file.name, financingRow),
    risks: normalizeRows(raw.risks, projectName, file.name, riskRow),
    followups: [followupRow(raw.follow_up || {}, projectName, file.name)]
  };
}

function applyOldFieldMapping(project) {
  const mapping = {
    "产品名称": "项目简称/产品",
    "核心产品/服务": "核心产品/管线",
    "业务亮点": "当前进展",
    "进展数据": "当前进展",
    "目标客户/应用场景": "疾病/应用场景",
    "融资与估值": "融资金额/估值",
    "孵化服务需求": "平台/资源需求",
    "信息完整度": "资料完整度",
    "信息状态": "入库状态"
  };
  for (const [oldKey, newKey] of Object.entries(mapping)) {
    if (project[oldKey] && !project[newKey]) project[newKey] = project[oldKey];
  }
}

function normalizeRows(rows, projectName, filename, mapper) {
  if (!Array.isArray(rows)) return [];
  return rows.map((row, index) => mapper(row || {}, projectName, filename, index + 1)).filter(Boolean);
}

function teamRow(row, projectName, filename) {
  const name = row["姓名"] || row["成员"] || "";
  if (!name) return null;
  return {
    "成员条目": `${projectName} - ${name}`,
    "项目名称": projectName,
    "姓名": name,
    "职位/角色": row["职位/角色"] || row["角色"] || "",
    "教育背景": row["教育背景"] || "",
    "工作经历": row["工作经历"] || row["背景"] || "",
    "荣誉/资源": row["荣誉/资源"] || "",
    "联系方式": row["联系方式"] || row["地区/联系方式"] || "",
    "来源文件": row["来源文件"] || filename
  };
}

function pipelineRow(row, projectName, filename, index) {
  const name = row["管线/产品名称"] || row["管线条目"] || `管线${index}`;
  return { "管线条目": `${projectName} - ${name}`, "项目名称": projectName, "来源文件": filename, ...row, "管线/产品名称": name };
}

function needRow(row, projectName, filename, index) {
  const type = row["需求类型"] || "其他";
  return { "需求条目": `${projectName} - ${type} - ${index}`, "项目名称": projectName, "来源文件": filename, "状态": "待评估", ...row, "需求类型": type };
}

function financingRow(row, projectName, filename, index) {
  const type = row["类型"] || "其他";
  return { "条目": `${projectName} - ${type} - ${index}`, "项目名称": projectName, "来源文件": filename, ...row, "类型": type };
}

function riskRow(row, projectName, filename, index) {
  const issue = row["问题"] || `${projectName} 待确认问题 ${index}`;
  return { "问题": issue, "项目名称": projectName, "来源文件": filename, "状态": "待确认", ...row };
}

function followupRow(row, projectName, filename) {
  const type = inferMaterialType(filename);
  return {
    "跟进标题": `${projectName} - ${type}复核`,
    "项目名称": projectName,
    "状态": row["状态"] || row["跟进状态"] || "待初筛",
    "下一步": row["下一步"] || "复核抽取信息，补齐联系人、融资口径和入孵诉求。",
    "负责人": row["负责人"] || "",
    "截止日期": "",
    "备注": row["备注"] || ""
  };
}

function mergeResult(result) {
  const existing = findProject(result.project);
  if (existing) mergeProject(existing, result.project);
  else state.projects.push(result.project);

  appendUnique(state.materials, result.materials, "材料标题");
  appendUnique(state.team_members, result.team_members, "成员条目");
  appendUnique(state.pipelines, result.pipelines, "管线条目");
  appendUnique(state.incubation_needs, result.incubation_needs, "需求条目");
  appendUnique(state.financing_events, result.financing_events, "条目");
  appendUnique(state.risks, result.risks, "问题");
  appendUnique(state.followups, result.followups, "跟进标题");
}

function findProject(project) {
  const identities = projectIdentities(project);
  return state.projects.find((item) => {
    const existing = projectIdentities(item);
    return [...identities].some((value) => existing.has(value));
  });
}

function projectIdentities(project) {
  return new Set(["项目名称", "公司名称", "项目简称/产品"].map((key) => String(project[key] || "").trim()).filter(Boolean));
}

function mergeProject(target, incoming) {
  for (const [key, value] of Object.entries(incoming)) {
    if (["项目来源", "行业方向"].includes(key)) {
      target[key] = [...new Set([...normalizeArray(target[key]), ...normalizeArray(value)])];
    } else if (["当前进展", "知识产权/资质", "平台/资源需求", "关键风险", "待确认事项", "来源文件汇总"].includes(key)) {
      target[key] = appendText(target[key], value);
    } else if (!target[key] && value) {
      target[key] = value;
    } else if (target[key] && value && target[key] !== value && ["公司名称", "研发阶段", "融资阶段", "融资金额/估值"].includes(key)) {
      target["待确认事项"] = appendText(target["待确认事项"], `${key} 不同材料存在差异：已有「${target[key]}」；新材料「${value}」。`);
    }
  }
}

function appendUnique(target, rows, key) {
  const seen = new Set(target.map((row) => row[key]));
  for (const row of rows) {
    if (!row[key] || seen.has(row[key])) continue;
    target.push(row);
    seen.add(row[key]);
  }
}

function render() {
  el.projectCount.textContent = state.projects.length;
  el.materialCount.textContent = state.materials.length;
  el.teamCount.textContent = state.team_members.length;
  el.needCount.textContent = state.incubation_needs.length;

  if (!state.projects.length) {
    el.projectRows.innerHTML = `<tr><td colspan="6" class="empty">暂无结果</td></tr>`;
  } else {
    el.projectRows.innerHTML = state.projects.map((project) => `
      <tr>
        <td>${escapeHtml(project["项目名称"])}</td>
        <td>${escapeHtml(project["公司名称"])}</td>
        <td>${escapeHtml(normalizeArray(project["项目来源"]).join("、"))}</td>
        <td>${escapeHtml(normalizeArray(project["行业方向"]).join("、"))}</td>
        <td>${escapeHtml(project["研发阶段"] || "")}</td>
        <td>${escapeHtml(project["推荐评级"] || "")}</td>
      </tr>
    `).join("");
  }

  el.jsonOutput.value = JSON.stringify(exportData(), null, 2);
}

function exportData() {
  return {
    projects: state.projects,
    materials: state.materials,
    team_members: state.team_members,
    pipelines: state.pipelines,
    incubation_needs: state.incubation_needs,
    financing_events: state.financing_events,
    risks: state.risks,
    followups: state.followups
  };
}

async function copyJson() {
  await navigator.clipboard.writeText(JSON.stringify(exportData(), null, 2));
  setStatus("JSON 已复制。", "ok");
}

function downloadJson() {
  downloadBlob("project-extraction.json", JSON.stringify(exportData(), null, 2), "application/json;charset=utf-8");
}

async function downloadCsvZip() {
  const zip = new JSZip();
  const data = exportData();
  for (const [name, rows] of Object.entries(data)) {
    zip.file(`${name}.csv`, toCsv(rows, window.TABLE_COLUMNS[name] || inferColumns(rows)));
  }
  const blob = await zip.generateAsync({ type: "blob" });
  downloadBlob("project-extraction-csv.zip", blob, "application/zip");
}

function toCsv(rows, columns) {
  const lines = [columns.join(",")];
  for (const row of rows) {
    lines.push(columns.map((col) => csvCell(row[col])).join(","));
  }
  return `\ufeff${lines.join("\n")}`;
}

function csvCell(value) {
  const text = Array.isArray(value) ? value.join("、") : String(value ?? "");
  return `"${text.replace(/"/g, '""')}"`;
}

function inferColumns(rows) {
  return [...new Set(rows.flatMap((row) => Object.keys(row)))];
}

function downloadBlob(filename, content, type) {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function inferMaterialType(filename) {
  const lower = filename.toLowerCase();
  if (filename.includes("入孵") || filename.includes("申请") || filename.includes("入驻")) return "入孵申请";
  if (lower.includes("bp") || lower.includes("deck") || lower.includes("pitch")) return "BP";
  return "项目材料";
}

function guessName(filename) {
  return filename.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ").replace(/\(\d+\)/g, "").trim() || "未命名项目";
}

function scoreCompleteness(project) {
  const fields = ["一句话简介", "核心产品/管线", "当前进展", "研发阶段", "商业模式", "融资阶段", "知识产权/资质", "平台/资源需求", "疾病/应用场景"];
  const count = fields.filter((key) => String(project[key] || "").trim()).length;
  return Math.round((count / fields.length) * 100);
}

function normalizeArray(value) {
  if (Array.isArray(value)) return value.map(String).filter(Boolean);
  if (!value) return [];
  return String(value).split(/[,，/、;；\n]/).map((item) => item.trim()).filter(Boolean);
}

function appendText(oldValue, newValue) {
  const oldText = Array.isArray(oldValue) ? oldValue.join("、") : String(oldValue || "").trim();
  const newText = Array.isArray(newValue) ? newValue.join("、") : String(newValue || "").trim();
  if (!oldText) return newText;
  if (!newText || oldText.includes(newText)) return oldText;
  return `${oldText}\n${newText}`;
}

function truncate(text, limit) {
  return text.length > limit ? `${text.slice(0, limit)}\n...[已截断]` : text;
}

function setStatus(message, type = "") {
  el.status.textContent = message;
  el.status.className = `status ${type}`.trim();
}

function formatError(error) {
  const message = error?.message || String(error);
  if (message.includes("Failed to fetch")) {
    return "请求失败：浏览器可能无法直连 DeepSeek API。请检查网络，或把 API Base URL 改为你自己的 OpenAI 兼容代理地址。";
  }
  return message;
}

function escapeHtml(value) {
  return String(value || "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#039;"
  }[char]));
}
