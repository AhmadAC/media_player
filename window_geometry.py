# window_geometry.py
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication


def snap_window_left(window):
    if window.isFullScreen():
        window.exit_fullscreen()
    if window.isMaximized():
        window.showNormal()

    screens = QApplication.screens()
    curr_screen = window.screen() or QGuiApplication.primaryScreen()
    avail = curr_screen.availableGeometry()
    half_w = avail.width() // 2

    curr_geo = window.geometry()
    is_already_left = (abs(curr_geo.x() - avail.x()) < 20 and
                       abs(curr_geo.width() - half_w) < 30)

    if is_already_left and len(screens) > 1:
        try:
            idx = screens.index(curr_screen)
            prev_screen = screens[(idx - 1) % len(screens)]
            avail_prev = prev_screen.availableGeometry()
            prev_half_w = avail_prev.width() // 2
            window.setGeometry(avail_prev.x() + prev_half_w, avail_prev.y(),
                               avail_prev.width() - prev_half_w, avail_prev.height())
            return
        except (ValueError, IndexError):
            pass

    window.setGeometry(avail.x(), avail.y(), half_w, avail.height())


def snap_window_right(window):
    if window.isFullScreen():
        window.exit_fullscreen()
    if window.isMaximized():
        window.showNormal()

    screens = QApplication.screens()
    curr_screen = window.screen() or QGuiApplication.primaryScreen()
    avail = curr_screen.availableGeometry()
    half_w = avail.width() // 2
    right_x = avail.x() + half_w
    right_w = avail.width() - half_w

    curr_geo = window.geometry()
    is_already_right = (abs(curr_geo.x() - right_x) < 20 and
                        abs(curr_geo.width() - right_w) < 30)

    if is_already_right and len(screens) > 1:
        try:
            idx = screens.index(curr_screen)
            next_screen = screens[(idx + 1) % len(screens)]
            avail_next = next_screen.availableGeometry()
            next_half_w = avail_next.width() // 2
            window.setGeometry(avail_next.x(), avail_next.y(), next_half_w, avail_next.height())
            return
        except (ValueError, IndexError):
            pass

    window.setGeometry(right_x, avail.y(), right_w, avail.height())


def snap_window_up(window):
    if window.isFullScreen():
        window.exit_fullscreen()
    window.showMaximized()


def snap_window_down(window):
    if window.isFullScreen():
        window.exit_fullscreen()
    elif window.isMaximized():
        window.showNormal()
    else:
        window.showMinimized()