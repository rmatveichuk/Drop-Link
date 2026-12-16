"""Preview loading and UI icons."""

import os
import re
from PyQt6.QtCore import QObject, pyqtSignal, Qt
from PyQt6.QtWidgets import QTableWidgetItem
from PyQt6.QtGui import QIcon, QFont, QColor, QPixmap, QPainter, QPainterPath, QPen, QBrush

from .project_paths import is_ignored_file

AVATAR_CACHE = {}
STATUS_ICON_CACHE = {}
PLAY_ICON_CACHE = {}
STOP_ICON_CACHE = {}


class NumericTableWidgetItem(QTableWidgetItem):
    def __lt__(self, other):
        if not isinstance(other, QTableWidgetItem):
            return super().__lt__(other)
        self_match = re.match(r'^(\d+)', self.text())
        other_match = re.match(r'^(\d+)', other.text())
        if self_match and other_match:
            return int(self_match.group(1)) < int(other_match.group(1))
        return self.text() < other.text()

def get_latest_output_image_and_files(local_path):
    import os
    image_extensions = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
    all_files = []
    if not os.path.exists(local_path):
        return None, []
    try:
        for root, dirs, files in os.walk(local_path):
            for f in files:
                if is_ignored_file(f):
                    continue
                fpath = os.path.join(root, f)
                try:
                    stat = os.stat(fpath)
                    all_files.append((fpath, stat.st_mtime, stat.st_size))
                except OSError:
                    pass
    except Exception:
        return None, []
        
    if not all_files:
        return None, []
        
    # Сортируем по дате изменения (сначала свежие)
    all_files.sort(key=lambda x: x[1], reverse=True)
    
    # Находим последнее изображение
    newest_image = None
    for fpath, mtime, size in all_files:
        ext = os.path.splitext(fpath)[1].lower()
        if ext in image_extensions:
            newest_image = fpath
            break
            
    return newest_image, all_files[:5]

def load_scaled_image(image_path, max_width, max_height):
    from PyQt6.QtGui import QImageReader
    from PyQt6.QtCore import Qt
    reader = QImageReader(image_path)
    reader.setAutoTransform(True)
    orig_size = reader.size()
    if orig_size.isValid():
        orig_size.scale(max_width, max_height, Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(orig_size)
    return reader.read()

class PreviewLoader(QObject):
    preview_ready = pyqtSignal(str, str, list) # project_name, image_path, recent_files
    
    def load_preview(self, project_name, local_path):
        import threading
        def run():
            image_path, recent_files = get_latest_output_image_and_files(local_path)
            self.preview_ready.emit(project_name, image_path or "", recent_files)
        threading.Thread(target=run, daemon=True).start()

def get_avatar_pixmap(initials: str, bg_color_hex: str = "#3b6ebb", size: int = 22) -> QPixmap:
    cache_key = f"{initials}_{bg_color_hex}_{size}"
    if cache_key in AVATAR_CACHE:
        return AVATAR_CACHE[cache_key]
        
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)
    
    color = QColor(bg_color_hex) if bg_color_hex and bg_color_hex.startswith("#") else QColor("#3b6ebb")
    painter.fillPath(path, color)
    
    if initials:
        font = QFont("Segoe UI", int(size * 0.42), QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(0, 0, size, size, Qt.AlignmentFlag.AlignCenter, initials[:2].upper())
        
    painter.end()
    AVATAR_CACHE[cache_key] = pixmap
    return pixmap

def get_status_icon(color_hex: str, size: int = 14) -> QIcon:
    if not color_hex:
        color_hex = "#87909e"
    cache_key = f"{color_hex}_{size}"
    if cache_key in STATUS_ICON_CACHE:
        return STATUS_ICON_CACHE[cache_key]

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    color = QColor(color_hex) if color_hex and color_hex.startswith("#") else QColor("#87909e")
    
    # Outer ring
    painter.setPen(QPen(color, 1.5))
    painter.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 50)))
    painter.drawEllipse(1, 1, size - 2, size - 2)

    # Inner center dot
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(color))
    painter.drawEllipse(size // 2 - 2, size // 2 - 2, 4, 4)

    painter.end()

    icon = QIcon(pixmap)
    STATUS_ICON_CACHE[cache_key] = icon
    return icon

def get_play_icon(size: int = 16) -> QIcon:
    cache_key = f"play_{size}"
    if cache_key in PLAY_ICON_CACHE:
        return PLAY_ICON_CACHE[cache_key]

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    path = QPainterPath()
    path.moveTo(3, 2)
    path.lineTo(size - 1, size / 2.0)
    path.lineTo(3, size - 2)
    path.closeSubpath()

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor("#cccccc")))
    painter.drawPath(path)
    painter.end()

    icon = QIcon(pixmap)
    PLAY_ICON_CACHE[cache_key] = icon
    return icon

def get_stop_icon(size: int = 14) -> QIcon:
    cache_key = f"stop_{size}"
    if cache_key in STOP_ICON_CACHE:
        return STOP_ICON_CACHE[cache_key]

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor("#ff5252")))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 1.5, 1.5)
    painter.end()

    icon = QIcon(pixmap)
    STOP_ICON_CACHE[cache_key] = icon
    return icon
