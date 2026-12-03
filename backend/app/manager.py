from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import queue
import re
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import asdict
from typing import Optional
from zoneinfo import ZoneInfo

from .code_extractor import extract_verification_codes
from .config import config
from .crypto import CryptoError, chmod_private, mask_secret
from .imap_logic import (
    TOKEN_ROTATION_ESTIMATED_DAYS,
    _is_outlook_graph_candidate,
    delete_mails_remote,
    download_all_mail_attachments,
    download_mail_attachment,
    fetch_mail_attachments_metadata,
    fetch_mail_body,
    fetch_mails_once,
    format_shanghai_time,
    get_graph_access_token,
    get_oauth_access_token,
    mark_mails_read_remote,
    parse_text_to_accounts,
    probe_account_login,
    send_mail_via_graph,
)
from .models import (
    AppSettings,
    BodyTask,
    DEFAULT_IMPORT_DELIMITERS,
    GroupDefinition,
    MailAccount,
    MailItem,
    TagDefinition,
    account_from_dict,
    account_to_dict,
    normalize_group_proxy_ids,
    normalize_group_receive_intervals,
    normalize_import_delimiters,
    normalize_telegram_mail_groups,
    settings_from_dict,
    settings_to_admin_dict,
    settings_to_dict,
)
from .proxy_support import ProxyConfig, use_proxy
from .storage import SqliteStorage
from .telegram_bot import (
    DEFAULT_TELEGRAM_INSTANT_TEMPLATE,
    DEFAULT_TELEGRAM_SUMMARY_HEADER_TEMPLATE,
    DEFAULT_TELEGRAM_SUMMARY_ITEM_TEMPLATE,
    TELEGRAM_BUTTON_OPTIONS,
    TELEGRAM_SUMMARY_VARIABLES,
    TELEGRAM_TEMPLATE_VARIABLES,
    TelegramBotWorker,
    build_mail_inline_keyboard,
    build_mail_template_context,
    format_translated_subject,
    normalize_telegram_buttons,
    render_telegram_template,
    telegram_api_call,
)
from .translate import normalize_translate_model, normalize_translate_provider


