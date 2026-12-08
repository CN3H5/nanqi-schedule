"""Local bilingual schedule inference with an on-demand llama.cpp server."""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

from . import schedule_extract
from .paths import assets_dir

__all__ = ["LlmManager", "get_manager", "stop_manager"]

# 模型：Qwen3-0.6B（unsloth Q4_K_M 量化，约 397MB）。文件夹版安装包把模型内置在
# assets/models（见 build.py）；单文件版为免 exe 膨胀近 400MB 不打包，缺文件时从
# ModelScope（国内直连、无需鉴权）下载，失败逐个退回 hf-mirror / huggingface。
MODEL_REPO = "unsloth/Qwen3-0.6B-GGUF"
MODEL_FILE = "Qwen3-0.6B-Q4_K_M.gguf"
MODEL_SIZE_BYTES = 396_705_472  # 完整性校验 + 下载进度估算
MODEL_URLS = (
    f"https://modelscope.cn/models/{MODEL_REPO}/resolve/master/{MODEL_FILE}",
    f"https://hf-mirror.com/{MODEL_REPO}/resolve/main/{MODEL_FILE}",
    f"https://huggingface.co/{MODEL_REPO}/resolve/main/{MODEL_FILE}",
)

# 运行时（GitHub Releases；直连失败时逐个尝试镜像前缀）。
# 【为什么查 releases 列表而不是 latest】llama.cpp 自 v1.x 起新增了语义化版本
# 发布（只带源码与元数据，没有任何二进制资产），`/releases/latest` 会指向它；
# 真正的 Windows CPU 构建（llama-bNNNNN-bin-win-cpu-x64.zip）挂在每条构建
# release 上。所以必须翻列表，选**第一个真正带 CPU zip** 的 release。
RUNTIME_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=30"
RUNTIME_ASSET_SUFFIX = "bin-win-cpu-x64.zip"
GITHUB_MIRRORS = ("", "https://gh-proxy.com/", "https://ghproxy.net/", "https://ghfast.top/")


def select_runtime_asset(releases) -> dict | None:
    """从 `/releases` 列表（新→旧）里挑第一个带 Windows CPU x64 zip 的资产。

    v1.x 这类没有二进制的发布会被自然跳过；纯 arm64 构建不匹配（后缀是
    `bin-win-cpu-arm64.zip`）。找不到时返回 None。
    """
    if not isinstance(releases, list):
        return None
    for release in releases:
        if not isinstance(release, dict):
            continue
        for asset in release.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name", ""))
            if name.endswith(RUNTIME_ASSET_SUFFIX) and asset.get("browser_download_url"):
                return asset
    return None

SERVER_PORT_HINT = 8712
SERVER_START_TIMEOUT_S = 120.0
PARSE_TIMEOUT_S = 240.0

