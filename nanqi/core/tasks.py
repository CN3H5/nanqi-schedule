r"""tasks.py —— 单项计划的校验与规范化（`cleanTask`）。

【它守的是什么】
计划数据会从三个地方进来：界面表单、导入的备份文件、以及老版本留下的 `plans.json`。
三者都必须经过同一个校验，否则会出现「界面存不进去、但导入却能塞进来」的漏洞。
上游把这条规则叫做 `cleanTask`，这里逐字保留它的判断顺序与中文提示——
**提示语的顺序就是判断顺序**，用户看到的第一个错误必须是上游会给出的那一个。

【编辑语义（最容易搞错的部分）】
`existing` 不为空表示「编辑已有计划」：
  * id、创建时间、重复分组信息、提醒状态都从旧记录继承；
  * 只有「日期、时间、提醒」三者都没变时才保留 `notifiedAt` / `snoozeUntil`，
    这样改期后会自动重新提醒，而只改备注不会重复提醒。

【规范形状快路径（性能）】
每次落盘都会走 `Store.change()` → `check_state_for_write()` → `validate_state()`，
后者对**全部**任务校验。800 条计划时逐字段重建 dict + 走
`datetime.strptime` 校验日期要 14 ms，而「校验」这一步其实没有改变任何东西：
输入就是上一次 `clean_task` 的输出，重建出来的 dict 与它逐键（含键序）相同。

所以 `clean_task` 与 `validate_state` 都先判断「source 是否已经是规范形状」，
是就**直接返回 source 本身**。为什么可以跳过重建：
  * 编辑语义在这里退化成「原样保留」——`existing is source` 时继承 id / createdAt /
    seriesId / notifiedAt 取到的就是 source 自己的值；`updatedAt` 也会被
    `validate_state` 用输入值覆盖，所以跳过 `now_ms()` 不改变任何可见结果；
  * 规范形状要求键集合与**键序**都与重建结果一致，因此 `json.dumps` 的字节也一致
    （黄金语料是逐键、含键序比对的）。

边界（任何一条不满足就退回完整路径，由原实现决定报什么错、按什么顺序报）：
  * 只处理 `existing is source`——编辑已有记录时字段来自**另一条**记录，不能直接返回；
  * 键集合必须是规范键集合的子集：多出来的键在原实现里会被丢弃，直接返回就会带出去；
  * 缺 `notifiedAt` / `snoozeUntil` 之类的键也不算规范：原实现会补上 `null`；
  * `deliveryState`、`seriesId` 等需要**重算**的字段，只有已经算好（且合法）才算规范；
  * 快路径只回答「能不能省掉重建」，不做任何判断——所以它自己绝不抛错，
    非法输入一律落到完整路径，报错文案与顺序与重构前逐字相同。
"""

from __future__ import annotations

import re
import uuid
from functools import lru_cache

from ..task_series import validate_series_tasks
from .categories import DEFAULT_CATEGORIES
from .clock import DATE_RE, TIME_RE
from .numbers import is_finite_number, is_integer_number, js_len, now_ms, truncate_js

__all__ = ["CATEGORIES", "ALLOWED_REMINDERS", "KINDS", "MAX_TAGS", "MAX_ATTACHMENTS", "PRIORITIES", "clean_task"]

CATEGORIES = [c["id"] for c in DEFAULT_CATEGORIES]

# `[...].includes(reminder)` 的那个列表：-1 表示不提醒，0 表示准点提醒。
ALLOWED_REMINDERS = [-1, 0, 5, 10, 15, 30, 60, 1440]

# 计划类型：日程（单个时间点的事）/ 计划（待办事项）/ 复习（针对考试）。
# 老数据没有这个字段，读取时按「计划」处理（见 KINDS 的默认值逻辑）。
KINDS = ("schedule", "plan", "review")

MAX_TAGS = 10
MAX_ATTACHMENTS = 20

# 优先级三档（v0.4.0 看板视图引入 low）：重要 / 普通 / 低。
PRIORITIES = ("high", "normal", "low")

# 分类只用于 `category not in 允许列表` 这一处成员判断，换成集合后每次 O(1)，
# 也省掉了「每个任务都把 20 个分类展开一遍」。
_DEFAULT_CATEGORY_SET = frozenset(CATEGORIES)

# 把热点属性查找提到模块级：`DATE_RE.match` 每次要过一层属性查找，
# 而校验 800 条计划时它会被调用 1600 次。
_DATE_MATCH = DATE_RE.match
_TIME_MATCH = TIME_RE.match

_MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# 快路径只需要「排掉 +inf」（NaN 用 `x != x` 排掉，-inf 用 `x < 0` 排掉）。
_POS_INF = float("inf")

# 与 task_series._valid_id 同一条规则：分组 id 只允许 ASCII 字母/数字/连字符/下划线。
_SERIES_ID_RE = re.compile(r"[a-zA-Z0-9_-]{1,80}")

# 规范形状的键序。`clean_task` 的构造顺序就是它，而 JSON 保留插入顺序，
# 所以落盘再读回来的计划天然符合这个顺序——快路径在真实数据上命中率接近 100%。
_MASTER_KEYS = (
    "id", "title", "date", "time", "duration", "reminder", "category", "priority",
    "notes", "done", "createdAt", "updatedAt", "kind", "tags", "attachments", "homeworkCourse",
    "notifiedAt", "snoozeUntil", "deliveryState", "seriesId", "seriesIndex",
)
_RANK = {key: index for index, key in enumerate(_MASTER_KEYS)}
# `existing is source` 时这几项一定会被写上（notifiedAt/snoozeUntil 至少是 null），
# 所以缺任何一个都说明来源不是 `clean_task` 的输出，不能走快路径。
_REQUIRED_KEYS = frozenset((
    "id", "title", "date", "time", "duration", "reminder", "category", "priority",
    "notes", "done", "createdAt", "updatedAt", "notifiedAt", "snoozeUntil",
))
# 键序→是否规范。键的组合最多 2^8 种（八个可选键各自有/无），命中后连判定都省了。
_ORDER_CACHE: dict[tuple, bool] = {}


def _canonical_keys(keys: tuple) -> bool:
    """键集合 ⊆ 规范键集合，且键序与 `clean_task` 的构造顺序一致。"""
    cached = _ORDER_CACHE.get(keys)
    if cached is not None:
        return cached
    ok = len(_REQUIRED_KEYS) <= len(keys) <= len(_MASTER_KEYS)
    if ok:
        last = -1
        for key in keys:
            rank = _RANK.get(key)
            if rank is None or rank <= last:
                ok = False
                break
            last = rank
        if ok:
            ok = _REQUIRED_KEYS.issubset(keys)
    # 规范组合只有 2^8 种；上限只为防御异常输入把字典撑大（清空后重新积累，结果不变）。
    if len(_ORDER_CACHE) >= 512:
        _ORDER_CACHE.clear()
    _ORDER_CACHE[keys] = ok
    return ok


def _valid_date_text(text) -> bool:
    """`YYYY-MM-DD` 且这一天真实存在，等价于 `parse_calendar_date(text) is not None`。

    为什么不直接调 parse_calendar_date：它走 `datetime.strptime`，实测约 9.6 µs/次，
    800 条计划就是 7.7 ms——整个校验层的目标预算才 7 ms。这里的整数比较约 0.7 µs，
    语义逐值等价（tests/test_validate_perf.py 用穷举对照钉住了这一点）：
      * DATE_RE 已保证 4-2-2 且是 ASCII 数字，切片转 int 不会抛；
      * 年份 0000 在原实现里也非法（datetime 最早是公元 1 年）；
      * 2 月 29 日只在该年是闰年时成立（与 strptime 的闰年规则一致）。

    再加一层记忆：日期是**不可变字符串**，同一个值的结论永远相同，日历里重复的
    日期又极多（800 条计划通常只有几十个不同的天），所以缓存的是「这个字符串是不是
    合法日期」这个纯函数，而不是任何一条计划的校验结果——后者依赖可变 dict，不能缓存。
    """
    return type(text) is str and _date_text_ok(text)


@lru_cache(maxsize=4096)
def _date_text_ok(text: str) -> bool:
    if not _DATE_MATCH(text):
        return False
    year = int(text[0:4])
    month = int(text[5:7])
    day = int(text[8:10])
    if year < 1 or month < 1 or month > 12 or day < 1:
        return False
    if month == 2 and year % 4 == 0 and (year % 100 != 0 or year % 400 == 0):
        return day <= 29
    return day <= _MONTH_DAYS[month - 1]


def _short_enough(text: str, limit: int) -> bool:
    """`js_len(text) <= limit` 的廉价版本：先看码点数，明显不会超就不做 UTF-16 编码。

    UTF-16 码元数 ≥ 码点数（星形符号算 2），所以 `len(text) * 2 <= limit` 时一定成立；
    只有落在中间地带才真的去数码元。
    """
    length = len(text)
    if length <= (limit >> 1):
        return True
    return js_len(text) <= limit


