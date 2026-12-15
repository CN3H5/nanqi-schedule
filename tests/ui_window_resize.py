"""Exercise continuous resizing and maximize/restore using isolated app data."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix="nanqi-resize-")
os.environ["NANQI_DATA_DIR"] = data.name

from nanqi.webengine import prepare_webengine
prepare_webengine()
from PySide6 import QtWebEngineWidgets
from PySide6.QtCore import QObject, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from nanqi.controller import AppController


class Counter(QObject):
    count = 0

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.count += 1
        return False


def check_frame():
    image = window.grab().toImage()
    assert not image.isNull()
    colors = [image.pixelColor(image.width()*x//20, image.height()*y//20).value()
              for x in range(1, 20) for y in range(1, 20)]
    assert sum(v < 8 for v in colors) < len(colors) // 5, "black area"
    assert len(set(colors)) > 3, "blank frame"


app = QApplication([])
controller = AppController(app, start_hidden=True)
window = controller.main_window
counter = Counter()
window.view.installEventFilter(counter)
try:
    window.resize(1050, 720)
    window.show()
    QTest.qWait(2300)
    check_frame()
    counter.count = 0
    for i in range(80):
        step = min(i, 80-i)
        window.resize(1050 + step*6, 720 + step*3)
        QTest.qWait(5)
        if i % 5 == 0:
            check_frame()
    QTest.qWait(200)
    assert window.view.size() == window.size()
    print("80 resize requests, WebEngine updates:", counter.count, flush=True)
    for change in (window.showMaximized, window.showNormal) * 3:
        change()
        QTest.qWait(60)
        check_frame()
        QTest.qWait(350)
        check_frame()
        assert window.view.size() == window.size()
    print("PASS 29 frame samples, DPR", window.devicePixelRatioF(), flush=True)
finally:
    controller.request_quit()
