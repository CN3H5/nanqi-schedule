"""test_llm.py —— 本地 AI 助手（nanqi/llm.py）的纯函数与线程协议测试。

不联网、不起 llama-server：只测
  * build_messages —— 今天日期/星期/分类候选/编辑上下文都要进 prompt；
  * clean_result —— 模型输出必须收敛成编辑器敢用的字段（越界一律丢弃或回退默认）；
  * _extract_json —— 容忍 ```json 围栏与前后杂字；
  * LlmManager 的非阻塞协议 —— request_parse 立即返回（Qt 主线程不被解析阻塞）、
    并发解析被拒绝、模型未下载时任务以明确错误结束。
"""

from __future__ import annotations

import json
import threading
import time

import pytest

import nanqi.llm
from nanqi.llm import (
    LlmManager,
    _ACTION_SCHEMAS,
    _extract_json,
    action_messages,
    build_messages,
    clean_action,
    clean_result,
    select_runtime_asset,
)
from nanqi.ipc.ai import AiHandlers
from nanqi.ipc.envelope import ok

CATEGORIES = ["work", "study", "life", "course", "exam", "er-course"]


@pytest.fixture(autouse=True)
def _no_bundled_model(tmp_path, monkeypatch):
    """测试一律按「未内置模型」环境跑。

    仓库 models/ 里放着给文件夹版安装包内置的 Qwen3-0.6B（397MB），而
    LlmManager 会优先把 assets/models 当模型源——不隔离的话
    test_manager_status_starts_idle 的 modelReady 断言会随仓库内容漂移。
    """
    monkeypatch.setattr(nanqi.llm, "assets_dir", lambda: tmp_path / "assets")


# ------------------------------------------------------------------ build_messages


def test_build_messages_carries_context():
    messages = build_messages("明天下午三点 组会", CATEGORIES, None)
    # system + 两组 few-shot 示例（user/assistant 成对）+ 真实输入
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user", "assistant", "user"]
    system, user = messages[0]["content"], messages[-1]["content"]
    assert time.strftime("%Y-%m-%d") in system  # 相对日期（明天/下周三）靠它推算
    assert "周" in system
    assert "日期对照" in system  # 14 天日期表：小模型算不准日历，靠它照抄
    assert "提醒" in system  # reminder 档位说明（-1/0/5/…/1440）
    for category in ("work", "study", "course"):  # 分类候选必须完整给出
        assert category in system
    assert "明天下午三点 组会" in user
    assert user.endswith("/no_think")  # Qwen3 关闭思考模式，响应才快
    example = json.loads(messages[2]["content"])  # few-shot 必须给出完整字段形状
    assert example["reminder"] == 10 and example["kind"] == "schedule"
    assert example["date"] and example["time"] == "15:00"


def test_build_messages_edit_mode_mentions_task():
    user = build_messages(
        "改到下午四点", CATEGORIES, {"title": "组会", "date": "2026-11-27", "time": "15:00"}
    )[-1]["content"]  # 真实输入在末位；前面是 few-shot 示例
    assert "组会" in user and "2026-11-27" in user and "15:00" in user


def test_build_messages_task_carries_full_state():
    """多轮追问把整份编辑器状态带过来，模型「沿用原值」才有依据可抄。"""
    user = build_messages("改到周六", CATEGORIES, {
        "title": "班会", "date": "2026-12-18", "time": "15:00", "endTime": "17:00",
        "repeat": "1", "reminder": 10, "kind": "schedule", "priority": "high",
        "tags": ["班级"], "category": "work",
    })[-1]["content"]
    assert "结束 17:00" in user and "提前提醒 10 分钟" in user
    assert "标签 班级" in user and "分类 work" in user and "优先级 high" in user
    assert "重复" not in user  # repeat "1"（不重复）不用啰嗦


# ------------------------------------------------------------------ clean_result


def test_clean_result_normalizes_valid_output():
    result = clean_result(
        {"title": " 线性代数期末考试 ", "date": "2026-12-20", "time": "09:00", "endTime": "11:00",
         "repeat": "weekly", "kind": "schedule", "priority": "high", "reminder": 10,
         "tags": ["考试", "#期末"], "category": "course", "notes": "东区教学楼"},
        CATEGORIES,
    )
    assert result == {
        "title": "线性代数期末考试", "date": "2026-12-20", "time": "09:00", "endTime": "11:00",
        "repeat": "weekly", "kind": "schedule", "priority": "high", "reminder": 10,
        "tags": ["考试", "期末"], "category": "course", "notes": "东区教学楼",
    }