def _canonical_tags(tags) -> bool:
    """标签已经是 `_clean_tags` 的输出：非空、已 strip、去重、每条 ≤20 字、≤10 个。"""
    if type(tags) is not list or len(tags) > MAX_TAGS:
        return False
    seen: set[str] = set()
    for tag in tags:
        if type(tag) is not str or not tag or tag != tag.strip():
            return False
        if not _short_enough(tag, 20) or tag in seen:
            return False
        seen.add(tag)
    return True


def _canonical_attachments(items) -> bool:
    """附件已经是 `_clean_attachments` 的输出：键只有 name/path，且都已 strip、未超长。"""
    if type(items) is not list or len(items) > MAX_ATTACHMENTS:
        return False
    for item in items:
        if type(item) is not dict or tuple(item) != ("name", "path"):
            return False
        name = item["name"]
        path = item["path"]
        if type(name) is not str or not name or name != name.strip() or not _short_enough(name, 120):
            return False
        if type(path) is not str or not path or path != path.strip() or not _short_enough(path, 500):
            return False
    return True


def _canonical_delivery_state(value, signature: str) -> bool:
    """`deliveryState` 已经是重建结果：schedule 与当前排期一致，stages 无重复且都合法。"""
    if type(value) is not dict or tuple(value) != ("schedule", "stages"):
        return False
    if value["schedule"] != signature:
        return False
    stages = value["stages"]
    if type(stages) is not list or len(stages) > 6:
        return False
    seen: set[str] = set()
    for stage in stages:
        if stage not in ("early", "soon", "nap", "change", "assign", "submit") or stage in seen:
            return False
        seen.add(stage)
    return True


def _canonical_series(task: dict) -> bool:
    """`seriesId` / `seriesIndex` 成对且合法（否则原实现会抛「重复计划分组信息无效」）。"""
    has_id = "seriesId" in task
    has_index = "seriesIndex" in task
    if not has_id and not has_index:
        return True
    if not (has_id and has_index):
        return False
    series_id = task["seriesId"]
    index = task["seriesIndex"]
    if type(series_id) is not str or not _SERIES_ID_RE.fullmatch(series_id):
        return False
    return type(index) is int and 0 <= index <= 9999


def _is_canonical(task: dict, allowed) -> bool:
    """source 是否已经是 `clean_task` 的输出（键序 + 每个字段的取值都规范）。

    这里刻意把 `_short_enough` / `is_finite_number` 摊开写成内联判断：这个函数在
    800 条计划上要被调用 800 次，每次省下两三次函数调用就是几毫秒。
    """
    if not _canonical_keys(tuple(task)):
        return False

    title = task["title"]
    if type(title) is not str or not title or title != title.strip():
        return False
    length = len(title)
    # 先看码点数：≤80 时 UTF-16 码元数不可能超过 160，省掉一次编码。
    if length > 160 or (length > 80 and js_len(title) > 160):
        return False

    if not _valid_date_text(task["date"]):
        return False
    time_text = task["time"]
    if type(time_text) is not str or not _TIME_MATCH(time_text):
        return False

    duration = task["duration"]
    if type(duration) is not int or duration < 15 or duration > 1440:
        return False
    reminder = task["reminder"]
    if type(reminder) is not int or reminder not in ALLOWED_REMINDERS:
        return False

    category = task["category"]
    if type(category) is not str or category not in allowed:
        return False
    if task["priority"] not in PRIORITIES:
        return False
    if type(task["done"]) is not bool:
        return False

    notes = task["notes"]
    if type(notes) is not str:
        return False
    length = len(notes)
    if length > 2500 and js_len(notes) > 5000:
        return False

    # createdAt：原实现 `int(x) if isFinite(x) && x > 0 else 0`，所以只认非负整数本身。
    created_at = task["createdAt"]
    if type(created_at) is not int or created_at < 0:
        return False
    # updatedAt：`validate_state` 会用输入值覆盖它，所以只要它自己能被那处接受即可
    # （浮点也合法——黄金语料里就有一条 1500000000000.0）。
    updated_at = task["updatedAt"]
    updated_type = type(updated_at)
    if updated_type is not int and updated_type is not float:
        return False
    if updated_at < 0 or updated_at != updated_at or updated_at == _POS_INF:
        return False

    # 原实现是 `existing.get(k) or None`：0 / False / '' 都会退化成 null，故这里只认正数。
    # 同时要求「有限」（nan/inf 排除）：`validate_state` 紧随其后的提醒状态检查认的正是
    # 这个条件，快路径把它提前判掉，那一处检查就可以整段跳过（见 state.py）。
    value = task["notifiedAt"]
    if value is not None:
        value_type = type(value)
        if (value_type is not int and value_type is not float) or value <= 0 or value != value or value == _POS_INF:
            return False
    value = task["snoozeUntil"]
    if value is not None:
        value_type = type(value)
        if (value_type is not int and value_type is not float) or value <= 0 or value != value or value == _POS_INF:
            return False

    # 原实现只在 `kind !== undefined && kind !== null` 时才写这个键，
    # 所以「有键但值是 null」不是规范形状（重建结果会少掉这个键）。
    if "kind" in task:
        kind = task["kind"]
        if kind is None or kind not in KINDS:
            return False
    if "homeworkCourse" in task:
        course = task["homeworkCourse"]
        if type(course) is not str or not course or course != course.strip() or js_len(course) > 160 or category in ("course", "er-course", "exam"):
            return False
    if "tags" in task and not _canonical_tags(task["tags"]):
        return False
    if "attachments" in task and not _canonical_attachments(task["attachments"]):
        return False
    if "deliveryState" in task:
        signature = "|".join(str(task.get(k, "")) for k in ("date", "time", "reminder", "duration"))
        if not _canonical_delivery_state(task["deliveryState"], signature):
            return False
    return _canonical_series(task)


