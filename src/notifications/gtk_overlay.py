#!/usr/bin/env python3
"""
Custom GTK Overlay Notification System

Sol üst köşeden sağa doğru kayarak açılan,
siyah arka planlı, yeşil yazılı bildirimler.

Usage:
    # As module
    from src.notifications.gtk_overlay import show_notification
    show_notification("BUY AAPL", "150 shares @ $185.50", "buy")

    # As script
    python3 gtk_overlay.py "Title" "Body" "type"
"""

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')

from gi.repository import Gtk, Gdk, GLib, Pango
import sys
import threading
import queue
import time
from typing import Optional
from dataclasses import dataclass
from enum import Enum


class NotifyType(Enum):
    INFO = "info"
    BUY = "buy"
    SELL = "sell"
    SIGNAL = "signal"
    POLY = "poly"


# Color schemes for different notification types
COLORS = {
    NotifyType.INFO: {
        "bg": "#0a0a0a",
        "fg": "#ffffff",
        "border": "#333333",
        "accent": "#666666",
    },
    NotifyType.BUY: {
        "bg": "#0a0a0a",
        "fg": "#00ff00",
        "border": "#00ff00",
        "accent": "#00aa00",
    },
    NotifyType.SELL: {
        "bg": "#0a0a0a",
        "fg": "#ff4444",
        "border": "#ff4444",
        "accent": "#aa0000",
    },
    NotifyType.SIGNAL: {
        "bg": "#0a0a0a",
        "fg": "#ffff00",
        "border": "#ffff00",
        "accent": "#aaaa00",
    },
    NotifyType.POLY: {
        "bg": "#0a0a0a",
        "fg": "#9945FF",
        "border": "#9945FF",
        "accent": "#6622aa",
    },
}


@dataclass
class NotificationData:
    title: str
    body: str
    notify_type: NotifyType = NotifyType.INFO
    timeout: int = 5000  # ms


class NotificationWindow(Gtk.Window):
    """Single notification popup window."""

    WIDTH = 380
    HEIGHT = 100
    MARGIN = 15
    ANIMATION_STEPS = 15
    ANIMATION_INTERVAL = 20  # ms

    def __init__(self, data: NotificationData, y_offset: int = 0, on_close=None):
        super().__init__(type=Gtk.WindowType.POPUP)

        self.data = data
        self.y_offset = y_offset
        self.on_close_callback = on_close
        self.colors = COLORS.get(data.notify_type, COLORS[NotifyType.INFO])

        # Window setup
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_app_paintable(True)
        self.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)

        # Size
        self.set_default_size(self.WIDTH, self.HEIGHT)
        self.set_size_request(self.WIDTH, self.HEIGHT)

        # Transparency
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual:
            self.set_visual(visual)

        # Position (start off-screen left)
        self.target_x = self.MARGIN
        self.target_y = self.MARGIN + y_offset
        self.current_x = -self.WIDTH

        # Force position with gravity
        self.set_gravity(Gdk.Gravity.NORTH_WEST)
        self.move(self.current_x, self.target_y)

        # Connect to realize for repositioning
        self.connect("realize", self._on_realize)

        # Build UI
        self._build_ui()

        # Animation state
        self.animation_step = 0
        self.closing = False

        # Connect draw signal for custom rendering
        self.connect("draw", self._on_draw)

    def _on_realize(self, widget):
        """Force position after window is realized."""
        self.get_window().move(self.current_x, self.target_y)

    def _build_ui(self):
        """Build the notification UI."""
        # Main container
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        main_box.set_margin_start(15)
        main_box.set_margin_end(15)
        main_box.set_margin_top(12)
        main_box.set_margin_bottom(12)

        # Title
        title_label = Gtk.Label()
        title_label.set_markup(
            f'<span font_family="monospace" font_weight="bold" '
            f'foreground="{self.colors["fg"]}" font_size="12000">'
            f'{GLib.markup_escape_text(self.data.title)}</span>'
        )
        title_label.set_halign(Gtk.Align.START)
        title_label.set_ellipsize(Pango.EllipsizeMode.END)
        main_box.pack_start(title_label, False, False, 0)

        # Body
        body_label = Gtk.Label()
        # Slightly dimmer color for body
        body_color = self.colors["fg"] if self.data.notify_type != NotifyType.INFO else "#cccccc"
        body_label.set_markup(
            f'<span font_family="monospace" '
            f'foreground="{body_color}" font_size="10000">'
            f'{GLib.markup_escape_text(self.data.body)}</span>'
        )
        body_label.set_halign(Gtk.Align.START)
        body_label.set_line_wrap(True)
        body_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        body_label.set_max_width_chars(45)
        body_label.set_ellipsize(Pango.EllipsizeMode.END)
        body_label.set_lines(2)
        main_box.pack_start(body_label, True, True, 5)

        # Timestamp
        timestamp = time.strftime("%H:%M:%S")
        time_label = Gtk.Label()
        time_label.set_markup(
            f'<span font_family="monospace" foreground="#666666" font_size="8000">'
            f'{timestamp}</span>'
        )
        time_label.set_halign(Gtk.Align.END)
        main_box.pack_start(time_label, False, False, 0)

        self.add(main_box)

    def _on_draw(self, widget, cr):
        """Custom drawing for rounded corners and border."""
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        radius = 12

        # Clear background
        cr.set_operator(1)  # CAIRO_OPERATOR_SOURCE
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()

        # Draw rounded rectangle
        cr.set_operator(0)  # CAIRO_OPERATOR_OVER

        # Background
        self._draw_rounded_rect(cr, 0, 0, width, height, radius)
        bg = Gdk.RGBA()
        bg.parse(self.colors["bg"])
        cr.set_source_rgba(bg.red, bg.green, bg.blue, 0.95)
        cr.fill_preserve()

        # Border
        border = Gdk.RGBA()
        border.parse(self.colors["border"])
        cr.set_source_rgba(border.red, border.green, border.blue, 0.8)
        cr.set_line_width(2)
        cr.stroke()

        # Left accent bar
        accent = Gdk.RGBA()
        accent.parse(self.colors["border"])
        cr.set_source_rgba(accent.red, accent.green, accent.blue, 1.0)
        self._draw_rounded_rect(cr, 0, 0, 4, height, 2)
        cr.fill()

        return False

    def _draw_rounded_rect(self, cr, x, y, width, height, radius):
        """Draw a rounded rectangle path."""
        from math import pi
        cr.new_sub_path()
        cr.arc(x + width - radius, y + radius, radius, -pi/2, 0)
        cr.arc(x + width - radius, y + height - radius, radius, 0, pi/2)
        cr.arc(x + radius, y + height - radius, radius, pi/2, pi)
        cr.arc(x + radius, y + radius, radius, pi, 3*pi/2)
        cr.close_path()

    def slide_in(self):
        """Animate sliding in from left."""
        self.show_all()
        GLib.timeout_add(self.ANIMATION_INTERVAL, self._animate_in)

    def _animate_in(self):
        """Animation step for sliding in."""
        if self.closing:
            return False

        self.animation_step += 1
        progress = min(1.0, self.animation_step / self.ANIMATION_STEPS)

        # Ease out cubic
        progress = 1 - pow(1 - progress, 3)

        self.current_x = int(-self.WIDTH + (self.WIDTH + self.target_x) * progress)
        self.move(self.current_x, self.target_y)

        if self.animation_step >= self.ANIMATION_STEPS:
            # Start close timer
            GLib.timeout_add(self.data.timeout, self.slide_out)
            return False

        return True

    def slide_out(self):
        """Animate sliding out to left."""
        self.closing = True
        self.animation_step = 0
        GLib.timeout_add(self.ANIMATION_INTERVAL, self._animate_out)
        return False

    def _animate_out(self):
        """Animation step for sliding out."""
        self.animation_step += 1
        progress = min(1.0, self.animation_step / self.ANIMATION_STEPS)

        # Ease in cubic
        progress = pow(progress, 3)

        new_x = int(self.target_x - (self.WIDTH + self.target_x) * progress)
        self.move(new_x, self.target_y)

        if self.animation_step >= self.ANIMATION_STEPS:
            self.destroy()
            if self.on_close_callback:
                self.on_close_callback(self)
            return False

        return True