class MailManager:
    VERIFICATION_MAIL_PATTERN = re.compile(
        r"验证码|校验码|验证|临时.*码|temporary|verification|verify|login\s*code|"
        r"one[-\s]*time|passcode|security\s*code|auth(?:entication)?\s*code|otp|openai|chatgpt",
        re.IGNORECASE,
    )

    def __init__(self, storage: SqliteStorage) -> None:
        self.storage = storage
        self.lock = threading.RLock()

        self.accounts: list[MailAccount] = self.storage.load_accounts()
        self.local_read_keys: set[str] = self.storage.load_read_state()
        self.settings: AppSettings = self.storage.load_settings()

        self.all_mails: list[MailItem] = []
        self.mail_items: dict[str, MailItem] = {}
        self.body_tasks: dict[str, BodyTask] = {}

        self.login_q: queue.Queue[tuple[int, int, MailAccount]] = queue.PriorityQueue()
        self.receive_q: queue.Queue[tuple[int, int, MailAccount, bool]] = queue.PriorityQueue()
        self.manual_receive_q: queue.Queue[tuple[int, int, MailAccount, bool]] = queue.PriorityQueue()
        self.body_q: queue.Queue[tuple[MailAccount, MailItem]] = queue.Queue()
        self.queue_sequence = 0

        self._event_lock = threading.Lock()
        self._event_subscribers: set[queue.Queue[dict]] = set()
        self.state_version = 1

        self.notified_keys: set[str] = self.storage.load_notified_keys()

        self.queued_login: set[str] = set()
        self.queued_receive: set[str] = set()
        self.queued_body: set[str] = set()

        self.login_total = 0
        self.login_done = 0
        self.receive_total = 0
        self.receive_done = 0
        self.login_busy_email = ""
        self.login_busy_emails: set[str] = set()
        self.receive_busy_email = ""
        self.receive_busy_emails: set[str] = set()
        self._account_locks_guard = threading.Lock()
        self._account_locks: dict[str, threading.Lock] = {}

        self.token_refresh_running = False
        self.token_refresh_status: dict[str, object] = {
            "running": False,
            "trigger_source": "",
            "only_expiring": False,
            "total": 0,
            "done": 0,
            "started_at": "",
            "finished_at": "",
            "last_summary": None,
            "last_error": "",
        }
        self.backup_running = False
        self.scheduler_stop = threading.Event()
        task_state = self.storage.load_task_state("scheduler")
        self.last_auto_receive_run_at = float(task_state.get("last_auto_receive_run_at", 0.0) or 0.0)
        self.last_token_refresh_run_at = float(task_state.get("last_token_refresh_run_at", 0.0) or 0.0)
        self.last_backup_run_at = float(task_state.get("last_backup_run_at", 0.0) or 0.0)
        self.last_mail_summary_sent_at = float(task_state.get("last_mail_summary_sent_at", time.time()) or time.time())
        self.last_telegram_notification_cutoff_at = float(task_state.get("last_telegram_notification_cutoff_at", time.time()) or time.time())
        self.pending_mail_batch_started_at = float(task_state.get("pending_mail_batch_started_at", 0.0) or 0.0)
        self.last_mail_event_at = float(task_state.get("last_mail_event_at", 0.0) or 0.0)
        raw_group_runs = task_state.get("last_group_auto_receive_at", {})
        self.last_group_auto_receive_at: dict[str, float] = (
            {
                str(k): float(v or 0.0)
                for k, v in raw_group_runs.items()
                if str(k).strip()
            }
            if isinstance(raw_group_runs, dict)
            else {}
        )
        self._last_fast_schedule_log_at = 0.0

        self.settings.custom_groups = self._sort_groups(self.settings.custom_groups)
        self.settings.custom_tags = self._sort_tags(self.settings.custom_tags)
        self.settings.import_delimiters = normalize_import_delimiters(self.settings.import_delimiters)
        self.pending_mail_notifications: list[dict] = []

        repaired_accounts = self._repair_legacy_imported_accounts()
        repaired_mail_cache = 0
        deduplicated_mails = 0
        extracted_code_cache = 0
        for account in self.accounts:
            if not account.group_name:
                account.group_name = "未分组"
            account.mails = self.storage.load_mail_cache(account, self.local_read_keys)
            account_cache_repairs = self._repair_mail_folder_cache(account)
            repaired_mail_cache += account_cache_repairs
            account_dedup = self._deduplicate_account_mails(account)
            deduplicated_mails += account_dedup
            account_codes_changed = False
            for mail in account.mails:
                if self.refresh_verification_codes(mail):
                    extracted_code_cache += 1
                    account_codes_changed = True
            if account.mails and account.status == "待登录":
                account.status = "已缓存"
            if account_cache_repairs or account_dedup or account_codes_changed:
                account.unseen_count = sum(1 for m in account.mails if m.is_unread)
                self.storage.save_mail_cache(account)
        if deduplicated_mails:
            self._save_accounts_state()
            self.log_event(
                "info",
                "mail_cache",
                "deduplicate",
                "batch",
                "清理跨通道重复缓存邮件",
                {"removed": deduplicated_mails},
            )
        if repaired_accounts:
            self._save_accounts_state()
            self.log_event(
                "info",
                "account",
                "repair_import",
                "batch",
                "修复旧导入账号字段",
                {"count": repaired_accounts},
            )
        if repaired_mail_cache:
            self.log_event(
                "warn",
                "mail_cache",
                "repair_folder",
                "batch",
                "修复邮件文件夹缓存",
                {"count": repaired_mail_cache},
            )
        if extracted_code_cache:
            self.log_event(
                "info",
                "verification",
                "extract_cache",
                "batch",
                "提取缓存邮件验证码",
                {"count": extracted_code_cache},
            )
        self.rebuild_mail_pool()
        if not self.notified_keys and self.all_mails:
            seed_keys: set[str] = set()
            for item in self.all_mails:
                seed_keys.update(self._mail_notification_keys(item))
            self.notified_keys.update(seed_keys)
            self.storage.add_notified_keys(seed_keys)
        self._start_workers()
        if self.accounts and self.settings.startup_auto_login:
            startup_accounts = [
                item
                for item in self.accounts.copy()
                if not self._group_is_locked(item.group_name) and item.status != "登录成功"
            ]
            skipped_locked = sum(1 for item in self.accounts if self._group_is_locked(item.group_name))
            kept_logged_in = sum(
                1 for item in self.accounts
                if not self._group_is_locked(item.group_name) and item.status == "登录成功"
            )
            if skipped_locked or kept_logged_in:
                self.log_event(
                    "info",
                    "login",
                    "startup_skip_locked",
                    "startup",
                    "启动自动登录保留已登录状态并跳过锁定分组",
                    {"skipped_locked": skipped_locked, "kept_logged_in": kept_logged_in, "queued": len(startup_accounts)},
                )
            if startup_accounts:
                self.start_relogin_batch(startup_accounts)

    def _get_account_lock(self, email_addr: str) -> threading.Lock:
        key = email_addr.strip().lower()
        with self._account_locks_guard:
            lock = self._account_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._account_locks[key] = lock
            return lock

    def resolve_account_proxy(self, account: MailAccount) -> Optional[ProxyConfig]:
        with self.lock:
            proxy_id = account.proxy_id
            if not proxy_id:
                group_name = account.group_name or "未分组"
                proxy_id = self.settings.group_proxy_ids.get(group_name)
        if not proxy_id:
            return None
        try:
            return self.storage.get_proxy(int(proxy_id))
        except Exception:
            return None

    def clear_proxy_references(self, proxy_id: int) -> None:
        changed_accounts: list[MailAccount] = []
        settings_changed = False
        with self.lock:
            for account in self.accounts:
                if account.proxy_id == proxy_id:
                    account.proxy_id = None
                    changed_accounts.append(account)
            for group_name, pid in list(self.settings.group_proxy_ids.items()):
                if pid == proxy_id:
                    self.settings.group_proxy_ids.pop(group_name, None)
                    settings_changed = True
            if changed_accounts:
                self._save_accounts_batch(changed_accounts)
            if settings_changed:
                self.storage.save_settings(self.settings)

    def _start_workers(self) -> None:
        self.telegram_bot = TelegramBotWorker(self)
        for _ in range(max(1, config.login_workers)):
            threading.Thread(target=self.login_worker, daemon=True).start()
        for _ in range(max(1, config.receive_workers)):
            threading.Thread(target=self.receive_worker, args=(self.receive_q,), daemon=True).start()
        for _ in range(max(1, min(3, config.receive_workers))):
            threading.Thread(target=self.receive_worker, args=(self.manual_receive_q,), daemon=True).start()
        for _ in range(max(1, config.body_workers)):
            threading.Thread(target=self.body_worker, daemon=True).start()
        threading.Thread(target=self.scheduler_worker, daemon=True).start()
        self.telegram_bot.start()

    def subscribe_events(self) -> queue.Queue[dict]:
        subscriber: queue.Queue[dict] = queue.Queue(maxsize=64)
        with self._event_lock:
            self._event_subscribers.add(subscriber)
        return subscriber

    def unsubscribe_events(self, subscriber: queue.Queue[dict]) -> None:
        with self._event_lock:
            self._event_subscribers.discard(subscriber)

    def _emit_event(self, event_type: str, data: Optional[dict] = None) -> None:
        with self._event_lock:
            self.state_version += 1
            payload = {
                "type": event_type,
                "version": self.state_version,
                "data": data or {},
            }
            subscribers = list(self._event_subscribers)
        for subscriber in subscribers:
            try:
                subscriber.put_nowait(payload)
            except queue.Full:
                try:
                    subscriber.get_nowait()
                    subscriber.put_nowait(payload)
                except Exception:
                    pass

    def _persist_scheduler_state(self) -> None:
        self.storage.save_task_state(
            "scheduler",
            {
                "last_auto_receive_run_at": self.last_auto_receive_run_at,
                "last_token_refresh_run_at": self.last_token_refresh_run_at,
                "last_backup_run_at": self.last_backup_run_at,
                "last_mail_summary_sent_at": self.last_mail_summary_sent_at,
                "last_telegram_notification_cutoff_at": self.last_telegram_notification_cutoff_at,
                "pending_mail_batch_started_at": self.pending_mail_batch_started_at,
                "last_mail_event_at": self.last_mail_event_at,
                "last_group_auto_receive_at": self.last_group_auto_receive_at,
            },
        )

    def log_event(
        self,
        level: str,
        category: str,
        action: str,
        subject: str,
        message: str,
        detail: dict | str | None = None,
    ) -> None:
        try:
            self.storage.append_log(level, category, action, subject, message, detail)
        except Exception:
            pass

    def _normalize_group_name(self, group_name: str) -> str:
        name = group_name.strip() or "未分组"
        if name in {"全部", "星标", "标签"}:
            raise ValueError("该分组名称为保留名称")
        return name

    def _normalize_tag_name(self, tag_name: str) -> str:
        name = tag_name.strip()
        if not name:
            raise ValueError("标签名称不能为空")
        if name in {"全部", "星标", "分组", "标签", "未分组"}:
            raise ValueError("该标签名称为保留名称")
        return name

    def _now_shanghai(self) -> dt.datetime:
        return dt.datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)

    def _shanghai_from_timestamp(self, value: float) -> dt.datetime:
        return dt.datetime.fromtimestamp(value, ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)

    def _telegram_ready(self) -> bool:
        return (
            self.settings.telegram_enabled
            and bool(self.settings.telegram_bot_token.strip())
            and bool(self.settings.telegram_chat_id.strip())
        )

    def _send_telegram_message(
        self,
        text: str,
        *,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[dict] = None,
    ) -> None:
        if not self._telegram_ready():
            raise ValueError("Telegram 未配置完整")
        mode = parse_mode if parse_mode is not None else self.settings.telegram_parse_mode
        payload: dict[str, object] = {
            "chat_id": self.settings.telegram_chat_id.strip(),
            "text": text,
            "disable_web_page_preview": True,
        }
        if str(mode or "").upper() == "HTML":
            payload["parse_mode"] = "HTML"
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        try:
            telegram_api_call(self.settings.telegram_bot_token.strip(), "sendMessage", payload, timeout=20)
        except ValueError as exc:
            # If user wrote invalid HTML tags in custom template, retry as plain text so notification isn't lost
            if "can't parse entities" in str(exc).lower() and "parse_mode" in payload:
                payload.pop("parse_mode", None)
                telegram_api_call(self.settings.telegram_bot_token.strip(), "sendMessage", payload, timeout=20)
                return
            raise

    def get_telegram_template_meta(self) -> dict:
        return {
            "default_instant_template": DEFAULT_TELEGRAM_INSTANT_TEMPLATE,
            "default_summary_header_template": DEFAULT_TELEGRAM_SUMMARY_HEADER_TEMPLATE,
            "default_summary_item_template": DEFAULT_TELEGRAM_SUMMARY_ITEM_TEMPLATE,
            "variables": TELEGRAM_TEMPLATE_VARIABLES,
            "summary_variables": TELEGRAM_SUMMARY_VARIABLES,
            "button_options": TELEGRAM_BUTTON_OPTIONS,
        }

    def _format_tg_subject(self, raw_subject: str) -> str:
        with self.lock:
            enabled = bool(self.settings.telegram_translate_subject)
            provider = self.settings.translate_provider
            api_key = self.settings.translate_api_key
            model = self.settings.translate_model
            fallback_to_free = bool(self.settings.translate_fallback_to_free)
        return format_translated_subject(
            raw_subject,
            enabled=enabled,
            provider=provider,
            api_key=api_key,
            model=model,
            fallback_to_free=fallback_to_free,
        )

    def render_instant_mail_notification(
        self,
        account: MailAccount,
        item: MailItem,
        *,
        template_override: Optional[str] = None,
        parse_mode_override: Optional[str] = None,
    ) -> str:
        with self.lock:
            parse_mode = (
                parse_mode_override
                if parse_mode_override is not None
                else (self.settings.telegram_parse_mode or "HTML")
            )
            template = (
                template_override
                if template_override is not None
                else (self.settings.telegram_instant_template.strip() or DEFAULT_TELEGRAM_INSTANT_TEMPLATE)
            )
            group_name = account.group_name or "未分组"
            account_email = account.email
            folder = self._folder_display_name(item.folder)
            raw_subject = item.subject or "(无主题)"
            sender = item.from_text
            sender_email = self._extract_sender_email(item.from_text)
            date_text = item.date_text or format_shanghai_time(item.date_value)
            codes = [str(c.get("code", "")).strip() for c in (item.verification_codes or []) if isinstance(c, dict)]
            preview = item.body_text
            has_attachments = bool(item.has_attachments or item.attachments)
            note = account.note
            tags = list(account.tags)
        display_subject = self._format_tg_subject(raw_subject)
        ctx, raw_keys = build_mail_template_context(
            group_name=group_name,
            account_email=account_email,
            folder=folder,
            subject=display_subject,
            subject_raw=raw_subject,
            sender=sender,
            sender_email=sender_email,
            date_text=date_text,
            codes=codes,
            preview=preview,
            has_attachments=has_attachments,
            note=note,
            tags=tags,
            parse_mode=parse_mode,
        )
        return render_telegram_template(template, ctx, parse_mode=parse_mode, raw_keys=raw_keys)

    def render_sample_notification_text(
        self,
        *,
        template_override: Optional[str] = None,
        parse_mode_override: Optional[str] = None,
    ) -> str:
        parse_mode = (
            parse_mode_override
            if parse_mode_override is not None
            else (self.settings.telegram_parse_mode or "HTML")
        )
        template = (
            template_override
            if template_override is not None
            else (self.settings.telegram_instant_template.strip() or DEFAULT_TELEGRAM_INSTANT_TEMPLATE)
        )
        sample_raw_subject = "[Test] Your verification code is 482910"
        sample_display_subject = self._format_tg_subject(sample_raw_subject)
        ctx, raw_keys = build_mail_template_context(
            group_name="示例分组",
            account_email="demo@outlook.com",
            folder="收件箱",
            subject=sample_display_subject,
            subject_raw=sample_raw_subject,
            sender="EasyMail Bot <noreply@easymail.local>",
            sender_email="noreply@easymail.local",
            date_text=format_shanghai_time(self._now_shanghai()),
            codes=["482910"],
            preview="Hello! Your EasyMail verification code is 482910. Click buttons below to test interactive actions.",
            has_attachments=True,
            note="示例备注",
            tags=["VIP", "测试"],
            parse_mode=parse_mode,
        )
        return render_telegram_template(template, ctx, parse_mode=parse_mode, raw_keys=raw_keys)

    def send_test_telegram_notification(self) -> None:
        parse_mode = self.settings.telegram_parse_mode or "HTML"
        text = self.render_sample_notification_text()
        reply_markup = None
        if self.settings.telegram_interactive_enabled:
            buttons = normalize_telegram_buttons(self.settings.telegram_buttons)
            reply_markup = build_mail_inline_keyboard(
                "demo0001",
                enabled_buttons=buttons,
                expanded=False,
                is_starred=False,
                is_unread=True,
                has_attachments=True,
                is_test=True,
            )
        self._send_telegram_message(text, parse_mode=parse_mode, reply_markup=reply_markup)
        self.log_event("info", "notification", "telegram_test", "telegram", "发送 Telegram 测试通知")

    def _should_notify_account(self, account: MailAccount) -> bool:
        target_groups = normalize_telegram_mail_groups(self.settings.telegram_mail_groups)
        if not target_groups:
            return False
        account_group = account.group_name or "未分组"
        return "__all__" in target_groups or account_group in target_groups

    def _telegram_group_label(self) -> str:
        target_groups = normalize_telegram_mail_groups(self.settings.telegram_mail_groups)
        if not target_groups:
            return "未选择"
        if "__all__" in target_groups:
            return "全部邮箱"
        return "、".join(target_groups)

    def _extract_sender_email(self, from_text: str) -> str:
        text = from_text.strip()
        match = re.search(r"<([^<>\s@]+@[^<>\s@]+)>", text)
        if match:
            return match.group(1)
        match = re.search(r"[\w.!#$%&'*+/=?^_`{|}~-]+@[\w.-]+\.[A-Za-z]{2,}", text)
        return match.group(0) if match else "-"

    def _is_deleted_folder(self, folder_name: str) -> bool:
        return self._folder_display_name(folder_name) == "已删除"

    def _mail_notification_keys(self, item: MailItem) -> tuple[str, str]:
        sender = self._extract_sender_email(item.from_text).strip().lower()
        date_minute = item.date_value.strftime("%Y-%m-%d %H:%M")
        raw = f"{item.account_email.strip().lower()}|{item.subject.strip()}|{sender}|{date_minute}"
        fp_key = "fp:" + hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:32]
        return item.local_key, fp_key

    def _notify_new_mail_instant(self, payload: dict) -> None:
        local_key = str(payload.get("local_key", "") or "")
        parse_mode = self.settings.telegram_parse_mode or "HTML"
        text = ""
        reply_markup = None
        account = None
        item = None
        with self.lock:
            item = self.mail_items.get(local_key) if local_key else None
            account = self.find_account(item.account_email) if item else self.find_account(str(payload.get("email", "")))
            interactive = bool(self.settings.telegram_interactive_enabled)
            buttons = normalize_telegram_buttons(self.settings.telegram_buttons)
            if account and item and interactive and hasattr(self, "telegram_bot"):
                ref_id = self.telegram_bot.register_mail_ref(item.local_key)
                reply_markup = build_mail_inline_keyboard(
                    ref_id,
                    enabled_buttons=buttons,
                    expanded=False,
                    is_starred=item.is_starred,
                    is_unread=item.is_unread,
                    has_attachments=bool(item.has_attachments or item.attachments),
                )
        if account and item:
            text = self.render_instant_mail_notification(account, item)
        if not text:
            raw_subject = str(payload.get("subject") or "(无主题)")
            display_subject = self._format_tg_subject(raw_subject)
            ctx, raw_keys = build_mail_template_context(
                group_name=str(payload.get("group_name") or "未分组"),
                account_email=str(payload.get("email") or "-"),
                folder=str(payload.get("folder") or "收件箱"),
                subject=display_subject,
                subject_raw=raw_subject,
                sender=str(payload.get("sender") or payload.get("sender_email") or "-"),
                sender_email=str(payload.get("sender_email") or "-"),
                date_text=str(payload.get("date_text") or format_shanghai_time(self._now_shanghai())),
                codes=list(payload.get("codes") or []),
                preview=str(payload.get("preview") or ""),
                has_attachments=bool(payload.get("has_attachments", False)),
                note=str(payload.get("note") or ""),
                tags=list(payload.get("tags") or []),
                parse_mode=parse_mode,
            )
            template = self.settings.telegram_instant_template.strip() or DEFAULT_TELEGRAM_INSTANT_TEMPLATE
            text = render_telegram_template(template, ctx, parse_mode=parse_mode, raw_keys=raw_keys)
        self._send_telegram_message(text, parse_mode=parse_mode, reply_markup=reply_markup)

    def _dispatch_instant_notifications_async(self, payloads: list[dict]) -> None:
        if not payloads:
            return

        def runner() -> None:
            for item in payloads:
                try:
                    self._notify_new_mail_instant(item)
                except Exception as exc:
                    self.log_event(
                        "error",
                        "notification",
                        "telegram_instant_failed",
                        str(item.get("email", "")),
                        "新邮件 Telegram 通知失败",
                        {"error": str(exc)},
                    )

        threading.Thread(target=runner, daemon=True).start()

    def _queue_mail_notifications(self, account: MailAccount, items: list[MailItem]) -> list[dict]:
        if not self._telegram_ready():
            return []
        if self.settings.telegram_mail_mode == "off" or not self._should_notify_account(account):
            return []
        cutoff_dt = self._shanghai_from_timestamp(self.last_telegram_notification_cutoff_at)
        eligible_items: list[MailItem] = []
        new_dedup_keys: set[str] = set()
        for item in items:
            if self._is_deleted_folder(item.folder):
                continue
            if item.date_value <= cutoff_dt:
                continue
            local_key, fp_key = self._mail_notification_keys(item)
            if local_key in self.notified_keys or fp_key in self.notified_keys:
                continue
            if local_key in new_dedup_keys or fp_key in new_dedup_keys:
                continue
            new_dedup_keys.add(local_key)
            new_dedup_keys.add(fp_key)
            eligible_items.append(item)
        if not eligible_items:
            return []
        self.notified_keys.update(new_dedup_keys)
        self.storage.add_notified_keys(new_dedup_keys)
        if self.settings.telegram_mail_mode == "instant":
            return [
                {
                    "local_key": item.local_key,
                    "group_name": account.group_name or "未分组",
                    "email": account.email,
                    "folder": self._folder_display_name(item.folder),
                    "subject": item.subject,
                    "sender": item.from_text,
                    "sender_email": self._extract_sender_email(item.from_text),
                    "date_text": item.date_text or format_shanghai_time(item.date_value),
                    "codes": [str(c.get("code", "")).strip() for c in (item.verification_codes or []) if isinstance(c, dict)],
                    "preview": item.body_text,
                    "has_attachments": bool(item.has_attachments or item.attachments),
                    "note": account.note,
                    "tags": list(account.tags),
                }
                for item in eligible_items
            ]
        now_text = format_shanghai_time(self._now_shanghai())
        now = time.time()
        if not self.pending_mail_batch_started_at:
            self.pending_mail_batch_started_at = now
        self.last_mail_event_at = now
        existing_keys = {item["local_key"] for item in self.pending_mail_notifications}
        for item in eligible_items:
            if item.local_key in existing_keys:
                continue
            self.pending_mail_notifications.append(
                {
                    "local_key": item.local_key,
                    "group_name": account.group_name or "未分组",
                    "email": account.email,
                    "folder": self._folder_display_name(item.folder),
                    "subject": item.subject,
                    "sender": item.from_text,
                    "sender_email": self._extract_sender_email(item.from_text),
                    "date_text": item.date_text or format_shanghai_time(item.date_value),
                    "codes": [str(c.get("code", "")).strip() for c in (item.verification_codes or []) if isinstance(c, dict)],
                    "has_attachments": bool(item.has_attachments or item.attachments),
                    "note": account.note,
                    "tags": list(account.tags),
                    "received_at": now_text,
                }
            )
        self._persist_scheduler_state()
        return []

    def flush_mail_summary_notifications(self, force: bool = False) -> None:
        with self.lock:
            if not self._telegram_ready() or self.settings.telegram_mail_mode != "hourly":
                return
            if not self.pending_mail_notifications:
                return
            now = time.time()
            queue_busy = bool(self.receive_busy_email or self.queued_receive)
            summary_interval = max(5, int(self.settings.telegram_mail_summary_minutes or 60)) * 60
            if len(self.pending_mail_notifications) < 10:
                if queue_busy and not force:
                    return
                if not force:
                    elapsed = now - (self.pending_mail_batch_started_at or self.last_mail_event_at or now)
                    if elapsed < summary_interval:
                        return
            items = self.pending_mail_notifications[:10]
            self.pending_mail_notifications = self.pending_mail_notifications[10:]
            remaining_count = len(self.pending_mail_notifications)
            if self.pending_mail_notifications:
                self.pending_mail_batch_started_at = now
                self.last_mail_event_at = now
            else:
                self.pending_mail_batch_started_at = 0.0
                self.last_mail_event_at = 0.0
            self.last_mail_summary_sent_at = now
            parse_mode = self.settings.telegram_parse_mode or "HTML"
            header_tpl = self.settings.telegram_summary_header_template.strip() or DEFAULT_TELEGRAM_SUMMARY_HEADER_TEMPLATE
            item_tpl = self.settings.telegram_summary_item_template.strip() or DEFAULT_TELEGRAM_SUMMARY_ITEM_TEMPLATE
            self._persist_scheduler_state()

        rendered_items: list[str] = []
        for item in items:
            raw_subject = str(item.get("subject") or "(无主题)")
            display_subject = self._format_tg_subject(raw_subject)
            ctx, raw_keys = build_mail_template_context(
                group_name=str(item.get("group_name") or "未分组"),
                account_email=str(item.get("email") or "-"),
                folder=str(item.get("folder") or "收件箱"),
                subject=display_subject,
                subject_raw=raw_subject,
                sender=str(item.get("sender") or item.get("sender_email") or "-"),
                sender_email=str(item.get("sender_email") or "-"),
                date_text=str(item.get("date_text") or item.get("received_at") or "-"),
                codes=list(item.get("codes") or []),
                preview="",
                has_attachments=bool(item.get("has_attachments", False)),
                note=str(item.get("note") or ""),
                tags=list(item.get("tags") or []),
                parse_mode=parse_mode,
            )
            rendered_items.append(render_telegram_template(item_tpl, ctx, parse_mode=parse_mode, raw_keys=raw_keys))

        remaining_text = (
            f"… 其余 {remaining_count} 封将继续在下一条通知中发送" if remaining_count > 0 else ""
        )
        summary_text = render_telegram_template(
            header_tpl,
            {
                "count": str(len(items)),
                "groups": self._telegram_group_label(),
                "items": "\n".join(rendered_items),
                "remaining": remaining_text,
            },
            parse_mode=parse_mode,
            raw_keys={"items"},
        )
        try:
            self._send_telegram_message(summary_text, parse_mode=parse_mode)
            self.log_event("info", "notification", "telegram_summary", "telegram", "发送 Telegram 邮件汇总通知", {"count": len(items)})
        except Exception as exc:
            self.log_event("error", "notification", "telegram_summary_failed", "telegram", "发送 Telegram 邮件汇总通知失败", {"error": str(exc), "count": len(items)})
            with self.lock:
                self.pending_mail_notifications = items + self.pending_mail_notifications
                self.pending_mail_batch_started_at = self.pending_mail_batch_started_at or now
                self.last_mail_event_at = now
                self._persist_scheduler_state()
            return

    def _sort_groups(self, groups: list[GroupDefinition]) -> list[GroupDefinition]:
        return sorted(groups, key=lambda item: (-item.priority, item.name.lower()))

    def _group_is_locked(self, group_name: str) -> bool:
        normalized = self._normalize_group_name(group_name)
        return any(item.name == normalized and item.locked for item in self.settings.custom_groups)

    def _ensure_account_not_locked(self, account: MailAccount, action: str) -> None:
        if self._group_is_locked(account.group_name):
            raise ValueError(f"分组 {account.group_name} 已上锁，禁止{action}: {account.email}")

    def _ensure_accounts_not_locked(self, accounts: list[MailAccount], action: str) -> None:
        locked = [account.email for account in accounts if self._group_is_locked(account.group_name)]
        if locked:
            raise ValueError(f"包含已上锁分组邮箱，禁止{action}: {', '.join(locked[:10])}")

    def _sort_tags(self, tags: list[TagDefinition]) -> list[TagDefinition]:
        return sorted(tags, key=lambda item: (-item.priority, item.name.lower()))

    def summarize_error_text(self, raw_text: str) -> str:
        text = raw_text.strip()
        if not text:
            return ""
        parts: list[str] = []
        if "NoPrimarySmtpAddress" in text or "not connected" in text:
            parts.append("账号已认证，但当前邮箱不可连接")
        if "BasicAuthBlocked" in text:
            parts.append("基础认证已被微软禁用，请改用 OAuth2")
        if "invalid_grant" in text.lower() or "bad request" in text.lower():
            parts.append("刷新令牌可能已失效，需要重新授权")
        if "AADSTS70000" in text and "scope" in text.lower():
            parts.append("当前令牌未授予所请求的权限范围")
        if "AADSTS70011" in text:
            parts.append("请求的权限范围参数无效")
        if "缺少第4段令牌" in text:
            parts.append("缺少刷新令牌")
        if "缺少第3段ClientID" in text:
            parts.append("缺少 Client ID")
        if "AUTHENTICATE failed" in text and not parts:
            parts.append("IMAP 身份认证失败")
        if not parts:
            compact = re.sub(r"\s+", " ", text)
            return compact[:120] + ("..." if len(compact) > 120 else "")
        seen: list[str] = []
        for item in parts:
            if item not in seen:
                seen.append(item)
        return "；".join(seen)

    def _folder_display_name(self, folder_name: str) -> str:
        lowered = folder_name.lower()
        if lowered in {"inbox", "收件箱"}:
            return "收件箱"
        if lowered in {"junk", "junk email", "junk e-mail", "junkemail", "spam", "垃圾邮件"}:
            return "垃圾邮件"
        if lowered in {"deleted items", "deleteditems", "trash", "已删除"}:
            return "已删除"
        return folder_name

    def _raw_imap_folder_from_key(self, item: MailItem) -> str:
        parts = item.local_key.split("|", 2)
        if len(parts) == 3 and parts[0] == item.account_email:
            return parts[1]
        return item.folder

    def _deduplicate_account_mails(self, account: MailAccount) -> int:
        if len(account.mails) <= 1:
            return 0
        prefer_graph = account.auth_method == "Graph API"

        def source_rank(item: MailItem) -> int:
            if prefer_graph:
                return {"graph": 3, "imap_uid": 2, "imap": 1}.get(item.source, 0)
            return {"imap_uid": 3, "graph": 2, "imap": 1}.get(item.source, 0)

        def item_score(item: MailItem) -> tuple[int, int, int, int]:
            return (
                source_rank(item),
                1 if item.body_text else 0,
                1 if item.body_html else 0,
                1 if item.is_starred else 0,
            )

        best_by_fp: dict[tuple[str, str, str, str], MailItem] = {}
        removed = 0
        for item in account.mails:
            folder_norm = self._folder_display_name(item.folder)
            sender = self._extract_sender_email(item.from_text).strip().lower()
            subject = (item.subject or "").strip().lower()
            date_min = item.date_value.strftime("%Y-%m-%d %H:%M")
            fp = (folder_norm, subject, sender, date_min)
            existing = best_by_fp.get(fp)
            if existing is None:
                best_by_fp[fp] = item
                continue
            removed += 1
            if item_score(item) > item_score(existing):
                winner, loser = item, existing
                best_by_fp[fp] = winner
            else:
                winner, loser = existing, item
            if not winner.body_text and loser.body_text:
                winner.body_text = loser.body_text
            if not winner.body_html and loser.body_html:
                winner.body_html = loser.body_html
            if not winner.verification_codes and loser.verification_codes:
                winner.verification_codes = loser.verification_codes
            if not winner.attachments and loser.attachments:
                winner.attachments = loser.attachments
            if loser.has_attachments:
                winner.has_attachments = True
            if loser.is_starred:
                winner.is_starred = True
            if not loser.is_unread:
                winner.is_unread = False

        if removed:
            deduped = list(best_by_fp.values())
            deduped.sort(key=lambda m: m.date_value, reverse=True)
            account.mails = deduped
        return removed

    def _repair_mail_folder_cache(self, account: MailAccount) -> int:
        repaired = 0
        for item in account.mails:
            if item.source != "imap":
                continue
            raw_folder = self._raw_imap_folder_from_key(item)
            if not raw_folder or raw_folder == item.folder:
                continue
            display_folder = self._folder_display_name(raw_folder)
            if item.folder == display_folder:
                item.folder = raw_folder
                if raw_folder.upper() != "INBOX" and item.body_text:
                    item.body_text = ""
                repaired += 1
        return repaired

    def _save_accounts_state(self) -> None:
        self.storage.save_accounts(self.accounts)

    def _save_account(self, account: MailAccount) -> None:
        self.storage.upsert_account(account)

    def _save_accounts_batch(self, accounts: list[MailAccount]) -> None:
        if accounts:
            self.storage.upsert_accounts(accounts)

    def _repair_legacy_imported_accounts(self) -> int:
        repaired = 0
        for index, account in enumerate(self.accounts):
            if account.password or account.auth_code_or_client_id or account.token:
                continue
            if "@" not in account.email or not any(token in account.email for token in ("||", "---", "|", ",", ";", "\t")):
                continue
            parsed = parse_text_to_accounts(
                account.email,
                import_delimiters=self.settings.import_delimiters or DEFAULT_IMPORT_DELIMITERS.copy(),
                comment_prefix=self.settings.txt_comment_prefix,
                skip_first_line=False,
            )
            if not parsed:
                continue
            repaired_account = parsed[0]
            if repaired_account.email == account.email:
                continue
            duplicate = next(
                (
                    item
                    for item_index, item in enumerate(self.accounts)
                    if item_index != index and item.email.lower() == repaired_account.email.lower()
                ),
                None,
            )
            if duplicate is not None:
                continue
            repaired_account.group_name = account.group_name or "未分组"
            repaired_account.flag_color = account.flag_color
            repaired_account.tags = account.tags.copy()
            repaired_account.mails = account.mails
            repaired_account.status = "待登录"
            repaired_account.last_check = account.last_check
            repaired_account.unseen_count = account.unseen_count
            repaired_account.last_error = account.last_error
            repaired_account.auth_method = account.auth_method
            repaired_account.cached_access_token = ""
            repaired_account.cached_access_expire_at = 0.0
            repaired_account.cached_graph_access_token = ""
            repaired_account.cached_graph_access_expire_at = 0.0
            self.accounts[index] = repaired_account
            repaired += 1
        return repaired

    def find_account(self, email_addr: str) -> Optional[MailAccount]:
        for account in self.accounts:
            if account.email == email_addr:
                return account
        return None

    def rebuild_mail_pool(self) -> None:
        self.all_mails.clear()
        self.mail_items.clear()
        seen: set[str] = set()
        for account in self.accounts:
            for item in account.mails:
                if item.local_key in seen:
                    continue
                seen.add(item.local_key)
                self.all_mails.append(item)
                self.mail_items[item.local_key] = item
        self.all_mails.sort(key=lambda item: item.date_value, reverse=True)

    def reset_login_progress(self) -> None:
        self.login_total = len(self.login_busy_emails)
        self.login_done = 0
        self.login_busy_email = "、".join(sorted(self.login_busy_emails))

    def reset_receive_progress(self) -> None:
        self.receive_total = len(self.receive_busy_emails)
        self.receive_done = 0
        self.receive_busy_email = "、".join(sorted(self.receive_busy_emails))

    def _drain_queue(self, current_queue: queue.Queue) -> None:
        while True:
            try:
                current_queue.get_nowait()
            except queue.Empty:
                break

    def _clear_runtime_queues(self) -> None:
        for current_queue in (self.login_q, self.receive_q, self.manual_receive_q, self.body_q):
            self._drain_queue(current_queue)

    def _clear_receive_queue(self) -> None:
        self._drain_queue(self.receive_q)
        self._drain_queue(self.manual_receive_q)
        self.queued_receive = set(self.receive_busy_emails)

    def _clear_login_queue(self) -> None:
        self._drain_queue(self.login_q)
        self.queued_login = set(self.login_busy_emails)

    def _next_queue_sequence(self) -> int:
        self.queue_sequence += 1
        return self.queue_sequence

    def enqueue_login(self, account: MailAccount, priority: int = 50) -> None:
        if account.email in self.queued_login:
            return
        self.queued_login.add(account.email)
        self.login_total += 1
        self.login_q.put((priority, self._next_queue_sequence(), account))

    def enqueue_receive(self, account: MailAccount, priority: int = 50, incremental: bool = False) -> None:
        if account.email in self.queued_receive:
            return
        self.queued_receive.add(account.email)
        self.receive_total += 1
        target_q = self.manual_receive_q if priority <= 20 else self.receive_q
        target_q.put((priority, self._next_queue_sequence(), account, incremental))

    def enqueue_body(self, account: MailAccount, item: MailItem) -> BodyTask:
        if item.local_key in self.queued_body:
            return self.body_tasks.setdefault(
                item.local_key, BodyTask(state="queued", status="等待下载正文")
            )
        self.queued_body.add(item.local_key)
        task = BodyTask(state="queued", status="等待下载正文")
        self.body_tasks[item.local_key] = task
        self.body_q.put((account, item))
        return task

    def _queue_progress(self) -> dict:
        total = self.login_total + self.receive_total
        done = self.login_done + self.receive_done
        percent = int((done / total) * 100) if total else 0
        return {
            "login_total": self.login_total,
            "login_done": self.login_done,
            "receive_total": self.receive_total,
            "receive_done": self.receive_done,
            "login_busy_email": self.login_busy_email,
            "receive_busy_email": self.receive_busy_email,
            "pending_login_emails": sorted(
                email for email in self.queued_login if email != self.login_busy_email
            ),
            "pending_receive_emails": sorted(
                email for email in self.queued_receive if email not in self.receive_busy_emails
            ),
            "pending_body_keys": sorted(self.queued_body),
            "percent": percent,
        }

    def queue_details(self) -> dict:
        with self.lock:
            return self._queue_progress()

    def overview(self) -> dict:
        return {
            "total_accounts": len(self.accounts),
            "success_accounts": sum(1 for item in self.accounts if item.status == "登录成功"),
            "failed_accounts": sum(
                1 for item in self.accounts if item.status in {"登录失败", "收信失败"}
            ),
            "processing_accounts": sum(
                1 for item in self.accounts if item.status in {"登录中", "收信中"}
            ),
            "cached_mails": len(self.all_mails),
            "unread_mails": sum(1 for item in self.all_mails if item.is_unread),
            "queue": self._queue_progress(),
        }

    def serialize_account(self, account: MailAccount, index: int) -> dict:
        return {
            "index": index,
            "email": account.email,
            "group_name": account.group_name or "未分组",
            "tags": account.tags,
            "note": account.note,
            "status": account.status,
            "last_check": account.last_check,
            "unseen_count": account.unseen_count,
            "last_error": account.last_error,
            "last_error_summary": self.summarize_error_text(account.last_error),
            "auth_method": account.auth_method,
            "flag_color": account.flag_color,
            "mail_count": len(account.mails),
            "last_token_refresh_at": account.last_token_refresh_at,
            "last_token_success_at": account.last_token_success_at,
            "last_token_rotated_at": account.last_token_rotated_at,
            "token_expires_at": account.token_expires_at,
            "can_send_graph": _is_outlook_graph_candidate(account),
            "proxy_id": account.proxy_id,
        }

    def serialize_mail(self, item: MailItem, *, include_body: bool = True) -> dict:
        preview = ""
        if item.body_text:
            preview = re.sub(r"\s+", " ", item.body_text).strip()[:240]
        return {
            "account_email": item.account_email,
            "folder": self._folder_display_name(item.folder),
            "local_key": item.local_key,
            "source": item.source,
            "subject": item.subject,
            "from_text": item.from_text,
            "date_text": item.date_text,
            "date_value": item.date_value.isoformat(),
            "is_unread": item.is_unread,
            "is_starred": item.is_starred,
            "has_body": bool(item.body_text),
            "body_preview": preview,
            "body_text": item.body_text if include_body else "",
            "body_html": item.body_html if include_body else "",
            "verification_codes": item.verification_codes,
            "has_attachments": bool(item.has_attachments or bool(item.attachments)),
            "attachments": item.attachments if include_body else [],
        }

    def refresh_verification_codes(self, item: MailItem) -> bool:
        codes = extract_verification_codes(
            subject=item.subject,
            from_text=item.from_text,
            body_text=item.body_text,
        )
        if codes != item.verification_codes:
            item.verification_codes = codes
            return True
        return False

    def looks_like_verification_mail(self, item: MailItem) -> bool:
        if item.verification_codes:
            return True
        text = "\n".join([item.subject or "", item.from_text or ""])
        return bool(self.VERIFICATION_MAIL_PATTERN.search(text))

    def ensure_body_download(self, local_key: str) -> dict:
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            task = self.body_tasks.get(local_key)
            if item.body_text:
                size = len(item.body_text.encode("utf-8", errors="ignore"))
                task = self.body_tasks[local_key] = BodyTask(
                    state="done",
                    downloaded=size,
                    total=size,
                    status="正文已缓存",
                    size=size,
                )
            elif not task or task.state not in {"queued", "downloading"}:
                account = self.find_account(item.account_email)
                if account:
                    task = self.enqueue_body(account, item)
            return {"mail": self.serialize_mail(item), "body_task": asdict(task or BodyTask())}

    def ensure_code_candidate_bodies(self, account_email: str = "", limit: int = 20) -> dict:
        with self.lock:
            normalized = account_email.strip().lower()
            candidates = [
                item for item in self.all_mails
                if (not normalized or item.account_email.lower() == normalized)
                and self.looks_like_verification_mail(item)
            ][:max(1, min(50, limit))]
            queued = 0
            pending: list[str] = []
            for item in candidates:
                if item.body_text:
                    continue
                task = self.body_tasks.get(item.local_key)
                if task and task.state in {"queued", "downloading"}:
                    pending.append(item.local_key)
                    continue
                account = self.find_account(item.account_email)
                if not account:
                    continue
                self.enqueue_body(account, item)
                queued += 1
                pending.append(item.local_key)
            return {
                "checked": len(candidates),
                "queued": queued,
                "pending_body_keys": pending,
            }

    def dashboard_state(self, *, include_mails: bool = True) -> dict:
        with self.lock:
            return {
                "overview": self.overview(),
                "accounts": [
                    self.serialize_account(account, idx)
                    for idx, account in enumerate(self.accounts, start=1)
                ],
                "mails": [self.serialize_mail(item, include_body=False) for item in self.all_mails] if include_mails else [],
                "settings": settings_to_admin_dict(self.settings),
            }

    def list_mails_paginated(
        self,
        *,
        account_email: str = "",
        group_name: str = "",
        tag_name: str = "",
        folder: str = "",
        keyword: str = "",
        only_unread: Optional[bool] = None,
        only_starred: Optional[bool] = None,
        has_code: Optional[bool] = None,
        allowed_emails: Optional[set[str]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        with self.lock:
            account_map = {item.email: item for item in self.accounts}
            mails = self.all_mails.copy()
            if allowed_emails is not None:
                mails = [item for item in mails if item.account_email in allowed_emails]
            if account_email:
                target_lower = account_email.strip().lower()
                mails = [item for item in mails if item.account_email.lower() == target_lower]
            if group_name and group_name not in {"全部", "__all__"}:
                mails = [
                    item for item in mails
                    if account_map.get(item.account_email)
                    and (account_map[item.account_email].group_name or "未分组") == group_name
                ]
            if tag_name:
                mails = [
                    item for item in mails
                    if account_map.get(item.account_email) and tag_name in account_map[item.account_email].tags
                ]
            if folder:
                mails = [
                    item for item in mails
                    if self._folder_display_name(item.folder) == folder or item.folder == folder
                ]
            if only_unread is not None:
                mails = [item for item in mails if item.is_unread is only_unread]
            if only_starred is not None:
                mails = [item for item in mails if item.is_starred is only_starred]
            if has_code is not None:
                mails = [item for item in mails if bool(item.verification_codes) is has_code]
            if keyword:
                q = keyword.strip().lower()
                mails = [
                    item for item in mails
                    if q in (item.subject or "").lower()
                    or q in (item.from_text or "").lower()
                    or q in (item.account_email or "").lower()
                    or q in (item.body_text or "").lower()
                    or any(q in str(c.get("code", "")).lower() for c in (item.verification_codes or []))
                ]
            total = len(mails)
            safe_page = max(1, int(page))
            safe_size = max(1, min(200, int(page_size)))
            start = (safe_page - 1) * safe_size
            sliced = mails[start : start + safe_size]
            return {
                "items": [self.serialize_mail(item, include_body=False) for item in sliced],
                "total": total,
                "page": safe_page,
                "page_size": safe_size,
                "total_pages": max(1, (total + safe_size - 1) // safe_size),
            }

    def start_receive_batch(
        self,
        targets: list[Optional[MailAccount]],
        *,
        priority: int = 50,
        interrupt_pending: bool = False,
        incremental: bool = False,
        reset_progress: bool = True,
    ) -> int:
        with self.lock:
            items = [item for item in targets if item]
            if interrupt_pending:
                self._clear_receive_queue()
            if reset_progress:
                self.reset_receive_progress()
            queued_before = len(self.queued_receive)
            for account in items:
                self.enqueue_receive(account, priority=priority, incremental=incremental)
            return max(len(items), len(self.queued_receive) - queued_before) if not reset_progress else len(items)

    def start_relogin_batch(
        self,
        targets: list[Optional[MailAccount]],
        *,
        priority: int = 50,
        interrupt_pending: bool = False,
    ) -> int:
        with self.lock:
            items = [item for item in targets if item]
            self._ensure_accounts_not_locked(items, "重新登录")
            if interrupt_pending:
                self._clear_login_queue()
            self.reset_login_progress()
            for account in items:
                self.enqueue_login(account, priority=priority)
            return len(items)

    def delete_accounts(self, emails: set[str]) -> int:
        with self.lock:
            if not emails:
                return 0
            targets = [account for account in self.accounts if account.email in emails]
            if not targets:
                return 0
            self._ensure_accounts_not_locked(targets, "删除")
            target_emails = {account.email for account in targets}
            removed_read_keys: list[str] = []
            for email_addr in target_emails:
                self.storage.remove_mail_cache(email_addr)
                prefix = f"{email_addr}|"
                removed_for_acc = [item for item in self.local_read_keys if item.startswith(prefix)]
                removed_read_keys.extend(removed_for_acc)
                self.local_read_keys = {
                    item for item in self.local_read_keys if not item.startswith(prefix)
                }
                self.body_tasks = {
                    key: value
                    for key, value in self.body_tasks.items()
                    if not key.startswith(prefix)
                }
                self.queued_login.discard(email_addr)
                self.queued_receive.discard(email_addr)
                self.queued_body = {
                    key for key in self.queued_body if not key.startswith(prefix)
                }
            self.accounts = [item for item in self.accounts if item.email not in target_emails]
            if removed_read_keys:
                self.storage.remove_read_keys(removed_read_keys)
            self.storage.delete_accounts_by_emails(target_emails)
            self.rebuild_mail_pool()
            return len(target_emails)

    def set_flag(self, email_addr: str, color: str) -> None:
        with self.lock:
            account = self.find_account(email_addr)
            if not account:
                raise ValueError("邮箱不存在")
            account.flag_color = color
            self._save_account(account)

    def batch_set_flag(self, emails: list[str], color: str) -> int:
        changed_accounts: list[MailAccount] = []
        with self.lock:
            for email_addr in emails:
                account = self.find_account(email_addr)
                if not account:
                    continue
                account.flag_color = color
                changed_accounts.append(account)
            if changed_accounts:
                self._save_accounts_batch(changed_accounts)
        return len(changed_accounts)

    def create_group(self, group_name: str, color: str = "#D6EAF8", priority: int = 100, locked: bool = False) -> list[dict]:
        with self.lock:
            normalized = self._normalize_group_name(group_name)
            if normalized == "未分组":
                return settings_to_dict(self.settings)["custom_groups"]
            if any(item.name == normalized for item in self.settings.custom_groups):
                raise ValueError("分组已存在")
            self.settings.custom_groups.append(
                GroupDefinition(
                    name=normalized,
                    color=color.strip() or "#D6EAF8",
                    priority=max(1, min(999, int(priority or 100))),
                    locked=bool(locked),
                )
            )
            self.settings.custom_groups = self._sort_groups(self.settings.custom_groups)
            self.storage.save_settings(self.settings)
            self.log_event("info", "group", "create", normalized, "创建分组", {"color": color, "priority": priority, "locked": bool(locked)})
            return settings_to_dict(self.settings)["custom_groups"]

    def update_group(self, original_name: str, new_name: str, color: str, priority: int, locked: bool = False) -> list[dict]:
        with self.lock:
            if original_name == "未分组":
                raise ValueError("未分组不能直接修改")
            target = next((item for item in self.settings.custom_groups if item.name == original_name), None)
            if not target:
                raise ValueError("分组不存在")
            normalized = self._normalize_group_name(new_name)
            if normalized != original_name and any(item.name == normalized for item in self.settings.custom_groups):
                raise ValueError("目标分组已存在")
            touched: list[MailAccount] = []
            for account in self.accounts:
                if account.group_name == original_name:
                    account.group_name = normalized
                    touched.append(account)
            target.name = normalized
            target.color = color.strip() or "#D6EAF8"
            target.priority = max(1, min(999, int(priority or 100)))
            target.locked = bool(locked)
            if original_name != normalized:
                if original_name in self.settings.auto_receive_group_intervals:
                    self.settings.auto_receive_group_intervals[normalized] = self.settings.auto_receive_group_intervals.pop(original_name)
                if original_name in self.settings.group_proxy_ids:
                    self.settings.group_proxy_ids[normalized] = self.settings.group_proxy_ids.pop(original_name)
                if original_name in self.last_group_auto_receive_at:
                    self.last_group_auto_receive_at[normalized] = self.last_group_auto_receive_at.pop(original_name)
                    self._persist_scheduler_state()
            self.settings.custom_groups = self._sort_groups(self.settings.custom_groups)
            if touched:
                self._save_accounts_batch(touched)
            self.storage.save_settings(self.settings)
            self.log_event("info", "group", "update", normalized, "更新分组", {"original_name": original_name, "color": color, "priority": priority, "locked": bool(locked)})
            return settings_to_dict(self.settings)["custom_groups"]

    def delete_group(self, group_name: str) -> list[dict]:
        with self.lock:
            if group_name == "未分组":
                raise ValueError("未分组不能删除")
            original_count = len(self.settings.custom_groups)
            self.settings.custom_groups = [
                item for item in self.settings.custom_groups if item.name != group_name
            ]
            if len(self.settings.custom_groups) == original_count:
                raise ValueError("分组不存在")
            touched: list[MailAccount] = []
            for account in self.accounts:
                if account.group_name == group_name:
                    account.group_name = "未分组"
                    touched.append(account)
            self.settings.auto_receive_group_intervals.pop(group_name, None)
            self.settings.group_proxy_ids.pop(group_name, None)
            if group_name in self.last_group_auto_receive_at:
                self.last_group_auto_receive_at.pop(group_name, None)
                self._persist_scheduler_state()
            self.settings.custom_groups = self._sort_groups(self.settings.custom_groups)
            if touched:
                self._save_accounts_batch(touched)
            self.storage.save_settings(self.settings)
            self.log_event("warn", "group", "delete", group_name, "删除分组", {"moved_to": "未分组"})
            return settings_to_dict(self.settings)["custom_groups"]

    def assign_group(self, email_addr: str, group_name: str) -> None:
        with self.lock:
            account = self.find_account(email_addr)
            if not account:
                raise ValueError("邮箱不存在")
            self._ensure_account_not_locked(account, "转移分组")
            normalized = self._normalize_group_name(group_name)
            if normalized != "未分组" and not any(
                item.name == normalized for item in self.settings.custom_groups
            ):
                raise ValueError("分组不存在，请先创建")
            account.group_name = normalized
            self._save_account(account)
            self.log_event("info", "account", "assign_group", email_addr, "修改邮箱分组", {"group_name": normalized})

    def batch_assign_group(self, emails: list[str], group_name: str) -> int:
        with self.lock:
            normalized = self._normalize_group_name(group_name)
            if normalized != "未分组" and not any(
                item.name == normalized for item in self.settings.custom_groups
            ):
                raise ValueError("分组不存在，请先创建")
            targets: list[MailAccount] = []
            seen: set[str] = set()
            for email_addr in emails:
                if email_addr in seen:
                    continue
                account = self.find_account(email_addr)
                if not account:
                    continue
                seen.add(email_addr)
                targets.append(account)
            self._ensure_accounts_not_locked(targets, "转移分组")
            for account in targets:
                account.group_name = normalized
            if targets:
                self._save_accounts_batch(targets)
                self.log_event(
                    "info",
                    "account",
                    "batch_assign_group",
                    normalized,
                    "批量修改邮箱分组",
                    {"emails": [item.email for item in targets]},
                )
            return len(targets)

    def create_tag(self, tag_name: str, color: str = "#BFDBFE", priority: int = 100) -> list[dict]:
        with self.lock:
            normalized = self._normalize_tag_name(tag_name)
            if any(item.name == normalized for item in self.settings.custom_tags):
                raise ValueError("标签已存在")
            self.settings.custom_tags.append(
                TagDefinition(
                    name=normalized,
                    color=color.strip() or "#BFDBFE",
                    priority=max(1, min(999, int(priority or 100))),
                )
            )
            self.settings.custom_tags = self._sort_tags(self.settings.custom_tags)
            self.storage.save_settings(self.settings)
            self.log_event("info", "tag", "create", normalized, "创建标签", {"color": color, "priority": priority})
            return settings_to_dict(self.settings)["custom_tags"]

    def update_tag(self, original_name: str, new_name: str, color: str, priority: int) -> list[dict]:
        with self.lock:
            target = next((item for item in self.settings.custom_tags if item.name == original_name), None)
            if not target:
                raise ValueError("标签不存在")
            normalized = self._normalize_tag_name(new_name)
            if normalized != original_name and any(item.name == normalized for item in self.settings.custom_tags):
                raise ValueError("目标标签已存在")
            touched: list[MailAccount] = []
            for account in self.accounts:
                if original_name in account.tags:
                    account.tags = [normalized if item == original_name else item for item in account.tags]
                    touched.append(account)
            target.name = normalized
            target.color = color.strip() or "#BFDBFE"
            target.priority = max(1, min(999, int(priority or 100)))
            self.settings.custom_tags = self._sort_tags(self.settings.custom_tags)
            if touched:
                self._save_accounts_batch(touched)
            self.storage.save_settings(self.settings)
            self.log_event("info", "tag", "update", normalized, "更新标签", {"original_name": original_name, "color": color, "priority": priority})
            return settings_to_dict(self.settings)["custom_tags"]

    def delete_tag(self, tag_name: str) -> list[dict]:
        with self.lock:
            original_count = len(self.settings.custom_tags)
            self.settings.custom_tags = [
                item for item in self.settings.custom_tags if item.name != tag_name
            ]
            if len(self.settings.custom_tags) == original_count:
                raise ValueError("标签不存在")
            touched: list[MailAccount] = []
            for account in self.accounts:
                if tag_name in account.tags:
                    account.tags = [item for item in account.tags if item != tag_name]
                    touched.append(account)
            self.settings.custom_tags = self._sort_tags(self.settings.custom_tags)
            if touched:
                self._save_accounts_batch(touched)
            self.storage.save_settings(self.settings)
            self.log_event("warn", "tag", "delete", tag_name, "删除标签")
            return settings_to_dict(self.settings)["custom_tags"]

    def set_account_tags(self, email_addr: str, tags: list[str]) -> list[str]:
        with self.lock:
            account = self.find_account(email_addr)
            if not account:
                raise ValueError("邮箱不存在")
            valid_names = {item.name for item in self.settings.custom_tags}
            cleaned: list[str] = []
            for item in tags:
                name = str(item).strip()
                if not name:
                    continue
                if name not in valid_names:
                    raise ValueError(f"标签不存在: {name}")
                if name not in cleaned:
                    cleaned.append(name)
            account.tags = cleaned
            self._save_account(account)
            self.log_event("info", "account", "set_tags", email_addr, "设置邮箱标签", {"tags": cleaned})
            return account.tags

    def patch_account_tags(self, email_addr: str, tags: list[str], mode: str = "add") -> list[str]:
        with self.lock:
            account = self.find_account(email_addr)
            if not account:
                raise ValueError("邮箱不存在")
            valid_names = {item.name for item in self.settings.custom_tags}
            cleaned = []
            for item in tags:
                name = str(item).strip()
                if not name:
                    continue
                if name not in valid_names:
                    raise ValueError(f"标签不存在: {name}")
                if name not in cleaned:
                    cleaned.append(name)
            current = list(account.tags)
            if mode == "remove":
                account.tags = [item for item in current if item not in set(cleaned)]
            elif mode == "replace":
                account.tags = cleaned
            else:
                for item in cleaned:
                    if item not in current:
                        current.append(item)
                account.tags = current
            self._save_account(account)
            self.log_event("info", "account", "patch_tags", email_addr, "更新邮箱标签", {"mode": mode, "tags": cleaned})
            return account.tags

    def batch_patch_account_tags(self, emails: list[str], tags: list[str], mode: str = "add") -> int:
        changed = 0
        with self.lock:
            valid_names = {item.name for item in self.settings.custom_tags}
            cleaned = []
            for item in tags:
                name = str(item).strip()
                if not name:
                    continue
                if name not in valid_names:
                    raise ValueError(f"标签不存在: {name}")
                if name not in cleaned:
                    cleaned.append(name)
            touched: list[MailAccount] = []
            for email_addr in emails:
                account = self.find_account(email_addr)
                if not account:
                    continue
                current = list(account.tags)
                if mode == "remove":
                    account.tags = [item for item in current if item not in set(cleaned)]
                elif mode == "replace":
                    account.tags = cleaned.copy()
                else:
                    for item in cleaned:
                        if item not in current:
                            current.append(item)
                    account.tags = current
                touched.append(account)
                changed += 1
            if touched:
                self._save_accounts_batch(touched)
                self.log_event("info", "account", "batch_patch_tags", "batch", "批量更新邮箱标签", {"mode": mode, "emails": emails, "tags": cleaned})
        return changed

    def toggle_mail_star(self, local_key: str, is_starred: Optional[bool] = None) -> bool:
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            item.is_starred = (not item.is_starred) if is_starred is None else bool(is_starred)
            account = self.find_account(item.account_email)
            if account:
                self.storage.upsert_mail_item(account.email, item)
            self.log_event("info", "mail", "star", item.local_key, "更新邮件星标", {"is_starred": item.is_starred})
            return item.is_starred

    def get_account_detail(self, email_addr: str) -> dict:
        with self.lock:
            account = self.find_account(email_addr)
            if not account:
                raise ValueError("邮箱不存在")
            return {
                "email": account.email,
                "password": account.password,
                "auth_code_or_client_id": account.auth_code_or_client_id,
                "token": account.token,
                "imap_host": account.imap_host,
                "imap_port": account.imap_port,
                "group_name": account.group_name,
                "flag_color": account.flag_color,
                "tags": account.tags,
                "note": account.note,
                "proxy_id": account.proxy_id,
            }

    def update_account(self, original_email: str, payload: dict) -> dict:
        with self.lock:
            account = self.find_account(original_email)
            if not account:
                raise ValueError("邮箱不存在")
            new_email = str(payload.get("email", account.email)).strip()
            if "@" not in new_email:
                raise ValueError("邮箱格式无效")
            if new_email != original_email and self.find_account(new_email):
                raise ValueError("该邮箱已存在")
            next_group = self._normalize_group_name(
                str(payload.get("group_name", account.group_name))
            )
            if next_group != "未分组" and not any(
                item.name == next_group for item in self.settings.custom_groups
            ):
                raise ValueError("分组不存在，请先创建")
            if next_group != account.group_name:
                self._ensure_account_not_locked(account, "转移分组")
            email_changed = new_email != original_email
            account.email = new_email
            account.password = str(payload.get("password", account.password))
            account.auth_code_or_client_id = str(
                payload.get("auth_code_or_client_id", account.auth_code_or_client_id)
            )
            account.token = str(payload.get("token", account.token))
            account.imap_host = str(payload.get("imap_host", account.imap_host))
            account.imap_port = int(payload.get("imap_port", account.imap_port) or account.imap_port)
            account.group_name = next_group
            account.flag_color = str(payload.get("flag_color", account.flag_color))
            account.note = str(payload.get("note", account.note) or "").strip()
            if "proxy_id" in payload:
                raw_pid = payload.get("proxy_id")
                if raw_pid in (None, "", 0, "0"):
                    account.proxy_id = None
                else:
                    pid_int = int(raw_pid)
                    if not self.storage.get_proxy(pid_int):
                        raise ValueError("所选代理不存在")
                    account.proxy_id = pid_int
            valid_names = {item.name for item in self.settings.custom_tags}
            tags_payload = payload.get("tags", account.tags)
            cleaned_tags: list[str] = []
            if not isinstance(tags_payload, list):
                raise ValueError("标签格式无效")
            for item in tags_payload:
                name = str(item).strip()
                if not name:
                    continue
                if name not in valid_names:
                    raise ValueError(f"标签不存在: {name}")
                if name not in cleaned_tags:
                    cleaned_tags.append(name)
            account.tags = cleaned_tags
            account.status = "待登录"
            account.last_error = ""
            account.cached_access_token = ""
            account.cached_access_expire_at = 0.0
            account.cached_graph_access_token = ""
            account.cached_graph_access_expire_at = 0.0
            if email_changed:
                old_prefix = f"{original_email}|"
                new_prefix = f"{new_email}|"
                for mail in account.mails:
                    mail.account_email = new_email
                    if mail.local_key.startswith(old_prefix):
                        mail.local_key = new_prefix + mail.local_key[len(old_prefix):]
                self.local_read_keys = {
                    (new_prefix + key[len(old_prefix):]) if key.startswith(old_prefix) else key
                    for key in self.local_read_keys
                }
                self.body_tasks = {
                    ((new_prefix + key[len(old_prefix):]) if key.startswith(old_prefix) else key): value
                    for key, value in self.body_tasks.items()
                }
                self.storage.remove_mail_cache(original_email)
                self.storage.save_mail_cache(account)
                self.storage.save_read_state(self.local_read_keys)
                self.storage.rename_account(original_email, account)
            else:
                self._save_account(account)
            self.rebuild_mail_pool()
            self.log_event("info", "account", "update", new_email, "编辑账号", {"original_email": original_email})
            return self.serialize_account(account, self.accounts.index(account) + 1)

    def _decode_text_content(self, file_bytes: bytes) -> str:
        for encoding in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
            try:
                return file_bytes.decode(encoding)
            except UnicodeDecodeError:
                continue
        return file_bytes.decode("utf-8", errors="ignore")

    def import_accounts(self, file_bytes: bytes, group_name: str = "") -> dict:
        with self.lock:
            target_group = self._normalize_group_name(group_name) if group_name else ""
            if target_group and target_group != "未分组" and not any(
                item.name == target_group for item in self.settings.custom_groups
            ):
                raise ValueError("分组不存在，请先创建")
            content = self._decode_text_content(file_bytes)
            new_items = parse_text_to_accounts(
                content,
                import_delimiters=self.settings.import_delimiters,
                comment_prefix=self.settings.txt_comment_prefix,
                skip_first_line=self.settings.txt_skip_first_line,
            )
            if not new_items:
                raise ValueError("未识别到有效账号行，请检查分隔符或文本格式")

            old_map = {item.email.lower(): item for item in self.accounts}
            imported_seen: set[str] = set()
            dedup: list[MailAccount] = []
            for item in reversed(new_items):
                key = item.email.lower()
                if key not in imported_seen:
                    imported_seen.add(key)
                    dedup.append(item)
            dedup.reverse()

            old_indices = {item.email.lower(): index for index, item in enumerate(self.accounts)}
            merged = self.accounts.copy()
            need_login: list[MailAccount] = []
            for item in dedup:
                key = item.email.lower()
                old = old_map.get(key)
                if old:
                    same = (
                        old.password == item.password
                        and old.auth_code_or_client_id == item.auth_code_or_client_id
                        and old.token == item.token
                        and old.imap_host == item.imap_host
                        and old.imap_port == item.imap_port
                    )
                    if same:
                        if target_group and target_group != old.group_name:
                            self._ensure_account_not_locked(old, "转移分组")
                            old.group_name = target_group
                        if old.status != "登录成功":
                            need_login.append(old)
                        continue
                    if target_group and target_group != old.group_name:
                        self._ensure_account_not_locked(old, "转移分组")
                    item.group_name = target_group or old.group_name
                    item.flag_color = old.flag_color
                    item.tags = old.tags
                    item.mails = old.mails
                    merged[old_indices[key]] = item
                    need_login.append(item)
                    continue
                if target_group:
                    item.group_name = target_group
                merged.append(item)
                need_login.append(item)

            self.accounts = merged
            self._save_accounts_state()
            self.rebuild_mail_pool()
            self.reset_login_progress()
            self.reset_receive_progress()
            for account in need_login:
                self.enqueue_login(account, priority=60)
            self.log_event("info", "account", "import", "batch", "批量导入邮箱", {"imported": len(new_items), "changed": len(need_login)})
            return {"imported": len(new_items), "changed": len(need_login)}

    def send_manual_notification(self, title: str, content: str) -> None:
        if not self._telegram_ready():
            raise ValueError("Telegram Bot 未配置或未启用")
        text = "\n".join(
            [
                "EasyMail 通知",
                "====================",
                f"📣 {title.strip() or '手动通知'}",
                content.strip(),
            ]
        ).strip()
        self._send_telegram_message(text)
        self.log_event("info", "notification", "manual_send", "telegram", "API 手动发送通知", {"title": title})

    def _resolve_backup_dir(self, directory_setting: str) -> Path:
        raw_value = (directory_setting or "backups").strip() or "backups"
        base_root = self.storage.base_dir.resolve()
        candidate = Path(raw_value)
        if not candidate.is_absolute():
            candidate = base_root / candidate
        resolved = candidate.resolve()
        if not resolved.is_relative_to(base_root):
            raise ValueError("备份目录必须位于数据目录内，禁止使用越界路径")
        return resolved

    def update_settings(self, payload: dict) -> dict:
        with self.lock:
            old_telegram_signature = (
                self.settings.telegram_enabled,
                self.settings.telegram_bot_token,
                self.settings.telegram_chat_id,
                self.settings.telegram_mail_mode,
                tuple(normalize_telegram_mail_groups(self.settings.telegram_mail_groups)),
            )
            self.settings.auto_receive_interval = int(
                payload.get("auto_receive_interval", self.settings.auto_receive_interval) or 120
            )
            self.settings.import_delimiters = normalize_import_delimiters(
                payload.get("import_delimiters", self.settings.import_delimiters)
            )
            self.settings.txt_comment_prefix = str(
                payload.get("txt_comment_prefix", self.settings.txt_comment_prefix)
            )
            self.settings.txt_skip_first_line = bool(
                payload.get("txt_skip_first_line", self.settings.txt_skip_first_line)
            )
            self.settings.startup_auto_login = bool(
                payload.get("startup_auto_login", self.settings.startup_auto_login)
            )
            self.settings.mail_list_limit = int(
                payload.get("mail_list_limit", self.settings.mail_list_limit) or 0
            )
            self.settings.mark_read_on_open = bool(
                payload.get("mark_read_on_open", self.settings.mark_read_on_open)
            )
            self.settings.auto_receive_enabled = bool(
                payload.get("auto_receive_enabled", self.settings.auto_receive_enabled)
            )
            raw_default_interval = payload.get(
                "auto_receive_interval_minutes",
                self.settings.auto_receive_interval_minutes,
            )
            default_interval = int(raw_default_interval if raw_default_interval is not None else 30)
            self.settings.auto_receive_interval_minutes = 0 if default_interval <= 0 else max(30, min(10080, default_interval))
            if "auto_receive_group_intervals" in payload:
                self.settings.auto_receive_group_intervals = normalize_group_receive_intervals(
                    payload.get("auto_receive_group_intervals")
                )
            self.settings.auto_receive_pause_failed = bool(
                payload.get("auto_receive_pause_failed", self.settings.auto_receive_pause_failed)
            )
            self.settings.auto_receive_incremental = bool(
                payload.get("auto_receive_incremental", self.settings.auto_receive_incremental)
            )
            self.settings.token_refresh_enabled = bool(
                payload.get("token_refresh_enabled", self.settings.token_refresh_enabled)
            )
            self.settings.token_refresh_interval_minutes = int(
                payload.get(
                    "token_refresh_interval_minutes",
                    self.settings.token_refresh_interval_minutes,
                )
                or 360
            )
            raw_token_mode = str(
                payload.get("token_refresh_mode", self.settings.token_refresh_mode) or "expiry"
            ).strip().lower()
            self.settings.token_refresh_mode = raw_token_mode if raw_token_mode in {"expiry", "interval"} else "expiry"
            self.settings.token_refresh_window_days = max(
                1,
                min(
                    60,
                    int(payload.get("token_refresh_window_days", self.settings.token_refresh_window_days) or 7),
                ),
            )
            self.settings.token_refresh_include_unknown_expiry = bool(
                payload.get(
                    "token_refresh_include_unknown_expiry",
                    self.settings.token_refresh_include_unknown_expiry,
                )
            )
            self.settings.backup_enabled = bool(
                payload.get("backup_enabled", self.settings.backup_enabled)
            )
            self.settings.backup_interval_minutes = int(
                payload.get("backup_interval_minutes", self.settings.backup_interval_minutes) or 1440
            )
            backup_dir_raw = str(
                payload.get("backup_directory", self.settings.backup_directory) or "backups"
            ).strip() or "backups"
            self._resolve_backup_dir(backup_dir_raw)
            self.settings.backup_directory = backup_dir_raw
            self.settings.backup_keep_count = max(
                1,
                int(payload.get("backup_keep_count", self.settings.backup_keep_count) or 10),
            )
            if "backup_include_plaintext" in payload:
                self.settings.backup_include_plaintext = bool(payload.get("backup_include_plaintext"))
            if "group_proxy_ids" in payload:
                self.settings.group_proxy_ids = normalize_group_proxy_ids(payload.get("group_proxy_ids"))
            self.settings.oauth_client_id = str(
                payload.get("oauth_client_id", self.settings.oauth_client_id) or ""
            ).strip()
            self.settings.oauth_redirect_uri = str(
                payload.get("oauth_redirect_uri", self.settings.oauth_redirect_uri)
                or "http://localhost:8765/callback"
            ).strip()
            self.settings.telegram_enabled = bool(
                payload.get("telegram_enabled", self.settings.telegram_enabled)
            )
            # Write-only secret handling: preserve stored secret unless explicitly updated or cleared
            if payload.get("clear_telegram_bot_token"):
                self.settings.telegram_bot_token = ""
            else:
                incoming_tg_token = str(payload.get("telegram_bot_token") or "").strip()
                current_tg_masked = mask_secret(self.settings.telegram_bot_token)
                if incoming_tg_token and incoming_tg_token != current_tg_masked:
                    self.settings.telegram_bot_token = incoming_tg_token
            self.settings.telegram_chat_id = str(
                payload.get("telegram_chat_id", self.settings.telegram_chat_id) or ""
            ).strip()
            self.settings.telegram_mail_mode = str(
                payload.get("telegram_mail_mode", self.settings.telegram_mail_mode) or "hourly"
            ).strip() or "hourly"
            if self.settings.telegram_mail_mode not in {"off", "instant", "hourly"}:
                self.settings.telegram_mail_mode = "hourly"
            self.settings.telegram_mail_group = str(
                payload.get("telegram_mail_group", self.settings.telegram_mail_group) or "__all__"
            ).strip() or "__all__"
            next_telegram_groups = normalize_telegram_mail_groups(
                payload.get("telegram_mail_groups", self.settings.telegram_mail_groups)
            )
            self.settings.telegram_mail_groups = next_telegram_groups
            self.settings.telegram_mail_group = next_telegram_groups[0] if next_telegram_groups else ""
            self.settings.telegram_mail_summary_minutes = max(
                5,
                int(payload.get("telegram_mail_summary_minutes", self.settings.telegram_mail_summary_minutes) or 60),
            )
            self.settings.telegram_notify_backup = bool(
                payload.get("telegram_notify_backup", self.settings.telegram_notify_backup)
            )
            raw_parse_mode = str(
                payload.get("telegram_parse_mode", self.settings.telegram_parse_mode) or "HTML"
            ).strip().upper()
            self.settings.telegram_parse_mode = "HTML" if raw_parse_mode == "HTML" else "plain"
            if "telegram_instant_template" in payload:
                self.settings.telegram_instant_template = str(payload.get("telegram_instant_template") or "")
            if "telegram_summary_header_template" in payload:
                self.settings.telegram_summary_header_template = str(payload.get("telegram_summary_header_template") or "")
            if "telegram_summary_item_template" in payload:
                self.settings.telegram_summary_item_template = str(payload.get("telegram_summary_item_template") or "")
            self.settings.telegram_interactive_enabled = bool(
                payload.get("telegram_interactive_enabled", self.settings.telegram_interactive_enabled)
            )
            if "telegram_buttons" in payload:
                self.settings.telegram_buttons = normalize_telegram_buttons(payload.get("telegram_buttons"))
            self.settings.telegram_body_max_chars = max(
                400,
                min(3200, int(payload.get("telegram_body_max_chars", self.settings.telegram_body_max_chars) or 1800)),
            )
            self.settings.telegram_translate_subject = bool(
                payload.get("telegram_translate_subject", self.settings.telegram_translate_subject)
            )
            translate_provider = normalize_translate_provider(
                payload.get("translate_provider", self.settings.translate_provider)
            )
            self.settings.translate_provider = translate_provider
            if payload.get("clear_translate_api_key"):
                self.settings.translate_api_key = ""
            else:
                incoming_tr_key = str(payload.get("translate_api_key") or "").strip()
                current_tr_masked = mask_secret(self.settings.translate_api_key)
                if incoming_tr_key and incoming_tr_key != current_tr_masked:
                    self.settings.translate_api_key = incoming_tr_key
            self.settings.translate_model = normalize_translate_model(
                translate_provider,
                payload.get("translate_model", self.settings.translate_model),
            )
            self.settings.translate_fallback_to_free = bool(
                payload.get("translate_fallback_to_free", self.settings.translate_fallback_to_free)
            )

            groups_raw = payload.get("custom_groups", settings_to_dict(self.settings)["custom_groups"])
            next_groups: list[GroupDefinition] = []
            for item in groups_raw:
                if not isinstance(item, dict):
                    continue
                normalized = self._normalize_group_name(str(item.get("name", "")))
                if normalized == "未分组" or any(group.name == normalized for group in next_groups):
                    continue
                next_groups.append(
                    GroupDefinition(
                        name=normalized,
                        color=str(item.get("color", "#D6EAF8") or "#D6EAF8"),
                        priority=max(1, min(999, int(item.get("priority", 100) or 100))),
                        locked=bool(item.get("locked", False)),
                    )
                )
            self.settings.custom_groups = self._sort_groups(next_groups)

            tags_raw = payload.get("custom_tags", settings_to_dict(self.settings)["custom_tags"])
            next_tags: list[TagDefinition] = []
            for item in tags_raw:
                if not isinstance(item, dict):
                    continue
                normalized = self._normalize_tag_name(str(item.get("name", "")))
                if any(tag.name == normalized for tag in next_tags):
                    continue
                next_tags.append(
                    TagDefinition(
                        name=normalized,
                        color=str(item.get("color", "#BFDBFE") or "#BFDBFE"),
                        priority=max(1, min(999, int(item.get("priority", 100) or 100))),
                    )
                )
            self.settings.custom_tags = self._sort_tags(next_tags)
            new_telegram_signature = (
                self.settings.telegram_enabled,
                self.settings.telegram_bot_token,
                self.settings.telegram_chat_id,
                self.settings.telegram_mail_mode,
                tuple(normalize_telegram_mail_groups(self.settings.telegram_mail_groups)),
            )
            if old_telegram_signature != new_telegram_signature and self._telegram_ready():
                self.last_telegram_notification_cutoff_at = time.time()
                self.pending_mail_notifications.clear()
                self.pending_mail_batch_started_at = 0.0
                self.last_mail_event_at = 0.0
                self._persist_scheduler_state()
            self.storage.save_settings(self.settings)
            self.log_event("info", "settings", "update", "app_settings", "更新系统设置")
            return settings_to_admin_dict(self.settings)

    def open_mail(self, local_key: str) -> dict:
        need_fetch_attachments = False
        account_ref: Optional[MailAccount] = None
        item_ref: Optional[MailItem] = None
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            if self.settings.mark_read_on_open and item.is_unread:
                item.is_unread = False
                self.local_read_keys.add(item.local_key)
                account = self.find_account(item.account_email)
                if account:
                    account.unseen_count = max(0, account.unseen_count - 1)
                    self.storage.upsert_mail_item(account.email, item)
                self.storage.add_read_keys([item.local_key])
            body_task = self.body_tasks.get(local_key)
            if item.body_text:
                size = len(item.body_text.encode("utf-8", errors="ignore"))
                body_task = self.body_tasks[local_key] = BodyTask(
                    state="done",
                    downloaded=size,
                    total=size,
                    status="正文已缓存",
                    size=size,
                )
                if item.has_attachments and not item.attachments:
                    account_ref = self.find_account(item.account_email)
                    item_ref = item
                    need_fetch_attachments = account_ref is not None
            else:
                account = self.find_account(item.account_email)
                if account:
                    body_task = self.enqueue_body(account, item)
            self.log_event("info", "mail", "open", local_key, "打开邮件", {"source": item.source, "folder": item.folder})
            result = {"mail": self.serialize_mail(item), "body_task": asdict(body_task or BodyTask())}

        if need_fetch_attachments and account_ref is not None and item_ref is not None:
            old_token = account_ref.token
            proxy = self.resolve_account_proxy(account_ref)
            try:
                with use_proxy(proxy):
                    att_meta = fetch_mail_attachments_metadata(account_ref, item_ref)
            except Exception:
                att_meta = []
            with self.lock:
                live_item = self.mail_items.get(local_key)
                if live_item and att_meta:
                    live_item.attachments = att_meta
                    live_item.has_attachments = True
                    self.storage.upsert_mail_item(account_ref.email, live_item)
                    result["mail"] = self.serialize_mail(live_item)
                if account_ref.token != old_token:
                    self._save_account(account_ref)
        return result

    def get_body_status(self, local_key: str) -> dict:
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            task = self.body_tasks.get(local_key, BodyTask())
            return {"mail": self.serialize_mail(item), "body_task": asdict(task)}

    def load_raw_mail_body(self, local_key: str) -> dict:
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            if item.body_html:
                return {"mail": self.serialize_mail(item)}
            account = self.find_account(item.account_email)
            if not account:
                raise ValueError("邮箱账号不存在")
            msg_id = item.msg_id
            folder = item.folder
            source = item.source
            old_token = account.token
        attachments_out: list[dict] = []
        proxy = self.resolve_account_proxy(account)
        with use_proxy(proxy):
            body_html, status, size, duration = fetch_mail_body(
                account,
                msg_id,
                folder,
                source,
                mode="html",
                attachments_out=attachments_out,
            )
        if status != "OK":
            self.log_event("error", "mail_body", "raw_load_failed", local_key, "原始正文加载失败", {"error": status, "source": source})
            raise ValueError(status)
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            item.body_html = body_html
            if attachments_out:
                item.attachments = attachments_out
                item.has_attachments = True
            account = self.find_account(item.account_email)
            if account:
                self.storage.upsert_mail_item(account.email, item)
                if account.token != old_token:
                    self._save_account(account)
            self.log_event("info", "mail_body", "raw_load_success", local_key, "原始正文加载成功", {"source": source, "size": size, "duration": duration})
            return {"mail": self.serialize_mail(item)}

    def download_attachment(self, local_key: str, attachment_id: str) -> tuple[bytes, str, str]:
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            account = self.find_account(item.account_email)
            if not account:
                raise ValueError("邮箱账号不存在")
            old_token = account.token
        proxy = self.resolve_account_proxy(account)
        with use_proxy(proxy):
            content, filename, content_type, status = download_mail_attachment(account, item, attachment_id)
        if account.token != old_token:
            with self.lock:
                self._save_account(account)
        if content is None or status != "OK":
            raise ValueError(status or "附件下载失败")
        return content, filename or "attachment", content_type or "application/octet-stream"

    def download_all_attachments_zip(self, local_key: str) -> tuple[bytes, str]:
        with self.lock:
            item = self.mail_items.get(local_key)
            if not item:
                raise ValueError("邮件不存在")
            account = self.find_account(item.account_email)
            if not account:
                raise ValueError("邮箱账号不存在")
            old_token = account.token
        proxy = self.resolve_account_proxy(account)
        with use_proxy(proxy):
            files, status = download_all_mail_attachments(account, item)
        if account.token != old_token:
            with self.lock:
                self._save_account(account)
        if not files or status != "OK":
            raise ValueError(status or "打包下载附件失败")
        buf = io.BytesIO()
        used_names: set[str] = set()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for raw_name, payload in files:
                base_name = (raw_name or "attachment").replace("/", "_").replace("\\", "_").strip() or "attachment"
                candidate = base_name
                if candidate.lower() in used_names:
                    stem, dot, ext = base_name.rpartition(".")
                    counter = 2
                    while True:
                        candidate = f"{stem}_{counter}.{ext}" if dot and stem else f"{base_name}_{counter}"
                        if candidate.lower() not in used_names:
                            break
                        counter += 1
                used_names.add(candidate.lower())
                archive.writestr(candidate, payload)
        safe_subject = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (item.subject or "attachments").strip())[:48].strip("._ ") or "attachments"
        return buf.getvalue(), f"{safe_subject}-attachments.zip"

    def delete_mails(self, local_keys: list[str]) -> dict:
        keys = [str(k).strip() for k in local_keys if str(k).strip()]
        if not keys:
            raise ValueError("请先选择要删除的邮件")
        by_account: dict[str, tuple[MailAccount, list[MailItem]]] = {}
        missing: list[str] = []
        with self.lock:
            for key in keys:
                item = self.mail_items.get(key)
                if not item:
                    missing.append(key)
                    continue
                account = self.find_account(item.account_email)
                if not account:
                    missing.append(key)
                    continue
                if account.email not in by_account:
                    by_account[account.email] = (account, [])
                by_account[account.email][1].append(item)

        deleted_keys: list[str] = []
        errors: list[dict[str, str]] = [{"local_key": k, "error": "邮件不存在"} for k in missing]
        tokens_rotated = False

        for account, items in by_account.values():
            old_token = account.token
            proxy = self.resolve_account_proxy(account)
            with use_proxy(proxy):
                acc_deleted, acc_errors = delete_mails_remote(account, items)
            deleted_keys.extend(acc_deleted)
            errors.extend(acc_errors)
            if account.token != old_token:
                tokens_rotated = True

        deleted_set = set(deleted_keys)
        if deleted_set or tokens_rotated:
            with self.lock:
                touched_accounts: list[MailAccount] = []
                if deleted_set:
                    for account, _ in by_account.values():
                        account.mails = [m for m in account.mails if m.local_key not in deleted_set]
                        account.unseen_count = sum(1 for m in account.mails if m.is_unread)
                        touched_accounts.append(account)
                    for key in deleted_set:
                        self.mail_items.pop(key, None)
                        self.body_tasks.pop(key, None)
                        self.local_read_keys.discard(key)
                    self.storage.delete_mail_items(list(deleted_set))
                    self.storage.remove_read_keys(list(deleted_set))
                    self.rebuild_mail_pool()
                else:
                    touched_accounts = [acc for acc, _ in by_account.values()]
                self._save_accounts_batch(touched_accounts)
                self.log_event(
                    "info",
                    "mail",
                    "delete",
                    f"{len(deleted_set)} mails",
                    f"已删除 {len(deleted_set)} 封邮件",
                    {"deleted_count": len(deleted_set), "failed_count": len(errors)},
                )
            self._emit_event("mail_deleted", {"deleted_keys": list(deleted_set)})

        return {
            "deleted_keys": list(deleted_set),
            "deleted_count": len(deleted_set),
            "failed_count": len(errors),
            "errors": errors,
        }

    def mark_mails_read(self, local_keys: list[str], *, is_read: bool = True) -> dict:
        keys = [str(k).strip() for k in local_keys if str(k).strip()]
        if not keys:
            raise ValueError("请先选择要操作的邮件")
        by_account: dict[str, tuple[MailAccount, list[MailItem]]] = {}
        updated_local: list[str] = []
        with self.lock:
            for key in keys:
                item = self.mail_items.get(key)
                if not item:
                    continue
                account = self.find_account(item.account_email)
                if not account:
                    continue
                item.is_unread = not is_read
                if is_read:
                    self.local_read_keys.add(key)
                else:
                    self.local_read_keys.discard(key)
                self.storage.upsert_mail_item(account.email, item)
                updated_local.append(key)
                if account.email not in by_account:
                    by_account[account.email] = (account, [])
                by_account[account.email][1].append(item)
            for account, _ in by_account.values():
                account.unseen_count = sum(1 for m in account.mails if m.is_unread)
            if updated_local:
                if is_read:
                    self.storage.add_read_keys(updated_local)
                else:
                    self.storage.remove_read_keys(updated_local)
                self._save_accounts_batch([acc for acc, _ in by_account.values()])

        # Best-effort remote sync outside lock
        remote_errors: list[dict[str, str]] = []
        rotated_accounts: list[MailAccount] = []
        for account, items in by_account.values():
            old_token = account.token
            proxy = self.resolve_account_proxy(account)
            with use_proxy(proxy):
                _, acc_errors = mark_mails_read_remote(account, items, is_read=is_read)
            remote_errors.extend(acc_errors)
            if account.token != old_token:
                rotated_accounts.append(account)
        if rotated_accounts:
            with self.lock:
                self._save_accounts_batch(rotated_accounts)
        if updated_local:
            self._emit_event("mail_updated", {"updated_keys": updated_local, "is_read": is_read})
        return {
            "updated_keys": updated_local,
            "updated_count": len(updated_local),
            "remote_failed_count": len(remote_errors),
        }

    def send_graph_mail(
        self,
        account_email: str,
        recipients: list[str],
        subject: str,
        body: str,
        *,
        cc: Optional[list[str]] = None,
    ) -> dict:
        with self.lock:
            account = self.find_account(account_email)
            if not account:
                raise ValueError("发件账号不存在")
            old_token = account.token
        proxy = self.resolve_account_proxy(account)
        with use_proxy(proxy):
            result = send_mail_via_graph(account, recipients, subject, body, cc=cc)
        if account.token != old_token:
            with self.lock:
                self._save_account(account)
        self.log_event(
            "info" if result.get("ok") else "warn",
            "mail_send",
            "graph_send_success" if result.get("ok") else "graph_send_failed",
            account.email,
            result.get("message", ""),
            {
                "code": result.get("code", ""),
                "to_count": len(result.get("to", recipients)),
                "cc_count": len(result.get("cc", cc or [])),
                "subject": (subject or "")[:80],
            },
        )
        return result

    def _is_token_due_for_refresh(
        self,
        account: MailAccount,
        window_days: int,
        include_unknown_expiry: bool,
    ) -> bool:
        expires_raw = (account.token_expires_at or "").strip()
        if not expires_raw:
            return bool(include_unknown_expiry)
        try:
            expires_dt = dt.datetime.fromisoformat(expires_raw.replace(" ", "T"))
        except Exception:
            return bool(include_unknown_expiry)
        threshold = self._now_shanghai() + dt.timedelta(days=max(1, window_days))
        return expires_dt <= threshold

    def start_token_refresh_async(
        self,
        trigger_source: str = "manual",
        *,
        only_expiring: bool = False,
    ) -> dict:
        with self.lock:
            if self.token_refresh_running:
                raise ValueError("Token 刷新任务正在执行")
            self.token_refresh_status = {
                "running": True,
                "trigger_source": trigger_source,
                "only_expiring": only_expiring,
                "total": 0,
                "done": 0,
                "started_at": format_shanghai_time(self._now_shanghai()),
                "finished_at": "",
                "last_summary": self.token_refresh_status.get("last_summary"),
                "last_error": "",
            }

        def _runner() -> None:
            try:
                summary = self.refresh_all_tokens(trigger_source=trigger_source, only_expiring=only_expiring)
                with self.lock:
                    self.token_refresh_status["running"] = False
                    self.token_refresh_status["finished_at"] = format_shanghai_time(self._now_shanghai())
                    self.token_refresh_status["last_summary"] = summary
                    self.token_refresh_status["last_error"] = ""
            except Exception as exc:
                with self.lock:
                    self.token_refresh_status["running"] = False
                    self.token_refresh_status["finished_at"] = format_shanghai_time(self._now_shanghai())
                    self.token_refresh_status["last_error"] = str(exc)
            finally:
                self._emit_event("token_refresh_updated", self.get_token_refresh_status())

        threading.Thread(target=_runner, daemon=True).start()
        return self.get_token_refresh_status()

    def get_token_refresh_status(self) -> dict:
        with self.lock:
            return dict(self.token_refresh_status)

    def refresh_all_tokens(
        self,
        trigger_source: str = "manual",
        *,
        only_expiring: bool = False,
    ) -> dict:
        with self.lock:
            if self.token_refresh_running:
                raise ValueError("Token 刷新任务正在执行")
            self.token_refresh_running = True
            # Token refresh is intentionally allowed for locked groups. The lock only
            # protects risky account changes such as move/delete/relogin/reauthorize.
            all_oauth = [item for item in self.accounts if item.token and item.auth_code_or_client_id]
            window_days = max(1, min(60, int(self.settings.token_refresh_window_days or 7)))
            include_unknown = bool(self.settings.token_refresh_include_unknown_expiry)
            if only_expiring:
                accounts = [
                    item
                    for item in all_oauth
                    if self._is_token_due_for_refresh(item, window_days, include_unknown)
                ]
            else:
                accounts = all_oauth
            skipped_count = len(all_oauth) - len(accounts)
            locked_count = sum(1 for item in accounts if self._group_is_locked(item.group_name))
            self.token_refresh_status.update(
                {
                    "running": True,
                    "trigger_source": trigger_source,
                    "only_expiring": only_expiring,
                    "total": len(accounts),
                    "done": 0,
                    "started_at": format_shanghai_time(self._now_shanghai()),
                    "finished_at": "",
                    "last_error": "",
                }
            )
        self.log_event(
            "info",
            "token_refresh",
            "start",
            trigger_source,
            "开始刷新 Token",
            {
                "count": len(accounts),
                "skipped_count": skipped_count,
                "only_expiring": only_expiring,
                "locked_group_count": locked_count,
            },
        )
        try:
            results: list[dict] = []
            success_count = 0
            rotated_count = 0
            verified_unrotated_count = 0
            failed_count = 0
            for idx, account in enumerate(accounts, start=1):
                old_token = (account.token or "").strip()
                imap_token = None
                imap_message = "跳过"
                graph_token = None
                graph_message = "跳过"
                proxy = self.resolve_account_proxy(account)
                with use_proxy(proxy):
                    if account.auth_method == "Graph API":
                        graph_token, graph_message = get_graph_access_token(account, force_refresh=True)
                        if not graph_token:
                            imap_token, imap_message = get_oauth_access_token(account, force_refresh=True)
                    else:
                        imap_token, imap_message = get_oauth_access_token(account, force_refresh=True)
                        if not imap_token:
                            graph_token, graph_message = get_graph_access_token(account, force_refresh=True)
                ok = bool(imap_token or graph_token)
                rotated = ok and ((account.token or "").strip() != old_token)
                if ok:
                    success_count += 1
                    if rotated:
                        rotated_count += 1
                    else:
                        verified_unrotated_count += 1
                else:
                    failed_count += 1
                    self.log_event("error", "token_refresh", "account_failed", account.email, "Token 刷新失败", {"imap": imap_message, "graph": graph_message})
                results.append(
                    {
                        "email": account.email,
                        "success": ok,
                        "rotated": rotated,
                        "imap": imap_message,
                        "graph": graph_message,
                    }
                )
                with self.lock:
                    self._save_account(account)
                    self.token_refresh_status["done"] = idx
            with self.lock:
                self.last_token_refresh_run_at = time.time()
                self._persist_scheduler_state()
            summary = {
                "total": len(accounts),
                "skipped_count": skipped_count,
                "only_expiring": only_expiring,
                "success_count": success_count,
                "rotated_count": rotated_count,
                "verified_unrotated_count": verified_unrotated_count,
                "failed_count": failed_count,
                "locked_group_count": locked_count,
                "results": results,
            }
            self.storage.append_refresh_history(trigger_source, summary)
            self.log_event("info", "token_refresh", "complete", trigger_source, "Token 刷新完成", summary)
            with self.lock:
                self.token_refresh_status["last_summary"] = summary
                self.token_refresh_status["finished_at"] = format_shanghai_time(self._now_shanghai())
            self._emit_event("account_updated", {"source": "token_refresh"})
            return summary
        finally:
            with self.lock:
                self.token_refresh_running = False
                self.token_refresh_status["running"] = False

    def get_refresh_history(self, limit: int = 20) -> list[dict]:
        return self.storage.load_refresh_history(limit)

    def export_accounts_text(
        self,
        emails: Optional[list[str]] = None,
        group_name: Optional[str] = None,
    ) -> tuple[str, str]:
        with self.lock:
            accounts = self.accounts
            if emails:
                email_set = set(emails)
                accounts = [account for account in accounts if account.email in email_set]
            elif group_name and group_name not in {"__all__", ""}:
                accounts = [
                    account
                    for account in accounts
                    if (account.group_name or "未分组") == group_name
                ]
            lines = [
                f"{account.email}---{account.password}---{account.auth_code_or_client_id}---{account.token}"
                for account in accounts
            ]
        file_name = f"easymail-export-{self._now_shanghai().strftime('%Y%m%d-%H%M%S')}.txt"
        return ("\n".join(lines), file_name)

    def backup_accounts_now(
        self,
        trigger_source: str = "manual",
        *,
        include_accounts: bool = True,
        include_settings: bool = True,
        include_taxonomy: bool = True,
        include_logs: bool = False,
    ) -> dict:
        with self.lock:
            if self.backup_running:
                raise ValueError("备份任务正在执行")
            self.backup_running = True
            accounts_payload = (
                [self.storage.encrypt_account_for_backup(account) for account in self.accounts]
                if include_accounts
                else []
            )
            settings_payload = self.storage.encrypt_settings_for_backup(self.settings)
            if not include_taxonomy:
                settings_payload["custom_groups"] = []
                settings_payload["custom_tags"] = []
            include_plaintext = bool(self.settings.backup_include_plaintext)
            account_lines = (
                [
                    f"{account.email}---{account.password}---{account.auth_code_or_client_id}---{account.token}"
                    for account in self.accounts
                ]
                if (include_accounts and include_plaintext)
                else []
            )
            directory_setting = self.settings.backup_directory.strip() or "backups"
            keep_count = max(1, self.settings.backup_keep_count)
        try:
            backup_dir = self._resolve_backup_dir(directory_setting)
            backup_dir.mkdir(parents=True, exist_ok=True)
            shanghai_now = self._now_shanghai()
            timestamp = shanghai_now.strftime('%Y%m%d-%H%M%S')
            file_path = backup_dir / f"easymail-backup-{timestamp}.zip"
            files_list: list[str] = []
            if include_accounts:
                if include_plaintext:
                    files_list.append("accounts-plain.txt")
                files_list.append("accounts.json")
            if include_settings or include_taxonomy:
                files_list.append("settings.json")
            if include_logs:
                files_list.append("logs.json")
            manifest = {
                "app": "EasyMail",
                "created_at": shanghai_now.isoformat(),
                "trigger_source": trigger_source,
                "account_count": len(accounts_payload),
                "encrypted": True,
                "include_plaintext": include_plaintext,
                "key_fingerprint": self.storage.crypto.master_key_fingerprint,
                "files": files_list,
            }
            with zipfile.ZipFile(file_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                if include_accounts:
                    if include_plaintext:
                        archive.writestr(
                            "accounts-plain.txt",
                            "\n".join(account_lines),
                        )
                    archive.writestr(
                        "accounts.json",
                        json.dumps(accounts_payload, ensure_ascii=False, indent=2),
                    )
                if include_settings or include_taxonomy:
                    archive.writestr(
                        "settings.json",
                        json.dumps(settings_payload, ensure_ascii=False, indent=2),
                    )
                if include_logs:
                    logs_payload = self.storage.list_logs(limit=1000)
                    archive.writestr(
                        "logs.json",
                        json.dumps(logs_payload, ensure_ascii=False, indent=2),
                    )
                archive.writestr(
                    "manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )
            chmod_private(file_path)
            backup_files = sorted(backup_dir.glob("easymail-backup-*.zip"), reverse=True)
            for old_file in backup_files[keep_count:]:
                old_file.unlink(missing_ok=True)
            self.last_backup_run_at = time.time()
            self._persist_scheduler_state()
            self.log_event(
                "info",
                "backup",
                "complete",
                trigger_source,
                "完整备份完成",
                {
                    "path": str(file_path),
                    "retained": min(len(backup_files), keep_count),
                    "accounts": len(accounts_payload),
                },
            )
            if self.settings.telegram_notify_backup and self._telegram_ready():
                try:
                    self._send_telegram_message(
                        "\n".join(
                            [
                                "EasyMail 通知",
                                "====================",
                                "💾 自动任务：备份已完成",
                                f"📦 文件名：{file_path.name}",
                                f"🕒 备份时间：{format_shanghai_time(shanghai_now)}",
                            ]
                        )
                    )
                except Exception as exc:
                    self.log_event("error", "notification", "telegram_backup_failed", "telegram", "备份 Telegram 通知失败", {"error": str(exc)})
            return {
                "path": str(file_path),
                "retained": min(len(backup_files), keep_count),
                "trigger_source": trigger_source,
            }
        finally:
            with self.lock:
                self.backup_running = False

    def restore_backup(self, backup_bytes: bytes) -> dict:
        if not backup_bytes:
            raise ValueError("备份文件为空")
        with self.lock:
            if self.backup_running or self.token_refresh_running:
                raise ValueError("当前存在运行中的备份或 Token 任务，请稍后再试")
            if self.login_busy_email or self.receive_busy_email or self.queued_login or self.queued_receive or self.queued_body:
                raise ValueError("当前队列不为空，请等待登录/收件任务完成后再恢复")
        try:
            archive = zipfile.ZipFile(io.BytesIO(backup_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("备份文件不是有效的 ZIP 压缩包") from exc

        with archive:
            max_uncompressed_bytes = 50 * 1024 * 1024
            total_uncompressed = 0
            for info in archive.infolist():
                if info.filename.startswith("/") or ".." in Path(info.filename).parts:
                    raise ValueError("备份包包含非法文件路径")
                total_uncompressed += max(0, int(info.file_size))
                if total_uncompressed > max_uncompressed_bytes:
                    raise ValueError("备份包解压体积超过 50 MB 上限，已拒绝恢复")
            names = set(archive.namelist())
            if "accounts.json" not in names or "settings.json" not in names:
                raise ValueError("备份包缺少必要文件 accounts.json 或 settings.json")
            try:
                raw_accounts_payload = json.loads(archive.read("accounts.json").decode("utf-8"))
                raw_settings_payload = json.loads(archive.read("settings.json").decode("utf-8"))
            except Exception as exc:
                raise ValueError("备份包内容解析失败") from exc

        if not isinstance(raw_accounts_payload, list) or not isinstance(raw_settings_payload, dict):
            raise ValueError("备份包格式无效")

        try:
            decrypted_accounts_payload = [
                self.storage.decrypt_account_dict(item)
                for item in raw_accounts_payload
                if isinstance(item, dict)
            ]
            decrypted_settings_payload = self.storage.decrypt_settings_dict(raw_settings_payload)
        except CryptoError as exc:
            raise ValueError(f"加密备份解密失败，请确认使用同一主密钥（EASYMAIL_MASTER_KEY / master.key）：{exc}") from exc

        restored_accounts: list[MailAccount] = []
        seen_emails: set[str] = set()
        for item in decrypted_accounts_payload:
            account = account_from_dict(item)
            if not account:
                continue
            key = account.email.lower()
            if key in seen_emails:
                continue
            seen_emails.add(key)
            restored_accounts.append(account)

        restored_settings = settings_from_dict(decrypted_settings_payload)

        with self.lock:
            self.accounts = restored_accounts
            self.settings = restored_settings
            self.settings.custom_groups = self._sort_groups(self.settings.custom_groups)
            self.settings.custom_tags = self._sort_tags(self.settings.custom_tags)
            self.settings.import_delimiters = normalize_import_delimiters(self.settings.import_delimiters)
            self.local_read_keys = set()
            self.all_mails.clear()
            self.mail_items.clear()
            self.body_tasks.clear()
            self.queued_login.clear()
            self.queued_receive.clear()
            self.queued_body.clear()
            self._clear_runtime_queues()
            self.reset_login_progress()
            self.reset_receive_progress()
            self.storage.clear_mail_cache()
            self.storage.clear_read_state()
            self.storage.save_settings(self.settings)
            self._save_accounts_state()
            self.rebuild_mail_pool()
            self.last_auto_receive_run_at = 0.0
            self.last_token_refresh_run_at = 0.0
            self.last_backup_run_at = time.time()
            self._persist_scheduler_state()
            skipped_locked = 0
            queued_login_count = 0
            for account in self.accounts:
                account.status = "待登录"
                account.last_error = ""
                account.cached_access_token = ""
                account.cached_access_expire_at = 0.0
                account.cached_graph_access_token = ""
                account.cached_graph_access_expire_at = 0.0
                if self._group_is_locked(account.group_name):
                    skipped_locked += 1
                    continue
                self.enqueue_login(account)
                queued_login_count += 1
            self.log_event(
                "warn",
                "backup",
                "restore",
                "backup",
                "恢复完整备份",
                {
                    "accounts": len(self.accounts),
                    "queued_login": queued_login_count,
                    "skipped_locked": skipped_locked,
                    "custom_groups": len(self.settings.custom_groups),
                    "custom_tags": len(self.settings.custom_tags),
                },
            )
            self._save_accounts_state()

        return {
            "accounts": len(restored_accounts),
            "queued_login": queued_login_count,
            "skipped_locked": skipped_locked,
            "custom_groups": len(restored_settings.custom_groups),
            "custom_tags": len(restored_settings.custom_tags),
        }

    def _effective_group_receive_interval(self, group_name: str, settings: AppSettings) -> int:
        if group_name in settings.auto_receive_group_intervals:
            val = int(settings.auto_receive_group_intervals[group_name])
            return 0 if val <= 0 else max(1, min(10080, val))
        val = int(settings.auto_receive_interval_minutes)
        return 0 if val <= 0 else max(30, min(10080, val))

    def scheduler_worker(self) -> None:
        while not self.scheduler_stop.is_set():
            try:
                now = time.time()
                with self.lock:
                    settings = self.settings
                    accounts = self.accounts.copy()
                if settings.token_refresh_enabled:
                    if settings.token_refresh_mode == "expiry":
                        if now - self.last_token_refresh_run_at >= 24 * 3600:
                            self.refresh_all_tokens(trigger_source="scheduled_expiry", only_expiring=True)
                    elif (
                        settings.token_refresh_interval_minutes > 0
                        and now - self.last_token_refresh_run_at >= settings.token_refresh_interval_minutes * 60
                    ):
                        self.refresh_all_tokens(trigger_source="scheduled", only_expiring=False)
                if settings.auto_receive_enabled:
                    group_names = ["未分组", *[item.name for item in settings.custom_groups]]
                    accounts_by_group: dict[str, list[MailAccount]] = {}
                    for acc in accounts:
                        g_name = acc.group_name or "未分组"
                        accounts_by_group.setdefault(g_name, []).append(acc)
                        if g_name not in group_names:
                            group_names.append(g_name)
                    scheduled_any = False
                    total_queued = 0
                    total_skipped_failed = 0
                    triggered_groups: list[str] = []
                    has_slow_group = False
                    for group_name in group_names:
                        group_accounts = accounts_by_group.get(group_name, [])
                        if not group_accounts:
                            continue
                        interval_minutes = self._effective_group_receive_interval(group_name, settings)
                        if interval_minutes <= 0:
                            continue
                        last_run = float(self.last_group_auto_receive_at.get(group_name, 0.0) or 0.0)
                        if now - last_run < interval_minutes * 60:
                            continue
                        if settings.auto_receive_pause_failed:
                            eligible = [
                                item for item in group_accounts
                                if item.status not in {"登录失败", "收信失败"}
                            ]
                            total_skipped_failed += len(group_accounts) - len(eligible)
                        else:
                            eligible = group_accounts
                        self.last_group_auto_receive_at[group_name] = now
                        scheduled_any = True
                        if interval_minutes >= 10:
                            has_slow_group = True
                        if eligible:
                            self.start_receive_batch(
                                eligible,
                                priority=80,
                                interrupt_pending=False,
                                incremental=settings.auto_receive_incremental,
                                reset_progress=False,
                            )
                            total_queued += len(eligible)
                            triggered_groups.append(group_name)
                    if scheduled_any:
                        self.last_auto_receive_run_at = now
                        self._persist_scheduler_state()
                    if total_queued > 0 or total_skipped_failed > 0:
                        should_log_schedule = has_slow_group or (now - self._last_fast_schedule_log_at >= 900)
                        if should_log_schedule:
                            if not has_slow_group:
                                self._last_fast_schedule_log_at = now
                            self.log_event(
                                "info",
                                "scheduler",
                                "auto_receive",
                                "scheduled",
                                "触发分组定时收件",
                                {
                                    "groups": triggered_groups,
                                    "queued": total_queued,
                                    "skipped_failed": total_skipped_failed,
                                    "incremental": settings.auto_receive_incremental,
                                },
                            )
                if (
                    settings.backup_enabled
                    and settings.backup_interval_minutes > 0
                    and now - self.last_backup_run_at >= settings.backup_interval_minutes * 60
                ):
                    self.backup_accounts_now(trigger_source="scheduled")
                self.flush_mail_summary_notifications()
            except Exception:
                pass
            self.scheduler_stop.wait(10)

    def login_worker(self) -> None:
        while True:
            _, _, account = self.login_q.get()
            acc_lock = self._get_account_lock(account.email)
            try:
                with acc_lock:
                    with self.lock:
                        self.login_busy_emails.add(account.email)
                        self.login_busy_email = "、".join(sorted(self.login_busy_emails))
                        account.status = "登录中"
                    proxy = self.resolve_account_proxy(account)
                    with use_proxy(proxy):
                        success, method, err = probe_account_login(account)
                    with self.lock:
                        if success:
                            account.status = "登录成功"
                            account.auth_method = method or "-"
                            account.last_error = ""
                            self.enqueue_receive(account, priority=20, incremental=False)
                            self.log_event("info", "auth", "login_success", account.email, "邮箱登录成功", {"method": method or "-"})
                        else:
                            account.status = "登录失败"
                            account.last_error = err
                            self.log_event("error", "auth", "login_failed", account.email, "邮箱登录失败", {"error": err})
                        account.last_check = format_shanghai_time(self._now_shanghai())
                        self._save_account(account)
            except Exception as exc:
                with self.lock:
                    account.status = "登录失败"
                    account.last_error = str(exc)
                    account.last_check = format_shanghai_time(self._now_shanghai())
                    self._save_account(account)
                self.log_event("error", "auth", "login_worker_error", account.email, "登录队列异常", {"error": str(exc)})
            finally:
                with self.lock:
                    self.login_done += 1
                    self.login_busy_emails.discard(account.email)
                    self.login_busy_email = "、".join(sorted(self.login_busy_emails))
                    self.queued_login.discard(account.email)
                self._emit_event("account_updated", {"email": account.email})

    def receive_worker(self, source_queue: Optional[queue.Queue] = None) -> None:
        work_queue = source_queue if source_queue is not None else self.receive_q
        while True:
            _, _, account, incremental = work_queue.get()
            instant_notifications: list[dict[str, str]] = []
            new_count = 0
            acc_lock = self._get_account_lock(account.email)
            try:
                with acc_lock:
                    with self.lock:
                        self.receive_busy_emails.add(account.email)
                        self.receive_busy_email = "、".join(sorted(self.receive_busy_emails))
                        account.status = "收信中"
                        existing_mails = list(account.mails)
                        local_read_keys = set(self.local_read_keys)
                        existing_keys = {item.local_key for item in existing_mails}
                    self._emit_event("queue_updated", {"email": account.email, "status": "收信中"})
                    proxy = self.resolve_account_proxy(account)
                    delta_links = self.storage.load_graph_delta_links(account.email) if incremental else {}
                    updated_delta_links: dict[str, str] = {}
                    with use_proxy(proxy):
                        unseen, mails, message = fetch_mails_once(
                            account,
                            local_read_keys,
                            existing_mails,
                            incremental=incremental,
                            delta_links=delta_links,
                            updated_delta_links=updated_delta_links,
                        )
                    with self.lock:
                        account.mails = mails
                        self._deduplicate_account_mails(account)
                        account.unseen_count = sum(1 for item in account.mails if item.is_unread)
                        account.last_check = format_shanghai_time(self._now_shanghai())
                        new_items = [item for item in account.mails if item.local_key not in existing_keys]
                        new_count = len(new_items)
                        codes_changed = any(self.refresh_verification_codes(item) for item in account.mails)
                        auto_body_queued = 0
                        if "成功" in message:
                            for item in new_items:
                                if not item.body_text:
                                    self.enqueue_body(account, item)
                                    auto_body_queued += 1
                            account.status = "登录成功"
                            account.last_error = ""
                            # Rebuild mail pool FIRST so Web UI sees new mail before TG fires
                            self.rebuild_mail_pool()
                            instant_notifications = self._queue_mail_notifications(account, new_items)
                            if new_items:
                                self.log_event(
                                    "info",
                                    "mail_fetch",
                                    "receive_success",
                                    account.email,
                                    f"收到 {len(new_items)} 封新邮件",
                                    {"new_count": len(new_items), "unseen": account.unseen_count, "method": account.auth_method, "incremental": incremental},
                                )
                        else:
                            account.status = "收信失败"
                            account.last_error = message
                            self.rebuild_mail_pool()
                            self.log_event("error", "mail_fetch", "receive_failed", account.email, "收件失败", {"error": message})
                        self.storage.save_mail_cache(
                            account,
                            delta_links=(updated_delta_links if ("成功" in message and updated_delta_links) else None),
                        )
                        if codes_changed:
                            self.log_event("info", "verification", "extract_headers", account.email, "验证码标题提取完成")
                        if auto_body_queued:
                            self.log_event("info", "mail_body", "auto_body_queue", account.email, "新邮件正文已自动排队", {"queued": auto_body_queued})
                        self._save_account(account)
            except Exception as exc:
                with self.lock:
                    account.status = "收信失败"
                    account.last_error = str(exc)
                    account.last_check = format_shanghai_time(self._now_shanghai())
                    self._save_account(account)
                self.log_event("error", "mail_fetch", "receive_worker_error", account.email, "收件队列异常", {"error": str(exc)})
            finally:
                with self.lock:
                    self.receive_done += 1
                    self.receive_busy_emails.discard(account.email)
                    self.receive_busy_email = "、".join(sorted(self.receive_busy_emails))
                    self.queued_receive.discard(account.email)
                # Push real-time SSE event to web clients BEFORE sending TG notifications
                self._emit_event("mail_received", {"email": account.email, "new_count": new_count})
                if instant_notifications:
                    self._dispatch_instant_notifications_async(instant_notifications)

    def body_worker(self) -> None:
        while True:
            account, item = self.body_q.get()
            try:
                with self.lock:
                    self.body_tasks[item.local_key] = BodyTask(
                        state="downloading",
                        status="正在下载正文",
                    )

                def progress_callback(downloaded: int, total: int, speed_kb_s: float) -> None:
                    with self.lock:
                        task = self.body_tasks.setdefault(item.local_key, BodyTask())
                        task.state = "downloading"
                        task.downloaded = downloaded
                        task.total = total
                        task.speed_kb_s = speed_kb_s
                        task.status = "正在下载正文"

                old_token = account.token
                attachments_out: list[dict] = []
                proxy = self.resolve_account_proxy(account)
                with use_proxy(proxy):
                    body, status, size, duration = fetch_mail_body(
                        account,
                        item.msg_id,
                        item.folder,
                        item.source,
                        progress_callback=progress_callback,
                        mode="text",
                        attachments_out=attachments_out,
                    )
                with self.lock:
                    task = self.body_tasks.setdefault(item.local_key, BodyTask())
                    task.size = size
                    task.duration = duration
                    task.status = status
                    if status == "OK":
                        item.body_text = body
                        if attachments_out:
                            item.attachments = attachments_out
                            item.has_attachments = True
                        codes_changed = self.refresh_verification_codes(item)
                        task.state = "done"
                        task.downloaded = size
                        task.total = size
                        task.status = "正文已缓存"
                        self.storage.upsert_mail_item(account.email, item)
                        if account.token != old_token:
                            self._save_account(account)
                        self.log_event("info", "mail_body", "load_success", item.local_key, "邮件正文加载成功", {"source": item.source, "size": size})
                        if codes_changed and item.verification_codes:
                            self.log_event("info", "verification", "extract_body", item.local_key, "验证码正文提取完成", {"codes": len(item.verification_codes)})
                    else:
                        task.state = "error"
                        if account.token != old_token:
                            self._save_account(account)
                        self.log_event("error", "mail_body", "load_failed", item.local_key, "邮件正文加载失败", {"error": status, "source": item.source})
            except Exception as exc:
                with self.lock:
                    task = self.body_tasks.setdefault(item.local_key, BodyTask())
                    task.state = "error"
                    task.status = str(exc)
                self.log_event("error", "mail_body", "body_worker_error", item.local_key, "正文队列异常", {"error": str(exc)})
            finally:
                with self.lock:
                    self.queued_body.discard(item.local_key)
                self._emit_event("body_loaded", {"local_key": item.local_key})
