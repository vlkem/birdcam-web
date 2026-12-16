from typing import Literal

from fastapi import Request

from birdcam_web.config import settings

Lang = Literal["en", "ru"]
LANG_COOKIE_NAME = "birdcam_lang"

TRANSLATIONS: dict[Lang, dict[str, str]] = {
    "en": {
        "sign_in_title": "Birdcam — Sign In",
        "sign_in_subtitle": "Enter family password to watch the feeder",
        "password_placeholder": "Password",
        "sign_in_btn": "Sign In",
        "invalid_password": "Invalid password. Please try again.",
        "sign_out_btn": "Sign Out",
        "connecting": "Connecting...",
        "storage": "Storage",
        "gb": "GB",
        "mb": "MB",
        "loading_stream_title": "Loading stream...",
        "loading_stream_text": "Connecting to camera feed.",
        "snapshot_btn": "Snapshot",
        "record_btn": "Record Video",
        "stop_record_btn": "Stop Recording",
        "unmute_btn": "Unmute",
        "mute_btn": "Mute",
        "fullscreen_btn": "Fullscreen",
        "reconnect_btn": "Reconnect",
        "tab_snapshots": "Snapshots",
        "tab_recordings": "Recordings",
        "close_btn": "Close",
        "download_btn": "Download",
        "delete_btn": "Delete",
        "status_demo_live": "Demo Live",
        "status_online": "Online",
        "status_demo_ready": "Demo Ready",
        "overlay_demo_title": "Demo Mode (Local Preview)",
        "overlay_demo_text": "go2rtc stream engine is not running yet. You can still test snapshots, video recording, and the gallery.",
        "status_sleeping": "Sleeping",
        "overlay_sleep_title": "Camera is Sleeping",
        "overlay_sleep_text": "Saving solar battery. Live stream wakes up automatically when a bird visits the feeder.",
        "empty_snapshots": "No snapshots yet. Click 'Snapshot' to capture a photo.",
        "empty_recordings": "No recordings yet. Click 'Record Video' to save a clip.",
        "toast_snapshot_saved": "Snapshot saved!",
        "toast_record_started": "Recording started",
        "toast_record_saved": "Recording saved!",
        "toast_reconnecting": "Reconnecting stream...",
        "toast_deleted": "Deleted",
        "confirm_delete": "Delete {filename}?",
        "date_locale": "en-US",
    },
    "ru": {
        "sign_in_title": "Birdcam — Вход",
        "sign_in_subtitle": "Введите семейный пароль для доступа к кормушке",
        "password_placeholder": "Пароль",
        "sign_in_btn": "Войти",
        "invalid_password": "Неверный пароль. Попробуйте ещё раз.",
        "sign_out_btn": "Выйти",
        "connecting": "Подключение...",
        "storage": "Хранилище",
        "gb": "ГБ",
        "mb": "МБ",
        "loading_stream_title": "Загрузка трансляции...",
        "loading_stream_text": "Подключаемся к видеопотоку камеры.",
        "snapshot_btn": "Скриншот",
        "record_btn": "Записать видео",
        "stop_record_btn": "Остановить запись",
        "unmute_btn": "Вкл. звук",
        "mute_btn": "Выкл. звук",
        "fullscreen_btn": "На весь экран",
        "reconnect_btn": "Переподключить",
        "tab_snapshots": "Скриншоты",
        "tab_recordings": "Записи",
        "close_btn": "Закрыть",
        "download_btn": "Скачать",
        "delete_btn": "Удалить",
        "status_demo_live": "Демо-эфир",
        "status_online": "В сети",
        "status_demo_ready": "Демо готово",
        "overlay_demo_title": "Демо-режим (локальный предпросмотр)",
        "overlay_demo_text": "Движок трансляции go2rtc ещё не запущен. Вы уже можете проверять скриншоты, запись видео и галерею.",
        "status_sleeping": "Спит",
        "overlay_sleep_title": "Камера спит",
        "overlay_sleep_text": "Экономит заряд солнечной батареи. Трансляция включится автоматически, когда прилетит птица.",
        "empty_snapshots": "Скриншотов пока нет. Нажмите «Скриншот», чтобы сделать фото.",
        "empty_recordings": "Записей пока нет. Нажмите «Записать видео», чтобы сохранить ролик.",
        "toast_snapshot_saved": "Скриншот сохранён!",
        "toast_record_started": "Запись началась",
        "toast_record_saved": "Видеозапись сохранена!",
        "toast_reconnecting": "Переподключение потока...",
        "toast_deleted": "Удалено",
        "confirm_delete": "Удалить {filename}?",
        "date_locale": "ru-RU",
    },
}


def get_lang(request: Request) -> Lang:
    cookie_lang = request.cookies.get(LANG_COOKIE_NAME)
    if cookie_lang in ("en", "ru"):
        return cookie_lang
    return settings.default_lang


def get_translations(lang: Lang) -> dict[str, str]:
    return TRANSLATIONS[lang]
