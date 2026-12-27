"""Interactive 1080x2400 Android 15 state machine and Material-You PFVF renderer."""

from __future__ import annotations

import html
from typing import Literal

from phonefarm.domain.pfdp import (
    DeviceHelloPayload,
    PfvfCodec,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
    encode_pfvf_frame,
)

MONTHS_RU: tuple[str, ...] = (
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)

GENDERS_RU: tuple[str, ...] = (
    "Женский",
    "Мужской",
    "Не указан",
)

ScreenId = Literal[
    "home",
    "google_welcome",
    "name_entry",
    "birthday_gender",
    "username_entry",
    "password_entry",
    "privacy_terms",
    "account_created_success",
]


class VirtualAndroidStateMachine:
    """Deterministic Android 15 UI state machine implementing Google Account Registration."""

    def __init__(self, device_id: str = "sim-pixel7-01") -> None:
        self.device_id = device_id
        self.screen_info = ScreenInfo(width=1080, height=2400, density_dpi=420)
        self.screen_id: ScreenId = "home"
        self.welcome_menu_open: bool = False
        self.active_dropdown: Literal["month", "gender"] | None = None
        self.focused_field: str | None = None

        self.first_name: str = ""
        self.last_name: str = ""
        self.birth_day: str = ""
        self.birth_month: str = ""
        self.birth_year: str = ""
        self.gender: str = ""
        self.username: str = ""
        self.password: str = ""
        self.terms_scrolled: bool = False

        self.last_gesture_points: list[TouchPoint] = []
        self.last_gesture_kind: str = ""

    def reset(self) -> None:
        self.screen_id = "home"
        self.welcome_menu_open = False
        self.active_dropdown = None
        self.focused_field = None
        self.first_name = ""
        self.last_name = ""
        self.birth_day = ""
        self.birth_month = ""
        self.birth_year = ""
        self.gender = ""
        self.username = ""
        self.password = ""
        self.terms_scrolled = False
        self.last_gesture_points = []
        self.last_gesture_kind = ""

    @property
    def current_package(self) -> str:
        if self.screen_id == "home":
            return "com.google.android.apps.nexuslauncher"
        if self.screen_id == "account_created_success":
            return "com.android.settings"
        return "com.google.android.gms"

    def build_hello(self) -> DeviceHelloPayload:
        return DeviceHelloPayload(
            model="Google Pixel 7 (Virtual Android 15)",
            android_version="15",
            screen=self.screen_info,
            capabilities=["uinput_touch", "ui_hierarchy", "svg_stream", "root_shell"],
            root_provider="KernelSU-Next+SUSFS (Simulated)",
            battery_level=88,
            current_package=self.current_package,
        )

    def launch_app(self, package: str, screen_hint: str = "") -> None:
        self.active_dropdown = None
        self.focused_field = None
        self.welcome_menu_open = False
        if package == "com.android.settings" and (
            screen_hint == "accounts_add_google" or not screen_hint
        ):
            self.screen_id = "google_welcome"
        elif package == "com.google.android.gms":
            self.screen_id = "google_welcome"
        else:
            self.screen_id = "home"

    def get_hierarchy(self) -> ScreenHierarchyPayload:
        nodes: list[UiNode] = []

        if self.screen_id == "home":
            nodes.append(
                UiNode(
                    node_id="home_add_google",
                    class_name="android.widget.Button",
                    resource_id="com.android.settings:id/quick_add_google",
                    text="Добавить аккаунт Google",
                    clickable=True,
                    bounds=UiBounds(left=84, top=1480, right=996, bottom=1660),
                )
            )
        elif self.screen_id == "google_welcome":
            nodes.append(
                UiNode(
                    node_id="gw_title",
                    class_name="android.widget.TextView",
                    resource_id="com.google.android.gms:id/header_title",
                    text="Вход в аккаунт Google",
                    bounds=UiBounds(left=72, top=320, right=1008, bottom=430),
                )
            )
            nodes.append(
                UiNode(
                    node_id="gw_create_btn",
                    class_name="android.widget.Button",
                    resource_id="com.google.android.gms:id/create_account_btn",
                    text="Создать аккаунт",
                    clickable=True,
                    bounds=UiBounds(left=72, top=1940, right=520, bottom=2090),
                )
            )
            if self.welcome_menu_open:
                nodes.append(
                    UiNode(
                        node_id="gw_menu_personal",
                        class_name="android.widget.TextView",
                        resource_id="com.google.android.gms:id/account_type_personal",
                        text="Для личного использования",
                        clickable=True,
                        bounds=UiBounds(left=72, top=1620, right=720, bottom=1760),
                    )
                )
                nodes.append(
                    UiNode(
                        node_id="gw_menu_work",
                        class_name="android.widget.TextView",
                        resource_id="com.google.android.gms:id/account_type_business",
                        text="Для работы или бизнеса",
                        clickable=True,
                        bounds=UiBounds(left=72, top=1770, right=720, bottom=1910),
                    )
                )

        elif self.screen_id == "name_entry":
            nodes.extend(
                [
                    UiNode(
                        node_id="name_first",
                        class_name="android.widget.EditText",
                        resource_id="com.google.android.gms:id/firstName",
                        text=self.first_name,
                        content_desc="Имя",
                        clickable=True,
                        editable=True,
                        focused=self.focused_field == "firstName",
                        bounds=UiBounds(left=72, top=560, right=1008, bottom=710),
                    ),
                    UiNode(
                        node_id="name_last",
                        class_name="android.widget.EditText",
                        resource_id="com.google.android.gms:id/lastName",
                        text=self.last_name,
                        content_desc="Фамилия",
                        clickable=True,
                        editable=True,
                        focused=self.focused_field == "lastName",
                        bounds=UiBounds(left=72, top=760, right=1008, bottom=910),
                    ),
                    UiNode(
                        node_id="name_next",
                        class_name="android.widget.Button",
                        resource_id="com.google.android.gms:id/sud_navbar_next",
                        text="Далее",
                        clickable=True,
                        bounds=UiBounds(left=700, top=1960, right=1008, bottom=2095),
                    ),
                ]
            )

        elif self.screen_id == "birthday_gender":
            nodes.extend(
                [
                    UiNode(
                        node_id="bday_day",
                        class_name="android.widget.EditText",
                        resource_id="com.google.android.gms:id/day",
                        text=self.birth_day,
                        content_desc="День",
                        clickable=True,
                        editable=True,
                        focused=self.focused_field == "day",
                        bounds=UiBounds(left=72, top=560, right=340, bottom=710),
                    ),
                    UiNode(
                        node_id="bday_month",
                        class_name="android.widget.Spinner",
                        resource_id="com.google.android.gms:id/month",
                        text=self.birth_month or "Месяц",
                        content_desc="Месяц",
                        clickable=True,
                        bounds=UiBounds(left=370, top=560, right=710, bottom=710),
                    ),
                    UiNode(
                        node_id="bday_year",
                        class_name="android.widget.EditText",
                        resource_id="com.google.android.gms:id/year",
                        text=self.birth_year,
                        content_desc="Год",
                        clickable=True,
                        editable=True,
                        focused=self.focused_field == "year",
                        bounds=UiBounds(left=740, top=560, right=1008, bottom=710),
                    ),
                    UiNode(
                        node_id="bday_gender",
                        class_name="android.widget.Spinner",
                        resource_id="com.google.android.gms:id/gender",
                        text=self.gender or "Пол",
                        content_desc="Пол",
                        clickable=True,
                        bounds=UiBounds(left=72, top=770, right=1008, bottom=920),
                    ),
                    UiNode(
                        node_id="bday_next",
                        class_name="android.widget.Button",
                        resource_id="com.google.android.gms:id/sud_navbar_next",
                        text="Далее",
                        clickable=True,
                        bounds=UiBounds(left=700, top=1960, right=1008, bottom=2095),
                    ),
                ]
            )
            if self.active_dropdown == "month":
                for idx, m_name in enumerate(MONTHS_RU):
                    col = idx % 2
                    row = idx // 2
                    left = 100 + col * 450
                    top = 980 + row * 140
                    nodes.append(
                        UiNode(
                            node_id=f"opt_month_{idx}",
                            class_name="android.widget.CheckedTextView",
                            text=m_name,
                            clickable=True,
                            bounds=UiBounds(left=left, top=top, right=left + 420, bottom=top + 120),
                        )
                    )
            elif self.active_dropdown == "gender":
                for idx, g_name in enumerate(GENDERS_RU):
                    top = 980 + idx * 155
                    nodes.append(
                        UiNode(
                            node_id=f"opt_gender_{idx}",
                            class_name="android.widget.CheckedTextView",
                            text=g_name,
                            clickable=True,
                            bounds=UiBounds(left=100, top=top, right=980, bottom=top + 135),
                        )
                    )

        elif self.screen_id == "username_entry":
            nodes.extend(
                [
                    UiNode(
                        node_id="user_input",
                        class_name="android.widget.EditText",
                        resource_id="com.google.android.gms:id/username",
                        text=self.username,
                        content_desc="Имя пользователя Gmail",
                        clickable=True,
                        editable=True,
                        focused=self.focused_field == "username",
                        bounds=UiBounds(left=72, top=580, right=1008, bottom=730),
                    ),
                    UiNode(
                        node_id="user_next",
                        class_name="android.widget.Button",
                        resource_id="com.google.android.gms:id/sud_navbar_next",
                        text="Далее",
                        clickable=True,
                        bounds=UiBounds(left=700, top=1960, right=1008, bottom=2095),
                    ),
                ]
            )

        elif self.screen_id == "password_entry":
            masked = "•" * len(self.password)
            nodes.extend(
                [
                    UiNode(
                        node_id="pass_input",
                        class_name="android.widget.EditText",
                        resource_id="com.google.android.gms:id/passwd",
                        text=masked,
                        content_desc="Пароль",
                        clickable=True,
                        editable=True,
                        focused=self.focused_field == "passwd",
                        bounds=UiBounds(left=72, top=580, right=1008, bottom=730),
                    ),
                    UiNode(
                        node_id="pass_next",
                        class_name="android.widget.Button",
                        resource_id="com.google.android.gms:id/sud_navbar_next",
                        text="Далее",
                        clickable=True,
                        bounds=UiBounds(left=700, top=1960, right=1008, bottom=2095),
                    ),
                ]
            )

        elif self.screen_id == "privacy_terms":
            nodes.append(
                UiNode(
                    node_id="terms_header",
                    class_name="android.widget.TextView",
                    text="Конфиденциальность и условия",
                    bounds=UiBounds(left=72, top=300, right=1008, bottom=410),
                )
            )
            if self.terms_scrolled:
                nodes.append(
                    UiNode(
                        node_id="terms_accept_btn",
                        class_name="android.widget.Button",
                        resource_id="com.google.android.gms:id/sud_navbar_next",
                        text="Принимаю",
                        clickable=True,
                        bounds=UiBounds(left=640, top=1960, right=1008, bottom=2095),
                    )
                )
            else:
                nodes.append(
                    UiNode(
                        node_id="terms_scroll_hint",
                        class_name="android.widget.TextView",
                        text="Прокрутите вниз до конца текста",
                        bounds=UiBounds(left=72, top=1960, right=1008, bottom=2070),
                    )
                )

        elif self.screen_id == "account_created_success":
            email = f"{self.username}@gmail.com" if self.username else "user@gmail.com"
            nodes.extend(
                [
                    UiNode(
                        node_id="success_title",
                        class_name="android.widget.TextView",
                        resource_id="com.android.settings:id/account_success_title",
                        text="Аккаунт Google добавлен",
                        bounds=UiBounds(left=72, top=520, right=1008, bottom=650),
                    ),
                    UiNode(
                        node_id="success_email",
                        class_name="android.widget.TextView",
                        resource_id="com.android.settings:id/account_email",
                        text=email,
                        bounds=UiBounds(left=72, top=690, right=1008, bottom=790),
                    ),
                ]
            )

        return ScreenHierarchyPayload(
            package_name=self.current_package,
            activity_name=f".{self.screen_id}",
            nodes=nodes,
        )

    def apply_touch_path(self, touch_path: TouchPathCommandPayload) -> None:
        self.last_gesture_points = list(touch_path.points)
        self.last_gesture_kind = touch_path.gesture_kind

        if touch_path.gesture_kind == "swipe":
            p0 = touch_path.points[0]
            pn = touch_path.points[-1]
            if self.screen_id == "privacy_terms" and (p0.y - pn.y) >= 320:
                self.terms_scrolled = True
            return

        # Tap / long_press hit testing using initial contact coordinate
        tx = touch_path.points[0].x
        ty = touch_path.points[0].y
        hierarchy = self.get_hierarchy()

        # Check overlaid modal/dropdown nodes in reverse z-order so popups receive hits first
        hit_node: UiNode | None = None
        for node in reversed(hierarchy.nodes):
            if node.clickable and node.bounds.contains(tx, ty):
                hit_node = node
                break

        if hit_node is None:
            return

        if self.screen_id == "home" and hit_node.node_id == "home_add_google":
            self.screen_id = "google_welcome"
            self.welcome_menu_open = False

        elif self.screen_id == "google_welcome":
            if hit_node.node_id == "gw_create_btn":
                self.welcome_menu_open = not self.welcome_menu_open
            elif hit_node.node_id in ("gw_menu_personal", "gw_menu_work"):
                self.welcome_menu_open = False
                self.screen_id = "name_entry"
                self.focused_field = None

        elif self.screen_id == "name_entry":
            if hit_node.node_id == "name_first":
                self.focused_field = "firstName"
            elif hit_node.node_id == "name_last":
                self.focused_field = "lastName"
            elif hit_node.node_id == "name_next" and self.first_name.strip():
                self.focused_field = None
                self.screen_id = "birthday_gender"

        elif self.screen_id == "birthday_gender":
            if hit_node.node_id.startswith("opt_month_"):
                self.birth_month = hit_node.text
                self.active_dropdown = None
            elif hit_node.node_id.startswith("opt_gender_"):
                self.gender = hit_node.text
                self.active_dropdown = None
            elif hit_node.node_id == "bday_day":
                self.active_dropdown = None
                self.focused_field = "day"
            elif hit_node.node_id == "bday_year":
                self.active_dropdown = None
                self.focused_field = "year"
            elif hit_node.node_id == "bday_month":
                self.focused_field = None
                self.active_dropdown = "month"
            elif hit_node.node_id == "bday_gender":
                self.focused_field = None
                self.active_dropdown = "gender"
            elif hit_node.node_id == "bday_next":
                if self.birth_day and self.birth_month and self.birth_year and self.gender:
                    self.active_dropdown = None
                    self.focused_field = None
                    self.screen_id = "username_entry"

        elif self.screen_id == "username_entry":
            if hit_node.node_id == "user_input":
                self.focused_field = "username"
            elif hit_node.node_id == "user_next" and self.username.strip():
                self.focused_field = None
                self.screen_id = "password_entry"

        elif self.screen_id == "password_entry":
            if hit_node.node_id == "pass_input":
                self.focused_field = "passwd"
            elif hit_node.node_id == "pass_next" and len(self.password) >= 4:
                self.focused_field = None
                self.terms_scrolled = False
                self.screen_id = "privacy_terms"

        elif self.screen_id == "privacy_terms":
            if hit_node.node_id == "terms_accept_btn" and self.terms_scrolled:
                self.screen_id = "account_created_success"

    def append_char(self, ch: str) -> None:
        if self.focused_field == "firstName":
            self.first_name += ch
        elif self.focused_field == "lastName":
            self.last_name += ch
        elif self.focused_field == "day":
            self.birth_day += ch
        elif self.focused_field == "year":
            self.birth_year += ch
        elif self.focused_field == "username":
            self.username += ch
        elif self.focused_field == "passwd":
            self.password += ch

    def delete_last_char(self) -> None:
        if self.focused_field == "firstName":
            self.first_name = self.first_name[:-1]
        elif self.focused_field == "lastName":
            self.last_name = self.last_name[:-1]
        elif self.focused_field == "day":
            self.birth_day = self.birth_day[:-1]
        elif self.focused_field == "year":
            self.birth_year = self.birth_year[:-1]
        elif self.focused_field == "username":
            self.username = self.username[:-1]
        elif self.focused_field == "passwd":
            self.password = self.password[:-1]

    def apply_type_sequence(self, sequence: TypeSequenceCommandPayload) -> None:
        for item in sequence.keystrokes:
            self.append_char(item.char)

    def render_svg(self) -> str:
        """Render current 1080x2400 Material-You Android 15 screen as crisp UTF-8 SVG."""
        esc = html.escape
        hierarchy = self.get_hierarchy()

        parts: list[str] = [
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 2400" width="1080" height="2400">',
            "<defs>",
            '<linearGradient id="bgHome" x1="0" y1="0" x2="1" y2="1">',
            '<stop offset="0%" stop-color="#0f172a"/><stop offset="100%" stop-color="#1e293b"/>',
            "</linearGradient>",
            "</defs>",
        ]

        bg_fill = "url(#bgHome)" if self.screen_id == "home" else "#f8fafc"
        text_primary = "#f8fafc" if self.screen_id == "home" else "#0f172a"
        text_muted = "#94a3b8" if self.screen_id == "home" else "#475569"

        parts.append(f'<rect x="0" y="0" width="1080" height="2400" fill="{bg_fill}"/>')

        # Android 15 Status bar
        parts.append(
            f'<text x="64" y="82" fill="{text_primary}" font-family="sans-serif" font-size="38" font-weight="600">12:45</text>'
        )
        parts.append(
            f'<text x="720" y="82" fill="{text_muted}" font-family="sans-serif" font-size="32">5G  •  Root OK  •  88%</text>'
        )

        # Google G badge & header on GMS screens
        if self.screen_id != "home":
            parts.append(
                '<circle cx="540" cy="215" r="48" fill="#e0f2fe"/>'
                '<text x="540" y="234" text-anchor="middle" fill="#2563eb" font-family="sans-serif" font-size="56" font-weight="700">G</text>'
            )

        titles: dict[ScreenId, tuple[str, str]] = {
            "home": ("Pixel 7 — Android 15", "Устройство готово к приему сценария PFDP/1.0"),
            "google_welcome": ("Вход в аккаунт", "Используйте аккаунт Google или создайте новый"),
            "name_entry": ("Создать аккаунт Google", "Введите имя и фамилию"),
            "birthday_gender": ("Общие сведения", "Укажите дату рождения и пол"),
            "username_entry": ("Выберите адрес Gmail", "Придумайте адрес электронной почты"),
            "password_entry": ("Создайте надежный пароль", "Используйте буквы, цифры и спецсимволы"),
            "privacy_terms": ("Конфиденциальность и условия", "Чтобы создать аккаунт Google, примите условия"),
            "account_created_success": ("Готово!", "Новый аккаунт успешно зарегистрирован на устройстве"),
        }
        h1, sub = titles[self.screen_id]
        y_title = 420 if self.screen_id == "home" else 340
        parts.append(
            f'<text x="540" y="{y_title}" text-anchor="middle" fill="{text_primary}" font-family="sans-serif" font-size="54" font-weight="700">{esc(h1)}</text>'
        )
        parts.append(
            f'<text x="540" y="{y_title + 68}" text-anchor="middle" fill="{text_muted}" font-family="sans-serif" font-size="34">{esc(sub)}</text>'
        )

        # Privacy & Terms body card
        if self.screen_id == "privacy_terms":
            parts.append(
                '<rect x="72" y="480" width="936" height="1380" rx="28" fill="#ffffff" stroke="#cbd5e1" stroke-width="3"/>'
            )
            terms_lines = (
                [
                    "Раздел 4. Защита аккаунта и сервисы Google Play",
                    "• Вы управляете историей приложений и веб-поиска.",
                    "• Настройки конфиденциальности доступны в разделе",
                    "  «Управление аккаунтом Google» на этом смартфоне.",
                    "• Нажимая «Принимаю», вы соглашаетесь с Условиями",
                    "  использования Google и Политикой конфиденциальности.",
                    "",
                    "✓ Конец документа достигнут — кнопка «Принимаю» активна.",
                ]
                if self.terms_scrolled
                else [
                    "Раздел 1. Какие данные мы обрабатываем при создании аккаунта",
                    "• Имя, дата рождения и выбранный адрес @gmail.com.",
                    "• Технические параметры безопасности Android-устройства.",
                    "• Данные синхронизации контактов и резервных копий.",
                    "",
                    "Раздел 2. Зачем мы обрабатываем данные",
                    "• Обеспечение работы сервисов и защита от спама.",
                    "",
                    "↓ Свайпните экран вверх пальцем, чтобы дочитать до конца ↓",
                ]
            )
            for idx, line in enumerate(terms_lines):
                color = "#16a34a" if line.startswith("✓") else ("#2563eb" if line.startswith("↓") else "#334155")
                parts.append(
                    f'<text x="116" y="{570 + idx * 82}" fill="{color}" font-family="sans-serif" font-size="33">{esc(line)}</text>'
                )

        # Success card
        if self.screen_id == "account_created_success":
            email = f"{self.username}@gmail.com" if self.username else "user@gmail.com"
            full_name = f"{self.first_name} {self.last_name}".strip() or "Пользователь"
            parts.append(
                '<rect x="92" y="500" width="896" height="580" rx="36" fill="#ecfdf5" stroke="#10b981" stroke-width="4"/>'
                '<circle cx="540" cy="640" r="64" fill="#10b981"/>'
                '<text x="540" y="664" text-anchor="middle" fill="#ffffff" font-family="sans-serif" font-size="68" font-weight="700">✓</text>'
                f'<text x="540" y="790" text-anchor="middle" fill="#065f46" font-family="sans-serif" font-size="48" font-weight="700">Аккаунт Google добавлен</text>'
                f'<text x="540" y="875" text-anchor="middle" fill="#047857" font-family="sans-serif" font-size="40" font-weight="600">{esc(email)}</text>'
                f'<text x="540" y="950" text-anchor="middle" fill="#334155" font-family="sans-serif" font-size="34">{esc(full_name)} • {esc(self.birth_day)} {esc(self.birth_month)} {esc(self.birth_year)}</text>'
            )

        # Render interactive UI nodes (inputs, buttons, popups)
        for node in hierarchy.nodes:
            if node.node_id in ("gw_title", "terms_header", "success_title", "success_email"):
                continue
            b = node.bounds
            if node.editable:
                stroke = "#2563eb" if node.focused else "#94a3b8"
                sw = 5 if node.focused else 3
                parts.append(
                    f'<rect x="{b.left}" y="{b.top}" width="{b.width}" height="{b.height}" rx="20" fill="#ffffff" stroke="{stroke}" stroke-width="{sw}"/>'
                )
                label = node.content_desc or node.resource_id.split("/")[-1]
                val = node.text
                if val:
                    suffix = "@gmail.com" if node.node_id == "user_input" else ""
                    cursor = "|" if node.focused else ""
                    parts.append(
                        f'<text x="{b.left + 26}" y="{b.top + 42}" fill="#2563eb" font-family="sans-serif" font-size="24">{esc(label)}</text>'
                        f'<text x="{b.left + 26}" y="{b.top + 105}" fill="#0f172a" font-family="sans-serif" font-size="42" font-weight="500">{esc(val + cursor + suffix)}</text>'
                    )
                else:
                    cursor = "|" if node.focused else ""
                    parts.append(
                        f'<text x="{b.left + 28}" y="{b.top + 92}" fill="#64748b" font-family="sans-serif" font-size="38">{esc(label + cursor)}</text>'
                    )
            elif node.class_name == "android.widget.Spinner":
                parts.append(
                    f'<rect x="{b.left}" y="{b.top}" width="{b.width}" height="{b.height}" rx="20" fill="#ffffff" stroke="#64748b" stroke-width="3"/>'
                    f'<text x="{b.left + 28}" y="{b.top + 92}" fill="#0f172a" font-family="sans-serif" font-size="38">{esc(node.text)}</text>'
                    f'<text x="{b.right - 52}" y="{b.top + 92}" fill="#475569" font-family="sans-serif" font-size="34">▼</text>'
                )
            elif node.node_id.startswith(("opt_month_", "opt_gender_", "gw_menu_")):
                parts.append(
                    f'<rect x="{b.left}" y="{b.top}" width="{b.width}" height="{b.height}" rx="18" fill="#eff6ff" stroke="#3b82f6" stroke-width="3"/>'
                    f'<text x="{b.left + 28}" y="{b.top + int(b.height * 0.63)}" fill="#1e3a8a" font-family="sans-serif" font-size="35" font-weight="600">{esc(node.text)}</text>'
                )
            elif node.clickable:
                is_primary = node.text in ("Далее", "Принимаю", "Добавить аккаунт Google")
                fill = "#2563eb" if is_primary else "#e2e8f0"
                fg = "#ffffff" if is_primary else "#1d4ed8"
                cx, cy = b.center
                parts.append(
                    f'<rect x="{b.left}" y="{b.top}" width="{b.width}" height="{b.height}" rx="32" fill="{fill}"/>'
                    f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" fill="{fg}" font-family="sans-serif" font-size="38" font-weight="600">{esc(node.text)}</text>'
                )
            else:
                parts.append(
                    f'<text x="{b.left + 12}" y="{b.top + 64}" fill="#64748b" font-family="sans-serif" font-size="34">{esc(node.text)}</text>'
                )

        # Android bottom gesture pill
        pill_color = "#64748b" if self.screen_id == "home" else "#94a3b8"
        parts.append(
            f'<rect x="370" y="2335" width="340" height="14" rx="7" fill="{pill_color}"/>'
        )
        parts.append("</svg>")
        return "".join(parts)

    def render_pfvf_frame(self) -> bytes:
        svg_bytes = self.render_svg().encode("utf-8")
        return encode_pfvf_frame(
            codec=PfvfCodec.SVG,
            width=self.screen_info.width,
            height=self.screen_info.height,
            payload=svg_bytes,
        )