def _allowed_categories(categories) -> set | frozenset | list:
    """把 categories 归一成「只做成员判断」的容器。

    已经是 frozenset/set 的直接用——这本身就是「已经展开过」的证明，
    否则 `validate_state` 每校验一条计划都要把 20 个分类重扫一遍（800×20 次无谓迭代）。
    """
    if categories is None:
        return _DEFAULT_CATEGORY_SET
    if isinstance(categories, (frozenset, set)):
        return categories
    return _category_ids_of(categories)


def _category_ids_of(categories: list) -> list[str]:
    """接受 id 字符串列表或分类字典列表，统一取出 id。"""
    ids: list[str] = []
    for item in categories:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict) and isinstance(item.get("id"), str):
            ids.append(item["id"])
    return ids


def _clean_tags(raw) -> list[str]:
    """标签列表：字符串、去空白、去重、每条最多 20 字（长度超限整体报错，与标题一致）。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("标签格式不正确")
    tags: list[str] = []
    for item in raw:
        tag = str(item).strip()
        if not tag:
            continue
        if js_len(tag) > 20:
            raise ValueError("单个标签最多 20 字")
        if tag not in tags:
            tags.append(tag)
    if len(tags) > MAX_TAGS:
        raise ValueError(f"标签最多 {MAX_TAGS} 个")
    return tags


def _clean_attachments(raw) -> list[dict]:
    """附件列表：[{name, path}]，只存路径引用，不复制文件本身。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("附件格式不正确")
    result: list[dict] = []
    for item in raw[:MAX_ATTACHMENTS]:
        if not isinstance(item, dict):
            raise ValueError("附件格式不正确")
        path = str(item.get("path") or "").strip()
        if not path or js_len(path) > 500:
            raise ValueError("附件路径不正确")
        name = str(item.get("name") or "").strip() or path.replace("\\", "/").rsplit("/", 1)[-1]
        result.append({"name": truncate_js(name, 120), "path": path})
    return result


def clean_task(source, existing: dict | None = None, categories: list | set | frozenset | None = None) -> dict:
    """校验并规范化一项计划，等价于 `cleanTask(input, existing)`。

    `categories` 是允许的分类 id（自定义分类功能）；省略时用默认三分类，保持与
    v1.0 一致的行为。已经展开过的 id 集合可以直接传 frozenset/set，
    这样一条计划都不会再重扫分类列表（`validate_state` 就是这么用的）。

    当 `existing is source` 且 source 已经是规范形状时，直接返回 source 本身，
    不再重建 dict——详细边界见模块顶部「规范形状快路径」。
    """
    if not isinstance(source, dict):
        raise ValueError("计划格式不正确")

    allowed_categories = _allowed_categories(categories)
    # 只有「拿自己当旧记录」才可能原样返回；编辑别的记录时字段要跨对象继承，必须重建。
    if existing is source and _is_canonical(source, allowed_categories):
        return source
    return _normalize_task(source, existing, allowed_categories)