# llama-server 需要的 VC++ 运行时（见 LlmManager._stage_vc_runtime 的说明）。
_VC_RUNTIME_DLLS = (
    "MSVCP140.dll", "MSVCP140_1.dll", "MSVCP140_2.dll",
    "VCRUNTIME140.dll", "VCRUNTIME140_1.dll",
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_REPEATS = ("1", "daily", "weekdays", "weekly", "monthly", "yearly")
_REMINDERS = (-1, 0, 5, 10, 15, 30, 60, 1440)
_KINDS = ("schedule", "plan", "review")


def _weekday_name(moment: time.struct_time | None = None) -> str:
    return "周" + "一二三四五六日"[(moment or time.localtime()).tm_wday]


def _date_table(today: date) -> str:
    """今天起 14 天的「日期（周X）」对照表——小模型数不准日历，直接喂给它。"""
    return "；".join(
        (today + timedelta(days=offset)).isoformat() + "（周" + "一二三四五六日"[(today + timedelta(days=offset)).weekday()] + "）"
        for offset in range(14)
    )


def build_messages(text: str, categories: list[str], task: dict | None) -> list[dict]:
    """组装对话。今天日期/星期、分类候选、日期对照表是解析相对日期与分类的关键上下文，
    另附两条示例（few-shot）帮小模型对齐字段填法。"""
    today = date.today()
    system = (
        "你是「南七日程」应用的日程解析助手。今天是 " + today.isoformat() + "（" + _weekday_name() + "）。"
        "把用户的中文描述解析成一条日程或待办，只输出一个 JSON 对象，不要输出解释或 Markdown 代码块。"
        "字段定义："
        "title：日程标题，40 字以内，去掉时间、地点、提醒等已解析到其它字段的内容；"
        "date：开始日期 YYYY-MM-DD，按今天的日期推算「明天」「下周三」等相对日期，推不出来为 null；"
        "time：开始时间 HH:MM（24 小时制），推不出来为 null；"
        "endTime：结束时间 HH:MM，推不出来为 null；"
        "repeat：重复规则，只能是 \"1\"（不重复）、\"daily\"（每天）、\"weekdays\"（工作日）、\"weekly\"（每周）、\"monthly\"（每月）、\"yearly\"（每年），默认 \"1\"；"
        "reminder：提前提醒，只能是 -1（不提醒）、0（准时提醒）、5、10、15、30、60、1440 之一（分钟数），"
        "取与描述最接近的档位，用户没提到提醒时为 null；"
        "kind：\"schedule\"（日程，要到某个地方参加的事）、\"plan\"（计划/待办）或 \"review\"（复习计划），默认 \"schedule\"；"
        "priority：用户强调重要、紧急、考试时为 \"high\"，否则 \"normal\"；"
        "tags：标签数组（0 到 4 个短词，来自描述里的 #话题 或关键词）；"
        "category：分类 id，必须且只能从这个候选里选一个：" + json.dumps(categories, ensure_ascii=False) + "；"
        "notes：备注文本（地点、教师、座位、参与人等细节），没有则为空字符串。"
        "除确实推不出的字段外尽量全部填写。"
        "今天起 14 天的日期对照：" + _date_table(today) + "。"
    )
    user = "用户输入：\n" + text.strip()
    if task:
        parts = ["标题 " + str(task.get("title") or ""), "日期 " + str(task.get("date") or ""),
                 "开始 " + str(task.get("time") or "")]
        if task.get("endTime"):
            parts.append("结束 " + str(task["endTime"]))
        if task.get("repeat") and task["repeat"] != "1":
            parts.append("重复 " + str(task["repeat"]))
        if task.get("reminder") is not None:
            parts.append("提前提醒 " + str(task["reminder"]) + " 分钟")
        if task.get("kind"):
            parts.append("类型 " + str(task["kind"]))
        if task.get("priority"):
            parts.append("优先级 " + str(task["priority"]))
        if task.get("tags"):
            parts.append("标签 " + " ".join(str(tag) for tag in task["tags"]))
        if task.get("category"):
            parts.append("分类 " + str(task["category"]))
        # 多轮追问也走这条通道：前端把上一轮解析后的编辑器状态整个带过来，
        # 模型对「没提到的字段沿用原值」才有依据可抄。
        user += ("\n\n这是用户正在编辑的已有日程（" + "，".join(parts) + "）。"
                 "如果是修改指令，输出修改后的完整字段；没提到的字段沿用原值。")
    user += "\n/no_think"
    example_category = categories[0] if categories else None
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "明天下午3点到5点开组会，提前十分钟提醒"},
        {"role": "assistant", "content": json.dumps(
            {"title": "组会", "date": (today + timedelta(days=1)).isoformat(), "time": "15:00",
             "endTime": "17:00", "repeat": "1", "reminder": 10, "kind": "schedule",
             "priority": "normal", "tags": [], "category": example_category, "notes": ""},
            ensure_ascii=False)},
        {"role": "user", "content": "下周五晚上七点半在二教开班会，挺重要的"},
        {"role": "assistant", "content": json.dumps(
            {"title": "班会", "date": (today + timedelta(days=((4 - today.weekday()) % 7) + 7)).isoformat(),
             "time": "19:30", "endTime": None, "repeat": "1", "reminder": None, "kind": "schedule",
             "priority": "high", "tags": [], "category": None, "notes": "地点：二教"},
            ensure_ascii=False)},
        {"role": "user", "content": user},
    ]


