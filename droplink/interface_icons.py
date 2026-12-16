"""Small vector icons, rendered at multiple resolutions for desktop scaling."""
from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QIcon, QPixmap, QPainter
from PyQt6.QtSvg import QSvgRenderer


def interface_icon(name):
    shapes = {
        'folder': '<path d="M3 7V5h7l3 3h8v12H3z M3 10h18" fill="none" stroke="#b7c3d4" stroke-width="1.7" stroke-linejoin="round"/>',
        'dropbox': '<g fill="#6694f4"><path d="M6 2 12 6 6 10 0 6z M18 2 24 6 18 10 12 6z M6 11 12 15 6 19 0 15z M18 11 24 15 18 19 12 15z M6 20 12 16 18 20 12 24z"/></g>',
        'settings': '<g fill="none" stroke="#b7c3d4" stroke-width="1.7"><path d="m9 2 6 0 .5 3 2 1 3-.9 3 5-2.5 2v2l2.5 2-3 5-3-.9-2 1-.5 3H9l-.5-3-2-1-3 .9-3-5 2.5-2v-2L.5 10l3-5 3 .9 2-1z" transform="translate(1 0) scale(.92)"/><circle cx="12" cy="12" r="3.4"/></g>',
        'clock': '<path d="M10 1h4v3h-4z" fill="#b7c3d4"/><circle cx="12" cy="14" r="9" fill="#5986ed"/><path d="M12 8v6l3 2" fill="none" stroke="white" stroke-width="2" stroke-linecap="round"/>',
    }
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">' + shapes[name] + '</svg>'
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    icon = QIcon()
    for size in (24, 32, 48, 64):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pix)
    return icon
