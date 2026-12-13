from io import BytesIO

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

from aviapro.checkin_schemas import CheckInView
from aviapro.documents import ticket_font

INK = colors.HexColor("#10294b")
BLUE = colors.HexColor("#1754e8")


def barcode_svg(value: str) -> bytes:
    return createBarcodeDrawing("Code128", value=value, barHeight=48).asString("svg")


def _line(canvas: Canvas, font: str, text: str, x: int, y: int, width: int, size: int) -> None:
    text_width = pdfmetrics.stringWidth(text, font, size)
    canvas.setFont(font, min(size, size * width / max(text_width, 1)))
    canvas.drawString(x, y, text)


def boarding_pass_pdf(checkin: CheckInView, font_path: str | None = None) -> bytes:
    if checkin.boarding_pass_barcode is None:
        raise ValueError("Посадочный талон ещё не выпущен.")
    output = BytesIO()
    width, height = landscape(A5)
    canvas = Canvas(output, pagesize=(width, height))
    font = ticket_font(font_path)
    passenger = checkin.passenger
    flight = checkin.flight
    canvas.setTitle(f"АвиаПро · Посадочный талон {passenger.ticket_number}")
    canvas.setFillColor(BLUE)
    _line(canvas, font, "АвиаПро", 34, 370, 130, 23)
    canvas.setFillColor(INK)
    _line(canvas, font, "Посадочный талон", 34, 325, 500, 20)
    _line(canvas, font, passenger.full_name, 34, 281, 500, 17)
    lines = (
        f"Рейс {flight.flight_number} · {flight.origin.city} → {flight.destination.city}",
        f"Вылет {flight.scheduled_departure:%d.%m.%Y %H:%M} · {flight.origin.code}",
        f"Место {passenger.seat_number}",
        f"Билет № {passenger.ticket_number}",
    )
    for index, line in enumerate(lines):
        _line(canvas, font, line, 34, 245 - 28 * index, 500, 13)
    barcode = createBarcodeDrawing("Code128", value=checkin.boarding_pass_barcode, barHeight=44)
    renderPDF.draw(barcode, canvas, 34, 77)
    _line(canvas, font, checkin.boarding_pass_barcode, 34, 56, 400, 10)
    canvas.showPage()
    canvas.save()
    return output.getvalue()


def baggage_labels_pdf(checkin: CheckInView, font_path: str | None = None) -> bytes:
    if not checkin.baggage or any(bag.tag_number is None for bag in checkin.baggage):
        raise ValueError("Багажные бирки ещё не выпущены.")
    output = BytesIO()
    canvas = Canvas(output, pagesize=(276, 174))
    font = ticket_font(font_path)
    flight = checkin.flight
    canvas.setTitle(f"АвиаПро · Багажные бирки {flight.flight_number}")
    for bag in checkin.baggage:
        canvas.setFillColor(BLUE)
        _line(canvas, font, "АвиаПро · Багажная бирка", 20, 148, 236, 13)
        canvas.setFillColor(INK)
        _line(canvas, font, f"{flight.origin.code} → {flight.destination.code}", 20, 118, 236, 23)
        _line(canvas, font, f"{flight.flight_number} · {bag.weight_kg:.2f} кг", 20, 94, 236, 12)
        barcode = createBarcodeDrawing("Code128", value=bag.tag_number, barHeight=43)
        renderPDF.draw(barcode, canvas, 20, 35)
        _line(canvas, font, bag.tag_number, 20, 19, 236, 11)
        canvas.showPage()
    canvas.save()
    return output.getvalue()