_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "date": {"type": ["string", "null"]},
        "time": {"type": ["string", "null"]},
        "endTime": {"type": ["string", "null"]},
        "repeat": {"type": "string", "enum": list(_REPEATS)},
        "reminder": {"type": ["integer", "null"], "enum": list(_REMINDERS) + [None]},
        "kind": {"type": "string", "enum": list(_KINDS)},
        "priority": {"type": "string", "enum": ["normal", "high"]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "category": {"type": ["string", "null"]},
        "notes": {"type": "string"},
    },
    "required": ["title", "date", "time", "endTime", "repeat", "reminder", "kind", "priority", "tags", "category", "notes"],
}


def clean_result(raw, categories: list[str]) -> dict:
    """把模型输出收敛成编辑器敢用的字段（越界一律丢弃或回退默认）。"""
    if not isinstance(raw, dict):
        raise ValueError("AI 没有返回有效的 JSON")
    text = raw.get("title")
    title = str(text or "").strip()[:60] or None
    date = str(raw.get("date") or "").strip() or None
    if date and not _DATE_RE.match(date):
        date = None
    start = str(raw.get("time") or "").strip() or None
    if start and not _TIME_RE.match(start):
        start = None
    end = str(raw.get("endTime") or "").strip() or None
    if end and not _TIME_RE.match(end):
        end = None
    repeat = str(raw.get("repeat") or "1")
    if repeat not in _REPEATS:
        repeat = "1"
    reminder = raw.get("reminder")
    if isinstance(reminder, bool) or not isinstance(reminder, int) or reminder not in _REMINDERS:
        reminder = None
    kind = str(raw.get("kind") or "schedule")
    if kind not in _KINDS:
        kind = "schedule"
    priority = "high" if str(raw.get("priority") or "").strip() == "high" else "normal"
    tags = []
    for tag in (raw.get("tags") or [])[:4]:
        tag = str(tag or "").strip().lstrip("#")[:10]
        if tag and tag not in tags:
            tags.append(tag)
    category = str(raw.get("category") or "").strip()
    if category not in categories:
        category = None
    notes = str(raw.get("notes") or "").strip()[:2000]
    return {"title": title, "date": date, "time": start, "endTime": end, "repeat": repeat,
            "reminder": reminder, "kind": kind, "priority": priority, "tags": tags,
            "category": category, "notes": notes}


