r"""controller_data.py —— 数据出口：备份导入导出、数据目录、附件。

从 controller.py 拆出来的第三块（v0.7.2）。都是「用户点一下、弹一个系统对话框、
结果交给 Store」的动作，除 `store` 与 `_picked_attachments` 之外不碰任何运行时状态，
因此与提醒/窗口/退出流程完全无关。
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from . import ics
from .dida_csv import export_csv as build_csv_text, parse_rows
from .attachments import validate_attachment
from .store import merge_import
from .ipc.tasks import MAX_TASKS

__all__ = ["DataOpsMixin", "build_paste_tasks", "PASTE_MAX_ITEMS"]

PASTE_MAX_ITEMS = 100


def build_paste_tasks(drafts, category_ids: list[str], existing_count: int) -> tuple[list[dict], int]:
    """清洗前端逐行识别出的粘贴草稿，返回 (任务列表, 跳过数)。

    每条草稿独立过 ics.build_tasks（clean_task 校验 + make_series 展开重复），
    一条废行只损失自己，不毁整批；全部废行或总数将超出 MAX_TASKS 时抛 ValueError。
    """
    created: list[dict] = []
    skipped = 0
    for draft in drafts:
        try:
            created.extend(ics.build_tasks([draft], category_ids))
        except ValueError:
            skipped += 1
    if not created:
        raise ValueError("没有识别出可导入的日程：请确认每行都带日期和时间")
    if existing_count + len(created) > MAX_TASKS:
        raise ValueError("计划总数不能超过 10000 项，请先清理旧日程")
    return created, skipped


class DataOpsMixin:
    # =================================================================== 备份

    def export_data(self):
        parent = self.main_window if self.main_window is not None else None
        path, _selected = QFileDialog.getSaveFileName(
            parent,
            "导出南七日程备份",
            self.store.suggested_export_path(),
            "JSON 备份 (*.json)",
        )
        if not path:
            return None
        return self.store.export_to(path)

    def import_data(self):
        parent = self.main_window if self.main_window is not None else None
        path, _selected = QFileDialog.getOpenFileName(
            parent,
            "导入南七日程备份",
            "",
            "JSON 备份 (*.json)",
        )
        if not path:
            return None
        incoming = self.store.load_backup(path)

        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("导入南七日程备份")
        box.setText(f"导入 {len(incoming['tasks'])} 项计划？")
        box.setInformativeText(
            "相同 ID 的计划将使用备份中的内容，其余现有计划保留。导入前会自动保存完整备份。"
        )
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        confirm = box.addButton("导入并合并", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is not confirm:
            return None

        self.store.write_side_backup("before-import")
        if self.store._load_failed:
            return self.store.restore_backup(incoming)
        return self.store.change(lambda next_state: merge_import(next_state, incoming))

    # =================================================================== 日历互通（v1.4.2）

    def export_ics(self):
        """全部任务导出成 .ics（Google / Apple / 滴答清单等都认识的标准格式）。"""
        parent = self.main_window if self.main_window is not None else None
        path, _selected = QFileDialog.getSaveFileName(
            parent,
            "导出日历（.ics）",
            self.store.suggested_ics_path(),
            "iCalendar (*.ics)",
        )
        if not path:
            return None
        text = ics.export_ics(self.store.state["tasks"])
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)  # 文本自带 CRLF，newline="" 防止再转一次
        return path

    def import_ics(self):
        """从 .ics 导入日历事件（确认后追加，现有日程不受影响）。"""
        parent = self.main_window if self.main_window is not None else None
        path, _selected = QFileDialog.getOpenFileName(
            parent,
            "导入日历（.ics）",
            "",
            "iCalendar (*.ics)",
        )
        if not path:
            return None
        return self._import_file(
            path,
            lambda text, categories=None: (ics.parse_events(text, categories=categories), 0),
            parent, "日历事件",
        )

    def export_csv(self):
        """导出滴答清单（TickTick）兼容的 CSV，便于在滴答网页版导入。"""
        parent = self.main_window if self.main_window is not None else None
        path, _selected = QFileDialog.getSaveFileName(
            parent,
            "导出滴答清单 CSV",
            self.store.suggested_csv_path(),
            "CSV (*.csv)",
        )
        if not path:
            return None
        text = build_csv_text(self.store.state["tasks"], self.store.state["categories"])
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

    def import_csv(self):
        """从滴答清单（TickTick）的 CSV 导入任务（中英表头都认）。"""
        parent = self.main_window if self.main_window is not None else None
        path, _selected = QFileDialog.getOpenFileName(
            parent,
            "导入滴答清单 CSV",
            "",
            "CSV (*.csv)",
        )
        if not path:
            return None
        return self._import_file(path, parse_rows, parent, "滴答清单任务")

    def _read_text_file(self, path: str) -> str:
        try:
            return Path(path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                return Path(path).read_text(encoding="gbk")
            except (OSError, UnicodeDecodeError) as error:
                raise ValueError(f"读取文件失败：{error}") from None
        except OSError as error:
            raise ValueError(f"读取文件失败：{error}") from None

    def _import_file(self, path: str, parser, parent, label: str) -> str:
        """ICS 与 CSV 共用的导入尾部：解析 → 确认 → 入库。

        parser(text, categories=…) 统一返回 (草稿列表, 跳过行数)——草稿形状与
        ics.parse_events 的产物一致，build_tasks 是两个格式共用的转换器。
        """
        content = self._read_text_file(path)
        categories = self.store.state["categories"]
        drafts, skipped = parser(content, categories=categories)
        if not drafts:
            raise ValueError(f"文件里没有可导入的{label}")
        created = ics.build_tasks(drafts, [category["id"] for category in categories])
        if len(self.store.state["tasks"]) + len(created) > MAX_TASKS:
            raise ValueError("计划总数不能超过 10000 项，请先清理旧日程")

        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(f"导入{label}")
        box.setText(f"导入 {len(created)} 项日程？")
        if skipped:
            box.setText(f"导入 {len(created)} 项日程？（{skipped} 行缺标题或日期，已跳过）")
        titles: list[str] = []
        for draft in drafts:
            if draft["title"] not in titles:
                titles.append(draft["title"])
        shown = "、".join(titles[:5]) + ("…" if len(titles) > 5 else "")
        box.setInformativeText(shown + "\n\n将作为普通日程追加，现有日程不受影响。")
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        confirm = box.addButton("导入", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is not confirm:
            return None
        self.store.change(lambda next_state: next_state["tasks"].extend(created))
        return path

    def import_paste(self, drafts) -> dict:
        """粘贴批量导入：前端已逐行识别并预览确认，这里直接清洗入库。"""
        if not isinstance(drafts, list) or not drafts:
            raise ValueError("没有可导入的日程")
        if len(drafts) > PASTE_MAX_ITEMS:
            raise ValueError(f"一次最多导入 {PASTE_MAX_ITEMS} 项")
        created, skipped = build_paste_tasks(
            drafts,
            [category["id"] for category in self.store.state["categories"]],
            len(self.store.state["tasks"]),
        )
        self.store.change(lambda next_state: next_state["tasks"].extend(created))
        return {"imported": len(created), "skipped": skipped}

    def open_data_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.data_dir)))

    # =================================================================== 附件

    def pick_attachments(self) -> list[dict]:
        """文件选择框（计划的附件）；取消时返回空列表。"""
        parent = self.main_window if self.main_window is not None else None
        paths, _selected = QFileDialog.getOpenFileNames(parent, "选择附件")
        result = []
        for path in paths:
            name = os.path.basename(path)
            validate_attachment(path, [path])
            self._picked_attachments.add(path)
            result.append({"name": name, "path": path})
        return result

    def open_attachment(self, path) -> None:
        registered = list(self._picked_attachments) + [a["path"] for t in self.store.state["tasks"] for a in t.get("attachments", [])]
        target = validate_attachment(path, registered)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            raise ValueError("系统无法打开此附件")
        return None
