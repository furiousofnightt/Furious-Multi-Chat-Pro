"""
Diálogo de configuração de Usuários Permitidos & Usuários Especiais para o TTS do TikTok.
As alterações são salvas automaticamente no settings.json.
"""
import os
from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, pyqtProperty
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from utils.resource_path import resource_path
from utils.translations import get_translation


class ToggleSwitch(QCheckBox):
    """Switch animado estilo moderno (trilho + bolinha branca deslizante)."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._thumb_pos = 23.0 if checked else 3.0
        self._anim = QPropertyAnimation(self, b"thumb_pos", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setChecked(bool(checked))
        self.toggled.connect(self._animate_thumb)

    @pyqtProperty(float)
    def thumb_pos(self):
        return self._thumb_pos

    @thumb_pos.setter
    def thumb_pos(self, pos):
        self._thumb_pos = pos
        self.update()

    def _animate_thumb(self, checked: bool):
        self._anim.stop()
        self._anim.setStartValue(self._thumb_pos)
        self._anim.setEndValue(23.0 if checked else 3.0)
        self._anim.start()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Trilho
        track_rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        if not self.isEnabled():
            track_color = QColor("#2f2f2f")
        elif self.isChecked():
            track_color = QColor("#fe2c55")
        else:
            track_color = QColor("#4a4a4a")

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track_color)
        p.drawRoundedRect(track_rect, 11, 11)

        # Bolinha branca
        thumb_color = QColor("#aaaaaa") if not self.isEnabled() else QColor("#ffffff")
        p.setBrush(thumb_color)
        p.drawEllipse(QRectF(self._thumb_pos, 3.0, 18.0, 18.0))
        p.end()


class SpecialUsersDialog(QDialog):
    """Sub-diálogo para adicionar/remover @usernames da lista de usuários especiais do TikTok."""

    def __init__(self, users_list, lang="pt-br", parent=None):
        super().__init__(parent)
        self.lang = lang
        self.users = list(users_list or [])
        self.setWindowTitle(get_translation("tts_tiktok_special_title", lang))
        self.setMinimumSize(380, 360)
        self.setModal(True)

        icon_path = resource_path("assets/icone.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.setStyleSheet("""
            QDialog { background-color: #1e1e1e; color: white; font-family: 'Segoe UI'; }
            QLineEdit {
                background-color: #2a2a2a; color: white;
                border: 1px solid #444; border-radius: 5px; padding: 7px 10px;
            }
            QLineEdit:focus { border-color: #fe2c55; }
            QListWidget {
                background-color: #242424; color: white;
                border: 1px solid #333; border-radius: 6px; padding: 4px;
            }
            QListWidget::item { padding: 6px 8px; border-radius: 4px; }
            QListWidget::item:selected { background-color: #3a3a3a; }
            QPushButton {
                background-color: #3a3a3a; color: white; border: none;
                border-radius: 5px; padding: 7px 12px; font-weight: bold;
            }
            QPushButton:hover { background-color: #505050; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        input_row = QHBoxLayout()
        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText(get_translation("tts_tiktok_special_placeholder", lang))
        self.input_field.returnPressed.connect(self._add_user)
        add_btn = QPushButton(get_translation("tts_tiktok_special_add", lang))
        add_btn.setStyleSheet("background-color: #fe2c55; color: white;")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(self._add_user)
        input_row.addWidget(self.input_field, 1)
        input_row.addWidget(add_btn)
        layout.addLayout(input_row)

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)

        btn_row = QHBoxLayout()
        remove_btn = QPushButton("Remover selecionado" if lang == "pt-br" else "Remove selected")
        remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remove_btn.clicked.connect(self._remove_selected)
        close_btn = QPushButton("OK")
        close_btn.setStyleSheet("background-color: #007acc; color: white;")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(remove_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._refresh_list()

    def _refresh_list(self):
        self.list_widget.clear()
        for u in self.users:
            item = QListWidgetItem(f"@{u}")
            item.setData(Qt.ItemDataRole.UserRole, u)
            self.list_widget.addItem(item)

    def _add_user(self):
        raw = self.input_field.text().strip().lstrip("@").lower()
        if not raw:
            return
        if raw not in self.users:
            self.users.append(raw)
            self._refresh_list()
        self.input_field.clear()

    def _remove_selected(self):
        for item in self.list_widget.selectedItems():
            val = item.data(Qt.ItemDataRole.UserRole)
            if val in self.users:
                self.users.remove(val)
        self._refresh_list()


class TikTokTTSUsersDialog(QDialog):
    """Janela de filtros de usuários do TikTok para o Bot de Voz (TTS)."""

    def __init__(self, settings_manager, parent=None):
        super().__init__(parent)
        self.settings_manager = settings_manager
        self.lang = self.settings_manager.settings.get("language", "pt-br")
        self.setWindowTitle(get_translation("tts_tiktok_users_title", self.lang))
        self.setMinimumWidth(500)
        self.setModal(True)

        icon_path = resource_path("assets/icone.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.setStyleSheet("""
            QDialog { background-color: #1c1c1c; color: #f0f0f0; font-family: 'Segoe UI'; }
            QLabel { color: #f0f0f0; }
            QSpinBox {
                background-color: #2b2b2b; color: white;
                border: 1px solid #444; border-radius: 4px;
                padding: 3px 6px; min-width: 34px; max-width: 44px; font-weight: bold;
            }
            QSpinBox:focus { border-color: #fe2c55; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        # Cabeçalho
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel(get_translation("tts_tiktok_users_title", self.lang))
        title_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: white;")
        sub_lbl = QLabel(get_translation("tts_tiktok_users_subtitle", self.lang))
        sub_lbl.setStyleSheet("font-size: 11px; color: #999;")
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        layout.addLayout(title_col)

        # Banner de aviso (visível quando ninguém está permitido)
        self.warn_box = QFrame()
        self.warn_box.setStyleSheet("""
            QFrame {
                background-color: #332717;
                border: 1px solid #664a22;
                border-radius: 8px;
            }
        """)
        def make_svg_icon(svg_rel_path: str, size: int = 16) -> QLabel:
            lbl = QLabel()
            lbl.setFixedSize(size, size)
            lbl.setScaledContents(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("border: none; background: transparent; padding: 0px; margin: 0px;")
            lbl.setPixmap(QIcon(resource_path(svg_rel_path)).pixmap(QSize(size * 2, size * 2)))
            return lbl

        warn_layout = QHBoxLayout(self.warn_box)
        warn_layout.setContentsMargins(12, 10, 12, 10)
        warn_layout.setSpacing(10)
        warn_icon = make_svg_icon("assets/warning.svg", 20)
        warn_text_col = QVBoxLayout()
        warn_text_col.setSpacing(2)
        warn_title = QLabel(get_translation("tts_tiktok_warn_title", self.lang))
        warn_title.setStyleSheet("font-weight: bold; color: #fbbf24; font-size: 12px; border: none;")
        warn_desc = QLabel(get_translation("tts_tiktok_warn_desc", self.lang))
        warn_desc.setStyleSheet("color: #e5d0a1; font-size: 11px; border: none;")
        warn_desc.setWordWrap(True)
        warn_text_col.addWidget(warn_title)
        warn_text_col.addWidget(warn_desc)
        warn_layout.addWidget(warn_icon, 0, Qt.AlignmentFlag.AlignTop)
        warn_layout.addLayout(warn_text_col, 1)
        layout.addWidget(self.warn_box)

        s = self.settings_manager.settings

        def make_toggle(checked: bool) -> ToggleSwitch:
            return ToggleSwitch(checked=bool(checked), parent=self)

        def add_row(title_text, toggle_widget, subtitle_text=None, extra_widget=None):
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(2, 4, 2, 4)
            row_layout.setSpacing(10)

            text_col = QVBoxLayout()
            text_col.setSpacing(1)
            lbl = QLabel(title_text)
            lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #f2f2f2;")
            text_col.addWidget(lbl)
            if subtitle_text:
                sub = QLabel(subtitle_text)
                sub.setStyleSheet("font-size: 11px; color: #8c8c8c;")
                sub.setWordWrap(True)
                text_col.addWidget(sub)
            row_layout.addLayout(text_col, 1)

            if extra_widget is not None:
                row_layout.addWidget(extra_widget)

            row_layout.addWidget(toggle_widget)
            layout.addWidget(row_widget)
            return row_widget

        # 1. Todos os Usuários
        self.chk_all = make_toggle(s.get("tts_tiktok_all_users", True))
        add_row(
            get_translation("tts_tiktok_all_users", self.lang),
            self.chk_all,
            subtitle_text=get_translation("tts_tiktok_all_users_desc", self.lang),
        )

        # 2. Seguidores
        self.chk_followers = make_toggle(s.get("tts_tiktok_followers", False))
        add_row(get_translation("tts_tiktok_followers", self.lang), self.chk_followers)

        # 3. Super Fãs / Assinantes
        self.chk_subs = make_toggle(s.get("tts_tiktok_subscribers", False))
        add_row(get_translation("tts_tiktok_subscribers", self.lang), self.chk_subs)

        # 4. Moderadores
        self.chk_mods = make_toggle(s.get("tts_tiktok_moderators", False))
        add_row(get_translation("tts_tiktok_moderators", self.lang), self.chk_mods)

        def make_stepper(min_val: int, max_val: int, initial_val: int):
            box = QWidget()
            lay = QHBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(3)

            btn_style = """
                QPushButton {
                    background-color: #2f2f2f; color: #eee; font-weight: bold;
                    border: 1px solid #444; border-radius: 4px; padding: 0px; font-size: 13px;
                }
                QPushButton:hover { background-color: #444; color: white; border-color: #fe2c55; }
                QPushButton:pressed { background-color: #fe2c55; color: white; }
            """

            btn_minus = QPushButton("−")
            btn_minus.setFixedSize(22, 24)
            btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_minus.setStyleSheet(btn_style)

            spin = QSpinBox()
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            spin.setRange(min_val, max_val)
            spin.setValue(initial_val)

            btn_plus = QPushButton("+")
            btn_plus.setFixedSize(22, 24)
            btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_plus.setStyleSheet(btn_style)

            btn_minus.clicked.connect(spin.stepDown)
            btn_plus.clicked.connect(spin.stepUp)

            lay.addWidget(btn_minus)
            lay.addWidget(spin)
            lay.addWidget(btn_plus)
            return box, spin

        # 5. Membros da equipe (Nível mín. X)
        self.chk_team = make_toggle(s.get("tts_tiktok_team_members", False))
        team_extra = QWidget()
        team_extra_lay = QHBoxLayout(team_extra)
        team_extra_lay.setContentsMargins(0, 0, 0, 0)
        team_extra_lay.setSpacing(6)
        team_icon = make_svg_icon("assets/icon_shield.svg", 16)
        team_lbl = QLabel(get_translation("tts_tiktok_min_level", self.lang))
        team_lbl.setStyleSheet("color: #bbb; font-size: 11px;")
        team_stepper, self.spin_team_level = make_stepper(1, 50, int(s.get("tts_tiktok_team_min_level", 1)))
        team_extra_lay.addWidget(team_icon)
        team_extra_lay.addWidget(team_lbl)
        team_extra_lay.addWidget(team_stepper)
        add_row(get_translation("tts_tiktok_team_members", self.lang), self.chk_team, extra_widget=team_extra)

        # 6. Maiores doadores (Top X)
        self.chk_top = make_toggle(s.get("tts_tiktok_top_gifters", False))
        top_extra = QWidget()
        top_extra_lay = QHBoxLayout(top_extra)
        top_extra_lay.setContentsMargins(0, 0, 0, 0)
        top_extra_lay.setSpacing(6)
        top_icon = make_svg_icon("assets/tiktok_top_gifter.svg", 16)
        top_lbl = QLabel(get_translation("tts_tiktok_top_prefix", self.lang))
        top_lbl.setStyleSheet("color: #bbb; font-size: 11px;")
        top_stepper, self.spin_top_count = make_stepper(1, 10, int(s.get("tts_tiktok_top_gifters_count", 3)))
        top_extra_lay.addWidget(top_icon)
        top_extra_lay.addWidget(top_lbl)
        top_extra_lay.addWidget(top_stepper)
        add_row(get_translation("tts_tiktok_top_gifters", self.lang), self.chk_top, extra_widget=top_extra)

        # 7. Usuários especiais (Gerenciar)
        self.chk_special = make_toggle(s.get("tts_tiktok_special_enabled", False))
        self.special_users = list(s.get("tts_tiktok_special_users", []))
        self.btn_manage_special = QPushButton(get_translation('tts_tiktok_manage_btn', self.lang))
        self.btn_manage_special.setIcon(QIcon(resource_path("assets/list_manage.svg")))
        self.btn_manage_special.setIconSize(QSize(14, 14))
        self.btn_manage_special.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage_special.setStyleSheet("""
            QPushButton {
                background-color: transparent; color: #ff4d70;
                border: none; font-weight: bold; font-size: 12px; padding: 4px 8px;
            }
            QPushButton:hover { color: #ff7a95; text-decoration: underline; }
        """)
        self.btn_manage_special.clicked.connect(self._open_special_manager)
        add_row(
            get_translation("tts_tiktok_special_users", self.lang),
            self.chk_special,
            extra_widget=self.btn_manage_special,
        )

        # Conectar sinais para salvar automaticamente
        for w in (
            self.chk_all,
            self.chk_followers,
            self.chk_subs,
            self.chk_mods,
            self.chk_team,
            self.chk_top,
            self.chk_special,
        ):
            w.stateChanged.connect(self._on_changed)

        self.spin_team_level.valueChanged.connect(self._on_changed)
        self.spin_top_count.valueChanged.connect(self._on_changed)

        self._update_warning()

    def _open_special_manager(self):
        dlg = SpecialUsersDialog(self.special_users, lang=self.lang, parent=self)
        if dlg.exec():
            self.special_users = dlg.users
            self._on_changed()

    def _update_warning(self):
        anyone_allowed = (
            self.chk_all.isChecked()
            or self.chk_followers.isChecked()
            or self.chk_subs.isChecked()
            or self.chk_mods.isChecked()
            or self.chk_team.isChecked()
            or self.chk_top.isChecked()
            or self.chk_special.isChecked()
        )
        self.warn_box.setVisible(not anyone_allowed)

    def _on_changed(self, *_):
        self._update_warning()
        s = self.settings_manager.settings
        s["tts_tiktok_all_users"] = self.chk_all.isChecked()
        s["tts_tiktok_followers"] = self.chk_followers.isChecked()
        s["tts_tiktok_subscribers"] = self.chk_subs.isChecked()
        s["tts_tiktok_moderators"] = self.chk_mods.isChecked()
        s["tts_tiktok_team_members"] = self.chk_team.isChecked()
        s["tts_tiktok_team_min_level"] = self.spin_team_level.value()
        s["tts_tiktok_top_gifters"] = self.chk_top.isChecked()
        s["tts_tiktok_top_gifters_count"] = self.spin_top_count.value()
        s["tts_tiktok_special_enabled"] = self.chk_special.isChecked()
        s["tts_tiktok_special_users"] = list(self.special_users)
        self.settings_manager.save_settings()
