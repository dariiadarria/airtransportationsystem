from functools import lru_cache
from io import BytesIO
from pathlib import Path

import qrcode
from qrcode.image.svg import SvgPathFillImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from aviapro.passenger_schemas import BookingView


@lru_cache(maxsize=1)
def ticket_font(font_path: str | None) -> str:
    paths = (
        (Path(font_path),)
        if font_path
        else (
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        )
    )
    font = next((path for path in paths if path.is_file()), None)
    if font is None:
        raise RuntimeError("Укажите AVIAPRO_PDF_FONT — путь к TTF-шрифту с кириллицей.")
    pdfmetrics.registerFont(TTFont("AviaTicket", str(font)))
    return "AviaTicket"


def qr_svg(value: str) -> bytes:
    output = BytesIO()
    qrcode.make(value, image_factory=SvgPathFillImage, border=4).save(output)
    return output.getvalue()


def ticket_pdf(booking: BookingView, font_path: str | None = None) -> bytes:
    if booking.ticket is None:
        raise ValueError("Для бронирования не выпущен билет.")
    output = BytesIO()
    width, height = landscape(A5)
    canvas = Canvas(output, pagesize=(width, height))
    font = ticket_font(font_path)
    number = booking.ticket.ticket_number
    canvas.setTitle(f"АвиаПро · Билет {number}")
    canvas.setFillColor(colors.HexColor("#eff4fb"))
    canvas.rect(0, 0, width, height, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.roundRect(24, 30, width - 48, height - 90, 12, fill=1, stroke=0)
    canvas.setFillColor(colors.HexColor("#1754e8"))
    canvas.setFont(font, 23)
    canvas.drawString(34, height - 39, "АвиаПро")
    canvas.setFillColor(colors.HexColor("#10294b"))
    canvas.setFont(font, 18)
    canvas.drawString(42, height - 100, "Электронный билет")
    flight = booking.flight
    departure = flight.estimated_departure or flight.scheduled_departure
    departure_label = "Расчётный вылет" if flight.estimated_departure else "Вылет"
    if flight.status == "cancelled":
        canvas.setFillColor(colors.HexColor("#ac1837"))
        canvas.setFont(font, 11)
        canvas.drawString(42, height - 121, "Рейс отменён")
        canvas.setFillColor(colors.HexColor("#10294b"))
    lines = (
        f"{flight.flight_number} · {flight.origin.city} → {flight.destination.city}",
        f"{departure_label}  {departure:%d.%m.%Y %H:%M} · {flight.origin.code}",
        f"Прилёт  {flight.scheduled_arrival:%d.%m.%Y %H:%M} · {flight.destination.code}",
        booking.passenger.full_name,
        f"Бронь {booking.reference} · Место {booking.seat_number} · {booking.fare:.2f} ₽",
        f"Билет № {number}",
    )
    for index, line in enumerate(lines):
        size = min(12, 340 * 12 / max(1, pdfmetrics.stringWidth(line, font, 12)))
        canvas.setFont(font, size)
        canvas.drawString(42, height - 140 - 32 * index, line)
    qr = BytesIO()
    qrcode.make(number, border=4).save(qr, format="PNG")
    canvas.drawImage(ImageReader(qr), width - 182, height - 252, 144, 144)
    canvas.showPage()
    canvas.save()
    return output.getvalue()