def _normalize_task(source: dict, existing: dict | None, allowed_categories) -> dict:
    """Validate a task whose allowed categories are already resolved and rebuild it."""
    raw_title = source.get("title") or ""
    title = str(raw_title).strip()
    if not title or js_len(title) > 160:
        raise ValueError("请填写 1–160 字的计划名称")

    raw_date = source.get("date") or ""
    # 完整路径也用同一个日期判定（`_valid_date_text` 与 `parse_calendar_date` 逐值等价，
    # 见 tests/test_validate_perf.py 的穷举对照）。strptime 一次要 9.6 µs，
    # 导入 800 条老备份时这一项就占 7 ms，而结果完全相同。
    if not _valid_date_text(raw_date):
        raise ValueError("请选择有效日期")

    raw_time = source.get("time") or ""
    if not isinstance(raw_time, str) or not _TIME_MATCH(raw_time):
        raise ValueError("请选择有效时间")

    # `Number.isInteger` 的等价判断：必须是数字、且没有小数部分（'60' 这类字符串要拒绝）。
    duration = source.get("duration")
    if not is_integer_number(duration) or not 15 <= int(duration) <= 1440:
        raise ValueError("时长须为 15–1440 分钟")
    duration = int(duration)

    # `[...].includes(reminder)`：只接受列出的这几个数值。
    reminder = source.get("reminder")
    if not is_integer_number(reminder) or int(reminder) not in ALLOWED_REMINDERS:
        raise ValueError("提醒时间不正确")
    reminder = int(reminder)

    if source.get("category") not in allowed_categories:
        raise ValueError("请选择有效分类")

    raw_notes = source.get("notes") or ""
    notes = truncate_js(str(raw_notes), 5000)

    # 新增字段（类型/标签/附件）只在**被显式给出**时才校验并写入：
    # 老备份与老版本界面传来的计划没有这些键，清洗结果必须与 v1.0 逐键一致，
    # 否则一次普通的「打开再保存」就会改写整份 plans.json。
    kind = source.get("kind")
    if kind is not None and kind not in KINDS:
        raise ValueError("计划类型不正确")

    if existing:
        created_at = existing.get("createdAt")
        created_at = int(created_at) if is_finite_number(created_at) and created_at > 0 else 0
        task_id = existing.get("id") or str(uuid.uuid4())
    else:
        created_at = now_ms()
        task_id = str(uuid.uuid4())

    task = {
        "id": task_id,
        "title": title,
        "date": raw_date,
        "time": raw_time,
        "duration": duration,
        "reminder": reminder,
        "category": source.get("category"),
        "priority": source.get("priority") if source.get("priority") in PRIORITIES else "normal",
        "notes": notes,
        "done": bool(source.get("done")),
        "createdAt": created_at,
        "updatedAt": now_ms(),
    }

    if kind is not None:
        task["kind"] = kind
    course = source.get("homeworkCourse", (existing or {}).get("homeworkCourse"))
    if isinstance(course, str) and course.strip() and js_len(course.strip()) <= 160 and task["category"] not in ("course", "er-course", "exam"):
        task["homeworkCourse"] = course.strip()
    if "tags" in source:
        task["tags"] = _clean_tags(source.get("tags"))
    if "attachments" in source:
        task["attachments"] = _clean_attachments(source.get("attachments"))

    if existing and (
        existing.get("date") == task["date"]
        and existing.get("time") == task["time"]
        and existing.get("reminder") == task["reminder"]
    ):
        # `existing.notifiedAt || null`：0/false/'' 都退化成 null。
        task["notifiedAt"] = existing.get("notifiedAt") or None
        task["snoozeUntil"] = existing.get("snoozeUntil") or None
        saved = existing.get("deliveryState")
        if isinstance(saved, dict) and existing.get("duration") == task["duration"]:
            signature = "|".join(str(task.get(k, "")) for k in ("date", "time", "reminder", "duration"))
            stages = saved.get("stages")
            if saved.get("schedule") == signature and isinstance(stages, list) and all(s in ("early", "soon", "nap", "change", "assign", "submit") for s in stages):
                task["deliveryState"] = {"schedule": signature, "stages": list(dict.fromkeys(stages))}

    if existing and ("seriesId" in existing or "seriesIndex" in existing):
        task["seriesId"] = existing.get("seriesId")
        task["seriesIndex"] = existing.get("seriesIndex")
        validate_series_tasks([task])

    return task