def test_clean_result_coerces_reminder():
    """reminder 只接受档位内的整数；bool/字符串/越界一律回退 None。"""
    base = {"title": "组会", "date": "2026-12-20", "time": "09:00", "endTime": None,
            "repeat": "1", "kind": "schedule", "priority": "normal", "tags": [],
            "category": "work", "notes": ""}
    def reminder_of(value):
        return clean_result({**base, "reminder": value}, CATEGORIES)["reminder"]
    assert reminder_of(30) == 30 and reminder_of(1440) == 1440 and reminder_of(0) == 0
    assert reminder_of(True) is None  # bool 是 int 的子类，必须挡掉
    assert reminder_of("10") is None
    assert reminder_of(45) is None  # 不在档位里
    assert reminder_of(None) is None


def test_clean_result_drops_out_of_range_fields():
    result = clean_result(
        {"title": "", "date": "20/12/2026", "time": "25:00", "endTime": "9点",
         "repeat": "decade", "kind": "meeting", "priority": "urgent",
         "tags": ["a", "a", "b", "c", "d", "e"], "category": "not-a-category",
         "notes": "x" * 3000},
        CATEGORIES,
    )
    assert result["title"] is None
    assert result["date"] is None and result["time"] is None and result["endTime"] is None
    assert result["repeat"] == "1" and result["kind"] == "schedule" and result["priority"] == "normal"
    assert result["tags"] == ["a", "b", "c"]  # 截断到前 4 个后再去重
    assert result["category"] is None  # 不在候选分类里一律丢弃
    assert result["reminder"] is None  # 没提到提醒 → None（由前端沿用默认）
    assert len(result["notes"]) == 2000


def test_clean_result_rejects_non_dict():
    with pytest.raises(ValueError):
        clean_result("普通文本，不是 JSON", CATEGORIES)


# ------------------------------------------------------------------ _extract_json


def test_extract_json_tolerates_fences_and_prose():
    assert _extract_json('{"title":"组会"}') == {"title": "组会"}
    assert _extract_json('```json\n{"title":"组会"}\n```') == {"title": "组会"}
    assert _extract_json('好的，解析结果：{"title":"组会"} 请确认') == {"title": "组会"}
    with pytest.raises(ValueError):
        _extract_json("模型没有输出 JSON")


# ------------------------------------------------------------------ SSE 流式解析


def test_sse_content_parses_deltas():
    """data: 行逐块产出增量；注释行/空 delta 忽略、[DONE] 之后停止。"""
    lines = [
        b'data: {"choices":[{"delta":{"content":"{\\"title\\""}}]}\n',
        b'\n',
        b': keep-alive\n',
        b'data: {"choices":[{"delta":{"content":",\\"date\\":null}"}}]}\n',
        b'data: {"choices":[{"delta":{}}]}\n',
        b'data: [DONE]\n',
        b'data: {"choices":[{"delta":{"content":"IGNORED"}}]}\n',
    ]
    assert "".join(nanqi.llm._sse_content(lines)) == '{"title","date":null}'


def test_run_parse_publishes_partial(tmp_path, monkeypatch):
    """流式回调必须实时把累计输出写进 job.partial，最终结果照常落定。"""
    manager = LlmManager(tmp_path)
    monkeypatch.setattr(manager, "_ensure_server", lambda: "http://127.0.0.1:1")

    def fake_chat(base, payload, on_delta=None):
        if on_delta:
            on_delta('{"title": "组会"')
            assert manager.status()["job"]["partial"] == '{"title": "组会"'
            on_delta('{"title": "组会", "date": "2026-12-20"}')
        return ('{"title": "组会", "date": "2026-12-20", "time": null, "endTime": null, '
                '"repeat": "1", "reminder": 10, "kind": "schedule", "priority": "normal", '
                '"tags": [], "category": "work", "notes": ""}')

    monkeypatch.setattr(manager, "_chat", fake_chat)
    manager.request_parse("明天下午三点 组会 提前十分钟提醒", CATEGORIES, task={"title": "旧"})
    job = wait_job(manager)
    assert job["state"] == "done"
    assert job["result"]["title"] == "组会" and job["result"]["reminder"] == 10


# ------------------------------------------------------------------ 快捷动作


def test_action_messages_and_clean():
    """三种动作各有专用 prompt；clean_action 把模型输出收敛成编辑器敢用的值。"""
    task = {"title": "写报告", "date": "2026-12-18", "time": "23:00"}
    messages = action_messages("postpone", task)
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "日期对照" in messages[0]["content"]  # 推迟也要靠 14 天表对齐相对描述
    assert "写报告" in messages[1]["content"] and messages[1]["content"].endswith("/no_think")

    cleaned = clean_action("postpone", {"date": "20/12/2026", "time": "25:00", "reason": "x" * 200})
    assert cleaned == {"date": None, "time": None, "reason": "x" * 80}
    assert clean_action("postpone", {"date": "2026-12-21", "time": "10:00", "reason": "避开工作日高峰"}) == {
        "date": "2026-12-21", "time": "10:00", "reason": "避开工作日高峰"}

    split = clean_action("split", {"steps": ["1. 收集资料", "收集资料", "", "• 写初稿", "x" * 99]})
    assert split["steps"] == ["收集资料", "写初稿", "x" * 60]  # 序号/符号剥掉、空步与重复丢弃、60 字截断

    assert clean_action("retitle", {"title": " 下周组会汇报 "}) == {"title": "下周组会汇报"}
    with pytest.raises(ValueError):
        clean_action("postpone", "不是 JSON")