def _extract_json(content: str) -> dict:
    """从模型回复里抠出第一个 JSON 对象（容忍 ```json 围栏与前后杂字）。"""
    text = str(content or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("AI 回复里没有 JSON")
        text = text[start : end + 1]
    return json.loads(text)


# ------------------------------------------------------------------ 快捷动作
# 对编辑器里的当前日程一键完成一件事：推迟（建议更合理的开始时间）、
# 拆分（生成子步骤）、起标题（改写得更简洁）。结果只落回编辑器供确认。

_ACTION_SCHEMAS = {
    "postpone": {
        "type": "object",
        "properties": {"date": {"type": ["string", "null"]}, "time": {"type": ["string", "null"]},
                       "reason": {"type": "string"}},
        "required": ["date", "time", "reason"],
        "additionalProperties": False,
    },
    "split": {
        "type": "object",
        "properties": {"steps": {"type": "array", "items": {"type": "string"}, "maxItems": 8}},
        "required": ["steps"],
        "additionalProperties": False,
    },
    "retitle": {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
        "additionalProperties": False,
    },
}


def action_messages(action: str, task: dict) -> list[dict]:
    material = json.dumps(
        {k: task.get(k) for k in ("title", "notes", "date", "time", "endTime", "repeat",
                                  "reminder", "kind", "priority", "tags", "category")},
        ensure_ascii=False)
    system = {
        "postpone": (
            "根据这件日程的内容，建议一个更合理的开始日期与开始时间（避开凌晨；date 用 YYYY-MM-DD，"
            "time 用 24 小时制 HH:MM）。reason 用一句中文说明为什么放这里，20 字以内。只输出 JSON。"
            "今天起 14 天的日期对照：" + _date_table(date.today())
        ),
        "split": "把这件待办拆成 3~6 个能逐步完成的子步骤，按完成顺序排列；每步是动词开头的中文短语，15 字以内。只输出 JSON。",
        "retitle": "把标题改写成简洁具体的中文短语（12 字以内，去掉日期、时间等已被其它字段承载的信息）。只输出 JSON。",
    }[action]
    return [{"role": "system", "content": system},
            {"role": "user", "content": material + "\n/no_think"}]


def clean_action(action: str, raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("AI 没有返回有效的 JSON")
    if action == "postpone":
        date_value = str(raw.get("date") or "").strip() or None
        if date_value and not _DATE_RE.match(date_value):
            date_value = None
        time_value = str(raw.get("time") or "").strip() or None
        if time_value and not _TIME_RE.match(time_value):
            time_value = None
        return {"date": date_value, "time": time_value,
                "reason": str(raw.get("reason") or "").strip()[:80]}
    if action == "split":
        steps = []
        for step in (raw.get("steps") or [])[:8]:
            step = str(step or "").strip().lstrip("-•·0123456789.、 ")[:60]
            if step and step not in steps:
                steps.append(step)
        return {"steps": steps}
    return {"title": str(raw.get("title") or "").strip()[:40]}


class LlmManager:
    """下载、启动 llama-server、执行解析任务（线程安全）。"""

    def __init__(self, data_dir: Path | str) -> None:
        self.dir = Path(data_dir) / "ai"
        self.model_file = self._resolve_model_file()
        self.runtime_dir = self.dir / "runtime"
        self.server_file = self.runtime_dir / "llama-server.exe"
        self._lock = threading.RLock()
        self._download: dict = {"state": "idle", "progress": 0.0, "message": ""}
        self._job: dict = {"state": "idle", "result": None, "error": "", "seq": 0}
        self._server: subprocess.Popen | None = None
        self._server_port = 0
        self._idle_timer = None
        self._thread: threading.Thread | None = None
        atexit.register(self.stop)

    def _resolve_model_file(self) -> Path:
        """文件夹版安装包内置了模型（assets/models）——优先用内置的。

        内置文件随安装包分发、属只读资源；源码运行或单文件版（不打包模型，
        免 exe 膨胀近 400MB）没有它，落回数据目录走下载流程。
        """
        bundled = assets_dir() / "models" / MODEL_FILE
        if bundled.is_file():
            return bundled
        return self.dir / MODEL_FILE

    # ------------------------------------------------------------------ 状态

    def status(self) -> dict:
        with self._lock:
            return {
                "runtimeReady": self.server_file.is_file() and any(self.runtime_dir.glob("*.dll")),
                "modelReady": self.model_file.is_file(),
                "serverRunning": self._server is not None and self._server.poll() is None,
                "download": dict(self._download),
                "job": {k: (dict(v) if isinstance(v, dict) else v) for k, v in self._job.items()},
            }

    # ------------------------------------------------------------------ 下载

    def start_download(self) -> dict:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self.status()
            self._download = {"state": "downloading", "progress": 0.0, "message": "准备下载…"}
            self._thread = threading.Thread(target=self._download_all, daemon=True)
            self._thread.start()
            return self.status()

    def _set_download(self, progress: float, message: str) -> None:
        with self._lock:
            self._download = {"state": "downloading", "progress": round(min(progress, 100.0), 1), "message": message}

    def _download_url(self, url: str, target: Path, label: str, total: int | None,
                      mirrors: tuple[str, ...] = GITHUB_MIRRORS) -> None:
        """带进度与镜像重试的单文件下载；成功写入 target。"""
        last_error: Exception | None = None
        for mirror in mirrors:
            request = urllib.request.Request(mirror + url, headers={"User-Agent": "nanqi-schedule"})
            try:
                with urllib.request.urlopen(request, timeout=30) as response, open(target, "wb") as handle:
                    length = total
                    try:
                        length = length or int(response.headers.get("Content-Length") or 0) or None
                    except ValueError:
                        length = total
                    received = 0
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        received += len(chunk)
                        if length:
                            self._set_download(received / length * 100, f"{label} {received // (1024 * 1024)} / {length // (1024 * 1024)} MB")
                        else:
                            self._set_download(0, f"{label} {received // (1024 * 1024)} MB")
                return
            except (urllib.error.URLError, OSError) as error:
                last_error = error
                try:
                    target.unlink()
                except OSError:
                    pass
        raise ValueError(f"{label}下载失败：{last_error}。请检查网络后重试，或手动放置文件到 {self.dir}")

    def _download_runtime(self) -> None:
        """拿 llama-server.exe：翻 releases 列表选最新的带 CPU 构建的发布，解出目标 exe。"""
        if self.server_file.is_file() and any(self.runtime_dir.glob("*.dll")):
            return
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        releases = None
        last_error: Exception | None = None
        for mirror in GITHUB_MIRRORS:
            try:
                request = urllib.request.Request(mirror + RUNTIME_API, headers={"User-Agent": "nanqi-schedule"})
                with urllib.request.urlopen(request, timeout=20) as response:
                    releases = json.loads(response.read().decode("utf-8"))
                break
            except (urllib.error.URLError, OSError, ValueError) as error:
                last_error = error
        if releases is None:
            raise ValueError(f"查询 llama.cpp 发布信息失败：{last_error}")
        asset = select_runtime_asset(releases)
        if not asset:
            raise ValueError("没有找到 llama.cpp 的 Windows CPU 版压缩包（最近的发布均未附带，请稍后重试）")
        archive = self.runtime_dir / str(asset["name"])
        self._set_download(0, "下载运行时 llama-server…")
        self._download_url(str(asset.get("browser_download_url", "")), archive, "运行时", None)
        with zipfile.ZipFile(archive) as bundle:
            member = next((name for name in bundle.namelist() if os.path.basename(name) == "llama-server.exe"), None)
            if member is None:
                raise ValueError("压缩包里没有 llama-server.exe")
            # Publish the executable last, after its CPU backends and runtime DLLs.
            files = [n for n in bundle.namelist() if n.lower().endswith(".dll")]
            for name in [*files, member]:
                target = self.runtime_dir / os.path.basename(name)
                partial = target.with_suffix(target.suffix + ".part")
                with bundle.open(name) as source, partial.open("wb") as output:
                    shutil.copyfileobj(source, output)
                partial.replace(target)
        try:
            archive.unlink()
        except OSError:
            pass
        # 解出来的 exe 可能带着同目录依赖（如 ggml.dll），原样保留它们。

    def _download_model(self) -> None:
        if self.model_file.is_file():
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        partial = self.model_file.with_suffix(".part")
        last_error: Exception | None = None
        # ModelScope 在前（国内直连稳定）；hf-mirror / huggingface 只在它挂了时才碰，
        # 且镜像前缀代理是给 GitHub 用的，这里只试原始 URL。
        for url in MODEL_URLS:
            try:
                self._download_url(url, partial, "模型", MODEL_SIZE_BYTES, mirrors=("",))
            except (ValueError, OSError) as error:
                last_error = error
                continue
            if partial.stat().st_size != MODEL_SIZE_BYTES:
                raise ValueError("模型文件不完整，请重新下载")
            partial.replace(self.model_file)
            return
        raise ValueError(
            f"模型下载失败：{last_error}。请检查网络后重试，或手动放置 {MODEL_FILE} 到 {self.dir}"
        )

    def _download_all(self) -> None:
        try:
            self._download_runtime()
            self._download_model()
            with self._lock:
                self._download = {"state": "done", "progress": 100.0, "message": "下载完成，可以使用了"}
        except Exception as error:  # noqa: BLE001 - 下载失败状态必须让前端看到
            with self._lock:
                self._download = {"state": "error", "progress": 0.0, "message": str(error)}

    def remove(self) -> dict:
        """停服务并删掉下载的模型与运行时（释放磁盘）。

        内置模型（assets/models）属安装目录的只读资源，不在这里删——删了下次
        启动还得重新下载，而它本来就不占用户数据目录的磁盘。
        """
        self.stop()
        targets = [self.server_file]
        if self.model_file.is_relative_to(self.dir):
            targets.append(self.model_file)
        for target in targets:
            try:
                target.unlink()
            except OSError:
                pass
        with self._lock:
            self._download = {"state": "idle", "progress": 0.0, "message": ""}
        return self.status()

    # ------------------------------------------------------------------ 服务

    def _free_port(self) -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    def _stage_vc_runtime(self) -> None:
        """把 PySide6 自带的 VC++ 运行时复制进 runtime 目录（缺哪份补哪份）。

        【为什么需要】新 llama.cpp 构建要求较新的 MSVCP140.dll，而不少机器的
        SYSTEM32 里还是 2020 年的 14.27——llama-server 一启动就 0xC0000005
        （实测 faulting module 正是 MSVCP140.dll，连 --version 都进不去）。
        本应用必带 PySide6，其 wheel 里就有一份新运行时；把 DLL 复制到 exe
        同目录后，Windows 的 DLL 搜索优先用应用目录这份，SYSTEM32 的旧版被
        绕开。只是 app-local 复制，不装 redist、不需要管理员权限。
        """
        try:
            import PySide6

            source = Path(PySide6.__file__).parent
        except Exception:  # noqa: BLE001 - 找不到 PySide6 就退回旧行为，别挡住启动
            return
        for name in _VC_RUNTIME_DLLS:
            target = self.runtime_dir / name
            src = source / name
            if target.is_file() or not src.is_file():
                continue
            try:
                shutil.copyfile(src, target)
            except OSError:
                pass

    def _ensure_server(self) -> str:
        """确保 llama-server 已就绪，返回 `http://127.0.0.1:端口`。"""
        if self._server is not None and self._server.poll() is None:
            return f"http://127.0.0.1:{self._server_port}"
        if not self.server_file.is_file() or not self.model_file.is_file():
            raise ValueError("本地 AI 还没有就绪，请先在「设置」里下载模型")
        self.dir.mkdir(parents=True, exist_ok=True)
        self._stage_vc_runtime()
        port = SERVER_PORT_HINT
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                port = self._free_port()
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._server = subprocess.Popen(
            [
                str(self.server_file), "-m", str(self.model_file),
                "--host", "127.0.0.1", "--port", str(port),
                "--ctx-size", "4096", "--parallel", "1", "--threads", str(min(6, os.cpu_count() or 4)),
                "--timeout", "600",
            ],
            cwd=str(self.runtime_dir), creationflags=flags,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self._server_port = port
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + SERVER_START_TIMEOUT_S
        while time.monotonic() < deadline:
            if self._server.poll() is not None:
                raise ValueError("本地 AI 服务启动失败，请查看日志或在设置里重新下载")
            try:
                with urllib.request.urlopen(base + "/health", timeout=2) as response:
                    if response.status == 200:
                        return base
            except Exception:  # noqa: BLE001 - 模型加载要几十秒，轮询到超时为止
                time.sleep(0.5)
        raise ValueError("本地 AI 服务启动超时，请重试一次或重启应用")

    # ------------------------------------------------------------------ 解析

    def request_parse(self, text: str, categories: list[str], task: dict | None = None,
                      action: str | None = None) -> dict:
        if action and action not in _ACTION_SCHEMAS:
            raise ValueError("未知的 AI 动作")
        with self._lock:
            if self._job["state"] == "running":
                raise ValueError("正在解析上一条，请稍候")
            if self._idle_timer:
                self._idle_timer.cancel()
            self._job = {"state": "running", "result": None, "error": "", "seq": self._job["seq"] + 1, "partial": ""}
            thread = threading.Thread(
                target=self._run_parse, args=(text, list(categories), task, self._job["seq"], action), daemon=True
            )
            thread.start()
            return self.status()

    def _run_parse(self, text: str, categories: list[str], task: dict | None, seq: int,
                   action: str | None = None) -> None:
        def push_partial(accumulated: str) -> None:
            with self._lock:
                if self._job.get("seq") == seq and self._job["state"] == "running":
                    self._job["partial"] = accumulated

        try:
            base = self._ensure_server()
            if action:
                messages = action_messages(action, task or {})
                schema = _ACTION_SCHEMAS[action]
            elif task:
                messages = build_messages(text, categories, task)
                schema = _RESPONSE_SCHEMA
            else:
                messages = schedule_extract.messages(text, categories)
                schema = schedule_extract.SCHEMA
            payload = {
                "messages": messages,
                "temperature": 0,
                "max_tokens": 512,
                "response_format": {"type": "json_schema", "json_schema": {"schema": schema}},
            }
            content = self._chat(base, payload, on_delta=push_partial)
            raw = _extract_json(content)
            if action:
                result = clean_action(action, raw)
            else:
                result = clean_result(raw, categories) if task else schedule_extract.resolve(raw, text, categories=categories)
            with self._lock:
                self._job = {"state": "done", "result": result, "error": "", "seq": seq}
        except Exception as error:  # noqa: BLE001 - 错误要原样带给前端
            with self._lock:
                self._job = {"state": "error", "result": None, "error": str(error) or "AI 解析失败", "seq": seq}

        finally:
            with self._lock:
                if self._server and self._job["seq"] == seq:
                    self._idle_timer = threading.Timer(120, self._release_idle, args=(seq,))
                    self._idle_timer.daemon = True
                    self._idle_timer.start()

    def _release_idle(self, seq):
        with self._lock:
            if self._job["seq"] == seq and self._job["state"] != "running":
                self.stop()

    def _chat(self, base: str, payload: dict, on_delta=None) -> str:
        """请求 /v1/chat/completions；schema 不被支持时退回普通请求再手工抠 JSON。

        带 on_delta 时走 SSE 流式：模型每吐一小块就把累计输出交给回调（前端据此
        做逐字预览）；服务器不按 SSE 返回（旧版 llama-server）时自动退回一次性读取。
        """
        for attempt in ("schema", "plain"):
            body = dict(payload)
            if attempt == "plain":
                body.pop("response_format", None)
            try:
                if on_delta is None:
                    return self._chat_once(base, body)
                text = self._chat_stream(base, body, on_delta)
                if text:
                    return text
                return self._chat_once(base, body)  # 没收到任何 SSE 增量：按整体 JSON 重读
            except urllib.error.HTTPError as error:
                if attempt == "schema" and error.code in (400, 422):
                    continue  # 旧版 llama-server 不认 json_schema：退回普通请求
                raise ValueError("本地 AI 服务请求失败（HTTP " + str(error.code) + "）") from error
            except (urllib.error.URLError, OSError, ValueError) as error:
                raise ValueError("本地 AI 服务没有响应：" + str(error)) from error
        raise ValueError("本地 AI 服务请求失败")

    @staticmethod
    def _request(base: str, body: dict) -> urllib.request.Request:
        return urllib.request.Request(
            base + "/v1/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

    def _chat_once(self, base: str, body: dict) -> str:
        with urllib.request.urlopen(self._request(base, body), timeout=PARSE_TIMEOUT_S) as response:
            data = json.loads(response.read().decode("utf-8"))
        return str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "")

    def _chat_stream(self, base: str, body: dict, on_delta) -> str:
        chunks: list[str] = []
        with urllib.request.urlopen(self._request(base, dict(body, stream=True)), timeout=PARSE_TIMEOUT_S) as response:
            for delta in _sse_content(response):
                chunks.append(delta)
                on_delta("".join(chunks))
        return "".join(chunks)

    # ------------------------------------------------------------------ 生命周期

    def stop(self) -> None:
        if self._idle_timer:
            self._idle_timer.cancel()
        process = getattr(self, "_server", None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        self._server = None


def _sse_content(lines):
    """OpenAI 兼容 SSE 行流 → 内容增量；非 data 行、空 delta 忽略，[DONE] 处停止。"""
    for line in lines:
        line = line.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            event = json.loads(data)
        except ValueError:
            continue
        delta = str(((event.get("choices") or [{}])[0].get("delta") or {}).get("content") or "")
        if delta:
            yield delta


_MANAGER: LlmManager | None = None
_MANAGER_LOCK = threading.Lock()


def get_manager() -> LlmManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            from .paths import user_data_dir

            _MANAGER = LlmManager(os.environ.get("NANQI_AI_DIR") or user_data_dir())
        return _MANAGER


def stop_manager() -> None:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is not None:
            _MANAGER.stop()