class NotificationManager:
    """Manages multiple notification windows."""

    STACK_SPACING = 110  # Vertical spacing between stacked notifications

    def __init__(self):
        self.active_windows = []
        self.notification_queue = queue.Queue()
        self._gtk_ready = False
        self._gtk_thread = None

    def _on_window_close(self, window):
        """Handle window close."""
        if window in self.active_windows:
            self.active_windows.remove(window)
            # Reposition remaining windows
            GLib.idle_add(self._reposition_windows)

    def _reposition_windows(self):
        """Reposition windows after one closes."""
        for i, win in enumerate(self.active_windows):
            new_y = NotificationWindow.MARGIN + i * self.STACK_SPACING
            win.target_y = new_y
            win.move(win.current_x, new_y)
        return False

    def show(self, title: str, body: str, notify_type: str = "info", timeout: int = 5000):
        """Show a notification."""
        try:
            ntype = NotifyType(notify_type.lower())
        except ValueError:
            ntype = NotifyType.INFO

        data = NotificationData(
            title=title,
            body=body,
            notify_type=ntype,
            timeout=timeout,
        )

        # Calculate y offset based on active windows
        y_offset = len(self.active_windows) * self.STACK_SPACING

        # Create and show window
        window = NotificationWindow(data, y_offset, self._on_window_close)
        self.active_windows.append(window)
        window.slide_in()


# Global manager instance
_manager: Optional[NotificationManager] = None
_gtk_initialized = False


def _ensure_gtk():
    """Ensure GTK is initialized."""
    global _gtk_initialized
    if not _gtk_initialized:
        # Required for X11
        import os
        if 'DISPLAY' not in os.environ:
            os.environ['DISPLAY'] = ':0'
        _gtk_initialized = True


def show_notification(title: str, body: str, notify_type: str = "info", timeout: int = 5000):
    """
    Show a notification from any thread.

    Args:
        title: Notification title
        body: Notification body text
        notify_type: One of "info", "buy", "sell", "signal", "poly"
        timeout: Auto-hide timeout in milliseconds
    """
    global _manager

    _ensure_gtk()

    if _manager is None:
        _manager = NotificationManager()

    # Schedule on GTK thread
    GLib.idle_add(_manager.show, title, body, notify_type, timeout)


def run_notification_server():
    """Run GTK main loop (blocking)."""
    _ensure_gtk()
    Gtk.main()


def stop_notification_server():
    """Stop GTK main loop."""
    GLib.idle_add(Gtk.main_quit)


# CLI interface
if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 gtk_overlay.py <title> <body> [type] [timeout_ms]")
        print("Types: info, buy, sell, signal, poly")
        sys.exit(1)

    title = sys.argv[1]
    body = sys.argv[2]
    notify_type = sys.argv[3] if len(sys.argv) > 3 else "info"
    timeout = int(sys.argv[4]) if len(sys.argv) > 4 else 5000

    _ensure_gtk()
    _manager = NotificationManager()

    # Show notification after GTK starts
    GLib.timeout_add(100, _manager.show, title, body, notify_type, timeout)

    # Auto-quit after notification closes
    GLib.timeout_add(timeout + 2000, Gtk.main_quit)

    Gtk.main()
