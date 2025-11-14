# main_gui.py
import sys

from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap

# OpenCV는 카메라 표시용
try:
    import cv2
    CV2_AVAILABLE = True
    print("[INFO] OpenCV 사용 가능 → 카메라 변환 활성")
except Exception as e:
    cv2 = None
    CV2_AVAILABLE = False
    print(f"[WARN] OpenCV 사용 불가 → 카메라 표시 비활성 ({e})")

from ui_draft import Ui_Dialog
from ros_worker import RosWorker


class MainDialog(QDialog):
    def __init__(self):
        super().__init__()

        self.ui = Ui_Dialog()
        self.ui.setupUi(self)

        self.active_robot = 1

        self.setWindowTitle(self._make_title())

        # ROS 워커
        self.ros_worker = RosWorker()
        self.ros_worker.start()

        # ───────── 로그창 위젯 찾아두기 ─────────
        # 위쪽(로봇1) / 아래(로봇2)
        self.log_widget1 = (
            getattr(self.ui, "text_log1", None)
            or getattr(self.ui, "plainTextEdit", None)
        )
        self.log_widget2 = (
            getattr(self.ui, "text_log2", None)
            or getattr(self.ui, "plainTextEdit_2", None)
        )

        # ───────── 버튼 연결 ─────────
        # 교대
        self._safe_connect("btn_switch", lambda: self.on_switch_robot())

        # 자율주행 관련
        self._safe_connect("btn_start", self.ros_worker.start_auto)
        self._safe_connect("btn_stop", self.ros_worker.stop_auto)
        self._safe_connect("btn_estop", self.ros_worker.emergency_stop)
        self._safe_connect("btn_buzzer", self.ros_worker.trigger_buzzer)
        self._safe_connect("btn_home", self.ros_worker.go_home)

        # 방향키
        self._safe_press_pair(
            "btn_up",
            lambda: self.ros_worker.send_cmd_vel(0.2, 0.0),
            lambda: self.ros_worker.send_cmd_vel(0.0, 0.0),
        )
        self._safe_press_pair(
            "btn_down",
            lambda: self.ros_worker.send_cmd_vel(-0.2, 0.0),
            lambda: self.ros_worker.send_cmd_vel(0.0, 0.0),
        )
        self._safe_press_pair(
            "btn_left",
            lambda: self.ros_worker.send_cmd_vel(0.0, 0.5),
            lambda: self.ros_worker.send_cmd_vel(0.0, 0.0),
        )
        self._safe_press_pair(
            "btn_right",
            lambda: self.ros_worker.send_cmd_vel(0.0, -0.5),
            lambda: self.ros_worker.send_cmd_vel(0.0, 0.0),
        )

        # QR1~4 버튼 (있으면 연결)
        for i in range(1, 5):
            name = f"btn_qr{i}"
            self._safe_connect(
                name,
                lambda checked=False, qr_id=i: self.ros_worker.go_to_qr(qr_id),
            )

        # 카메라 시그널 연결
        self.ros_worker.image_robot1.connect(self.update_cam1)
        self.ros_worker.image_robot2.connect(self.update_cam2)

        # 로그 시그널 연결
        self.ros_worker.log_robot1.connect(self.append_log1)
        self.ros_worker.log_robot2.connect(self.append_log2)

    # ───────── 유틸: 안전 연결 ─────────
    def _safe_connect(self, obj_name: str, slot):
        btn = getattr(self.ui, obj_name, None)
        if btn is not None:
            btn.clicked.connect(slot)

    def _safe_press_pair(self, obj_name: str, press_slot, release_slot):
        btn = getattr(self.ui, obj_name, None)
        if btn is not None:
            btn.pressed.connect(press_slot)
            btn.released.connect(release_slot)

    # ───────── active_robot ─────────
    def _make_title(self):
        return f"두 대 로봇 관제 GUI - 현재 조종: 로봇 {self.active_robot}"

    def on_switch_robot(self):
        self.active_robot = 2 if self.active_robot == 1 else 1
        self.ros_worker.set_active_robot(self.active_robot)
        self.setWindowTitle(self._make_title())

    # ───────── 카메라 표시 ─────────
    def _cv_to_qpixmap(self, cv_image):
        if not CV2_AVAILABLE or cv_image is None:
            return QPixmap()
        rgb_image = cv2.cvtColor(cv_image, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb_image.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb_image.data, w, h, bytes_per_line, QImage.Format_RGB888)
        return QPixmap.fromImage(qimg)

    def update_cam1(self, cv_image):
        pix = self._cv_to_qpixmap(cv_image)
        label = getattr(self.ui, "label_cam1", None)
        if label is not None and not pix.isNull():
            label.setPixmap(
                pix.scaled(
                    label.width(),
                    label.height(),
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
            )

    def update_cam2(self, cv_image):
        pix = self._cv_to_qpixmap(cv_image)
        label = getattr(self.ui, "label_cam2", None)
        if label is not None and not pix.isNull():
            label.setPixmap(
                pix.scaled(
                    label.width(),
                    label.height(),
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
            )

    # ───────── 로그 표시 ─────────
    def _append_to_log_widget(self, widget, text: str):
        if widget is None:
            return
        # QPlainTextEdit
        if hasattr(widget, "appendPlainText"):
            widget.appendPlainText(text)
        # QTextEdit
        elif hasattr(widget, "append"):
            widget.append(text)
        # 최악의 경우 setPlainText 있는 애
        elif hasattr(widget, "setPlainText") and hasattr(widget, "toPlainText"):
            current = widget.toPlainText()
            widget.setPlainText((current + "\n" + text) if current else text)

    def append_log1(self, text: str):
        self._append_to_log_widget(self.log_widget1, text)

    def append_log2(self, text: str):
        self._append_to_log_widget(self.log_widget2, text)

    # ───────── 종료 ─────────
    def closeEvent(self, event):
        event.accept()


def main():
    app = QApplication(sys.argv)
    dlg = MainDialog()
    dlg.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

