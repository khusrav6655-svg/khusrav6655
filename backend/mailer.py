"""Отправка писем (код подтверждения). Работает через HTTPS-сервис, потому что на бесплатных тарифах
Railway обычная почта (SMTP) отключена.

Включается, если в .env / переменных Railway задан один из вариантов:
  1) Brevo (рекомендуется, домен не нужен):  BREVO_API_KEY + MAIL_FROM (адрес, подтверждённый в Brevo)
  2) Resend (нужен свой домен):              RESEND_API_KEY + MAIL_FROM
  3) SMTP (только если хостинг не блокирует порты): SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, MAIL_FROM
Необязательно: MAIL_FROM_NAME (имя отправителя, по умолчанию «MironShop»).
"""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

import requests

log = logging.getLogger("mironshop.mail")


class MailError(Exception):
    pass


def provider():
    if os.environ.get("BREVO_API_KEY") and os.environ.get("MAIL_FROM"):
        return "brevo"
    if os.environ.get("RESEND_API_KEY") and os.environ.get("MAIL_FROM"):
        return "resend"
    if os.environ.get("SMTP_HOST") and os.environ.get("MAIL_FROM"):
        return "smtp"
    return ""


def enabled():
    return bool(provider())


def send(to, subject, text):
    """Отправляет простое текстовое письмо. При сбое бросает MailError (без ключей и адресов в тексте)."""
    p = provider()
    if not p:
        raise MailError("Почта не настроена")
    sender = os.environ["MAIL_FROM"].strip()
    name = os.environ.get("MAIL_FROM_NAME", "MironShop").strip() or "MironShop"
    try:
        if p == "brevo":
            base = os.environ.get("MAIL_API_BASE", "https://api.brevo.com")
            r = requests.post(base + "/v3/smtp/email", timeout=15,
                              headers={"api-key": os.environ["BREVO_API_KEY"], "accept": "application/json",
                                       "content-type": "application/json"},
                              json={"sender": {"name": name, "email": sender}, "to": [{"email": to}],
                                    "subject": subject, "textContent": text})
        elif p == "resend":
            base = os.environ.get("MAIL_API_BASE", "https://api.resend.com")
            r = requests.post(base + "/emails", timeout=15,
                              headers={"Authorization": "Bearer " + os.environ["RESEND_API_KEY"]},
                              json={"from": "%s <%s>" % (name, sender), "to": [to], "subject": subject, "text": text})
        else:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = "%s <%s>" % (name, sender), to, subject
            msg.set_content(text)
            host, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "465"))
            if port == 465:
                srv = smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
            else:
                srv = smtplib.SMTP(host, port, timeout=15)
                srv.starttls(context=ssl.create_default_context())
            try:
                if os.environ.get("SMTP_USER"):
                    srv.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
                srv.send_message(msg)
            finally:
                srv.quit()
            return True
    except (requests.RequestException, smtplib.SMTPException, OSError) as e:
        log.warning("mail send failed (%s): %s", p, type(e).__name__)
        raise MailError("Не удалось отправить письмо")
    if r.status_code >= 300:
        log.warning("mail provider %s answered %s", p, r.status_code)
        raise MailError("Не удалось отправить письмо")
    return True


def send_code(to, code, lang="ru"):
    shop = os.environ.get("MAIL_FROM_NAME", "MironShop")
    subject = "%s — код подтверждения: %s" % (shop, code)
    text = ("Ваш код подтверждения: %s\n\nОн действует 10 минут. Введите его на сайте.\n"
            "Если вы не регистрировались — просто проигнорируйте письмо.\n\n"
            "Коди тасдиқи шумо: %s (10 дақиқа амал мекунад).\n" % (code, code))
    return send(to, subject, text)