def test_request_parse_rejects_unknown_action(tmp_path):
    manager = LlmManager(tmp_path)
    with pytest.raises(ValueError, match="未知的 AI 动作"):
        manager.request_parse("随便", CATEGORIES, action="explode")


def test_run_parse_action_uses_action_schema(tmp_path, monkeypatch):
    """动作请求必须用动作自己的 schema 与 cleaner，而不是日程解析那套。"""
    manager = LlmManager(tmp_path)
    monkeypatch.setattr(manager, "_ensure_server", lambda: "http://127.0.0.1:1")
    seen: dict = {}

    def fake_chat(base, payload, on_delta=None):
        seen["schema"] = payload["response_format"]["json_schema"]["schema"]
        seen["messages"] = payload["messages"]
        return '{"date": "2026-12-12", "time": "10:00", "reason": "避开工作日高峰"}'

    monkeypatch.setattr(manager, "_chat", fake_chat)
    manager.request_parse("推迟一下", CATEGORIES, task={"title": "写报告", "date": "2026-12-10"},
                          action="postpone")
    job = wait_job(manager)
    assert job["state"] == "done"
    assert job["result"] == {"date": "2026-12-12", "time": "10:00", "reason": "避开工作日高峰"}
    assert seen["schema"] is _ACTION_SCHEMAS["postpone"]
    assert "写报告" in seen["messages"][1]["content"]


# ------------------------------------------------------------------ select_runtime_asset


def asset(name, url=True):
    return {"name": name, "browser_download_url": f"https://example.com/{name}" if url else None}


def test_select_runtime_asset_skips_metadata_only_release():
    """v1.x 语义化版本发布只带 nightly-tag.txt，没有任何二进制——必须跳过它往下找。"""
    releases = [
        {"tag_name": "v1.1.0", "assets": [asset("nightly-tag.txt")]},
        {"tag_name": "b12827", "assets": [asset("llama-b12827-bin-win-cpu-x64.zip")]},
    ]
    picked = select_runtime_asset(releases)
    assert picked is not None
    assert picked["name"] == "llama-b12827-bin-win-cpu-x64.zip"


def test_select_runtime_asset_skips_arm64_and_picks_x64():
    """arm64 的 zip 后缀不同（bin-win-cpu-arm64.zip），要继续往下找 x64 的构建。"""
    releases = [
        {"tag_name": "b12828", "assets": [asset("llama-b12828-bin-win-cpu-arm64.zip")]},
        {"tag_name": "b12827", "assets": [asset("llama-b12827-bin-win-cpu-x64.zip")]},
    ]
    picked = select_runtime_asset(releases)
    assert picked is not None
    assert picked["name"] == "llama-b12827-bin-win-cpu-x64.zip"


def test_select_runtime_asset_picks_first_release_with_asset():
    """多条构建都带 CPU zip 时选列表里第一条（GitHub /releases 新→旧，即最新构建）。"""
    releases = [
        {"tag_name": "b12830", "assets": [asset("llama-b12830-bin-win-cpu-x64.zip")]},
        {"tag_name": "b12827", "assets": [asset("llama-b12827-bin-win-cpu-x64.zip")]},
    ]
    picked = select_runtime_asset(releases)
    assert picked is not None
    assert picked["name"] == "llama-b12830-bin-win-cpu-x64.zip"


def test_select_runtime_asset_requires_download_url():
    """有名字没下载地址的资产不能当有效结果。"""
    releases = [{"tag_name": "b12827", "assets": [asset("llama-b12827-bin-win-cpu-x64.zip", url=False)]}]
    assert select_runtime_asset(releases) is None


def test_select_runtime_asset_none_cases():
    """非列表 / 空列表 / 全是不带 CPU zip 的发布 / 乱结构 → None（上层报明确错误）。"""
    assert select_runtime_asset(None) is None
    assert select_runtime_asset("not a list") is None
    assert select_runtime_asset([]) is None
    assert select_runtime_asset([{"tag_name": "v1.1.0", "assets": [asset("nightly-tag.txt")]}]) is None
    assert select_runtime_asset(["乱", 42, None]) is None
    assert select_runtime_asset([{"assets": "不是列表"}]) is None


# ------------------------------------------------------------------ 线程协议


