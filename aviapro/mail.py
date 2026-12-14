from email.message import EmailMessage
from smtplib import SMTP, SMTP_SSL
from ssl import create_default_context

from aviapro.config import MailSettings
from aviapro.passenger_schemas import BookingView


def send_ticket(mail: MailSettings, booking: BookingView, pdf: bytes) -> None:
    if booking.ticket is None:
        raise ValueError("Для бронирования не выпущен билет.")
    number = booking.ticket.ticket_number
    message = EmailMessage()
    message["From"] = mail.sender
    message["To"] = booking.passenger.email
    message["Subject"] = f"АвиаПро · электронный билет {number}"
    flight = booking.flight
    message.set_content(
        f"Ваш билет на рейс {flight.flight_number} "
        f"{flight.origin.city} → {flight.destination.city} во вложении.\n"
        f"Номер билета: {number}."
    )
    message.add_attachment(pdf, maintype="application", subtype="pdf", filename=f"ticket-{number}.pdf")
    send_message(mail, message)



def send_message(mail: MailSettings, message: EmailMessage) -> None:
    context = create_default_context()
    if mail.security == "tls":
        smtp = SMTP_SSL(mail.host, mail.port, timeout=8, context=context)
    else:
        smtp = SMTP(mail.host, mail.port, timeout=8)
    with smtp:
        if mail.security == "starttls":
            smtp.starttls(context=context)
        if mail.username:
            smtp.login(mail.username, mail.password or "")
        smtp.send_message(message)
