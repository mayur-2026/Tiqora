import smtplib
from email.message import EmailMessage
from app.config import get_settings
from app.models.booking import Booking

settings = get_settings()


def is_smtp_configured() -> bool:
    return bool(settings.SMTP_HOST.strip() and settings.SMTP_USERNAME.strip() and settings.SMTP_PASSWORD.strip())


def send_email_message(to_email: str, subject: str, text_body: str, html_body: str) -> tuple[bool, str]:
    if not is_smtp_configured():
        return False, "SMTP credentials are not configured"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.EMAIL_FROM
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        if settings.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        return True, "sent"
    except Exception as exc:
        return False, str(exc)[:240]


def send_booking_confirmation_email(to_email: str, booking: Booking) -> tuple[bool, str]:
    subject = f"Tiqora Booking Confirmed · {booking.reference}"
    ticket_lines = "\n".join(f"- {t.label}" for t in booking.tickets)
    text_body = (
        f"Your booking on Tiqora is confirmed!\n\n"
        f"Reference: {booking.reference}\n"
        f"Event: {booking.event_title}\n"
        f"Venue: {booking.venue_name}, {booking.venue_address}, {booking.city}\n"
        f"Schedule: {booking.show_date} at {booking.show_time} ({booking.format})\n"
        f"Total Paid: USD ${booking.total_amount}\n\n"
        f"Tickets:\n{ticket_lines}\n"
    )
    html_tickets = "".join(
        f"<li style='margin-bottom:4px;'><strong>{t.label}</strong></li>" for t in booking.tickets
    )
    html_body = f"""
    <div style="font-family:system-ui,-apple-system,sans-serif;max-width:560px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px;">
      <h2 style="margin:0 0 6px;color:#0f172a;">Booking Confirmed</h2>
      <p style="margin:0 0 16px;color:#475569;font-size:14px;">
        Reference: <strong>{booking.reference}</strong>
      </p>
      <div style="background:#f8fafc;padding:16px;border-radius:8px;margin-bottom:16px;font-size:14px;color:#0f172a;">
        <div style="font-weight:700;font-size:16px;margin-bottom:6px;">{booking.event_title}</div>
        <div>{booking.venue_name}, {booking.city}</div>
        <div>{booking.show_date} · {booking.show_time} · {booking.format}</div>
        <div style="margin-top:8px;font-weight:700;">Total Paid: ${booking.total_amount}</div>
      </div>
      <div style="font-size:13px;color:#334155;">
        <strong>Passes ({len(booking.tickets)}):</strong>
        <ul style="padding-left:18px;">{html_tickets}</ul>
      </div>
      <p style="margin-top:16px;font-size:12px;color:#64748b;">
        Open My Bookings in Tiqora to display your QR passes at venue entry.
      </p>
    </div>
    """
    return send_email_message(to_email, subject, text_body, html_body)