def test_manager_status_starts_idle(tmp_path):
    status = LlmManager(tmp_path).status()
    assert status["runtimeReady"] is False and status["modelReady"] is False
    assert status["serverRunning"] is False
    assert status["download"]["state"] == "idle"
    assert status["job"]["state"] == "idle"


# ------------------------------------------------------------------ 内置模型


def bundled_assets(tmp_path, monkeypatch):
    """伪造一个带内置模型的 assets 目录；返回模型路径。"""
    fake = tmp_path / "assets" / "models"
    fake.mkdir(parents=True)
    model = fake / nanqi.llm.MODEL_FILE
    model.write_bytes(b"x")
    monkeypatch.setattr(nanqi.llm, "assets_dir", lambda: tmp_path / "assets")
    return model


def test_manager_prefers_bundled_model(tmp_path, monkeypatch):
    model = bundled_assets(tmp_path, monkeypatch)
    manager = LlmManager(tmp_path)
    assert manager.model_file == model
    assert manager.status()["modelReady"] is True


def test_remove_keeps_bundled_model(tmp_path, monkeypatch):
    """内置模型属安装目录，删除本地 AI 不能把安装包里的文件删掉。"""
    model = bundled_assets(tmp_path, monkeypatch)
    manager = LlmManager(tmp_path)
    manager.remove()
    assert model.is_file()


def test_download_model_falls_back_between_urls(tmp_path, monkeypatch):
    """ModelScope 挂了要自动退回下一个下载源，而不是把失败直接抛给用户。"""
    monkeypatch.setattr(nanqi.llm, "MODEL_SIZE_BYTES", 3)
    manager = LlmManager(tmp_path)
    tried: list[str] = []

    def fake_download(url, target, label, total, mirrors=nanqi.llm.GITHUB_MIRRORS):
        tried.append(url)
        if len(tried) == 1:
            raise ValueError("网络错误")
        target.write_bytes(b"xyz")

    monkeypatch.setattr(manager, "_download_url", fake_download)
    manager._download_model()
    assert len(tried) == 2  # 第一个源失败后试了第二个
    assert manager.model_file.is_file()
    assert manager.model_file.read_bytes() == b"xyz"


def wait_job(manager, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if manager.status()["job"]["state"] != "running":
            return manager.status()["job"]
        time.sleep(0.05)
    return manager.status()["job"]


def test_manager_parse_call_returns_immediately(tmp_path):
    """request_parse 必须立刻返回：Slot 在 Qt 主线程执行，绝不能等几十秒的推理。"""
    manager = LlmManager(tmp_path)
    started = time.monotonic()
    manager.request_parse("明天下午三点 组会", CATEGORIES)
    assert time.monotonic() - started < 2.0
    job = wait_job(manager)
    assert job["state"] == "error"
    assert "还没有就绪" in job["error"]  # 未下载模型时的提示要能被前端 toast 出来


def test_manager_rejects_concurrent_parse(tmp_path, monkeypatch):
    manager = LlmManager(tmp_path)
    release = threading.Event()

    def blocker():
        release.wait(5)
        raise ValueError("停止")

    monkeypatch.setattr(manager, "_ensure_server", blocker)
    manager.request_parse("第一条", CATEGORIES)
    with pytest.raises(ValueError, match="正在解析上一条"):
        manager.request_parse("第二条", CATEGORIES)
    release.set()
    job = wait_job(manager)
    assert job["state"] == "error" and "停止" in job["error"]


def test_get_manager_honours_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("NANQI_AI_DIR", str(tmp_path))
    monkeypatch.setattr(nanqi.llm, "_MANAGER", None)
    try:
        assert nanqi.llm.get_manager().dir == tmp_path / "ai"
    finally:
        nanqi.llm._MANAGER = None  # 别把 tmp_path 的实例留给其它测试


# ------------------------------------------------------------------ IPC 处理器


class FakeStore:
    state = {"categories": [{"id": "work"}, {"id": "study"}]}


def test_ai_parse_handler_rejects_empty_text():
    handlers = AiHandlers()
    handlers.store = FakeStore()
    with pytest.raises(ValueError, match="先写点什么"):
        handlers._handle_ai_parse({"text": "   "})
    with pytest.raises(ValueError, match="格式无效"):
        handlers._handle_ai_parse("不是字典")


def test_ai_parse_handler_passes_category_candidates(tmp_path, monkeypatch):
    monkeypatch.setattr(nanqi.llm, "_MANAGER", LlmManager(tmp_path))
    handlers = AiHandlers()
    handlers.store = FakeStore()
    result = ok(handlers._handle_ai_parse({"text": "明天上午背单词"}))
    assert result["ok"] is True
    # 任务进了后台线程；模型未下载时以明确错误结束（错误文案会被前端 toast 出来）。
    job = wait_job(nanqi.llm._MANAGER)
    assert job["state"] == "error" and "还没有就绪" in job["error"]
