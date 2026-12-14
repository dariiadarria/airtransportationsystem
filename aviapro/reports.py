from collections import Counter
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from openpyxl import Workbook
from openpyxl.styles import Font
from pydantic import BaseModel, ConfigDict, model_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle
from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.orm import Session

from aviapro.documents import ticket_font
from aviapro.models import Airport, BaggageItem, Booking, BookingStatus, CheckIn, Flight, FlightStatus, UserAccount
from aviapro.operations_models import BaggageLoadOverride, Crew, LoadCalculation
from aviapro.report_models import SavedReport
from aviapro.schedule import flight_view


TEMPLATES = {
    "departures": ("По вылетам", ["Дата", "Рейс", "Вылет · план", "Вылет · факт", "Прилёт · план", "Прилёт · факт"]),
    "commercial": ("Коммерческая загрузка", ["Дата", "Рейс", "Оплачено мест", "Зарегистрировано", "Багаж на борту, кг", "Мест в ВС", "Занято, %"]),
    "safety": ("Авиационная безопасность", ["Дата", "Рейс", "Проверок загрузки", "Нарушения массы", "Нарушения центровки", "Подтверждённые проверки", "Экипаж"]),
}


class ReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["departures", "commercial", "safety"]
    start: date
    end: date

    @model_validator(mode="after")
    def check_period(self):
        if not date(1900, 1, 1) <= self.start <= self.end <= date(9998, 12, 31):
            raise ValueError("Укажите допустимый период: дата начала не позже даты окончания.")
        return self


def display_time(value):
    return value.strftime("%d.%m.%Y %H:%M") if value is not None else "—"


def departure_rows(flights):
    rows = []
    deviations = []
    for flight in flights:
        view = flight_view(flight)
        rows.append([view.scheduled_departure.strftime("%d.%m.%Y"), view.flight_number, *map(display_time, (
            view.scheduled_departure, view.actual_departure, view.scheduled_arrival, view.actual_arrival,
        ))])
        if flight.actual_departure:
            deviations.append((flight.actual_departure - flight.scheduled_departure).total_seconds() / 60)
    average = round(sum(deviations) / len(deviations), 1) if deviations else "—"
    return rows, {"Рейсов": len(rows), "С фактом вылета": len(deviations), "Среднее отклонение вылета, мин": average}


def commercial_rows(db, flights):
    ids = [flight.id for flight in flights]
    passengers = {flight_id: (paid, checked) for flight_id, paid, checked in db.execute(
        select(Booking.flight_id, func.count(), func.count(CheckIn.checked_in_at))
        .outerjoin(CheckIn, CheckIn.booking_id == Booking.id)
        .where(Booking.flight_id.in_(ids), Booking.status == BookingStatus.PAID)
        .group_by(Booking.flight_id)
    )}
    weights = dict(db.execute(
        select(Booking.flight_id, func.sum(BaggageItem.weight_kg))
        .join(CheckIn, CheckIn.booking_id == Booking.id)
        .join(BaggageItem, BaggageItem.check_in_id == CheckIn.id)
        .outerjoin(BaggageLoadOverride, BaggageLoadOverride.bag_id == BaggageItem.id)
        .where(Booking.flight_id.in_(ids), Booking.status == BookingStatus.PAID,
               CheckIn.checked_in_at.is_not(None),
               or_(BaggageLoadOverride.zone.is_(None), BaggageLoadOverride.zone != "offload"))
        .group_by(Booking.flight_id)
    ).all())
    rows = []
    known_capacity = known_paid = 0
    for flight in flights:
        view = flight_view(flight)
        paid, checked = passengers.get(flight.id, (0, 0))
        capacity = flight.aircraft_type.seat_capacity
        if capacity:
            known_capacity += capacity
            known_paid += paid
        rows.append([
            view.scheduled_departure.strftime("%d.%m.%Y"), flight.flight_number, paid, checked,
            float(weights.get(flight.id, Decimal(0))), capacity or "—", round(100 * paid / capacity, 1) if capacity else "—",
        ])
    return rows, {
        "Рейсов": len(rows), "Оплачено мест": sum(row[2] for row in rows),
        "Зарегистрировано": sum(row[3] for row in rows), "Багаж на борту, кг": round(sum(row[4] for row in rows), 2),
        "Занятость рейсов с известной вместимостью, %": round(100 * known_paid / known_capacity, 1) if known_capacity else "—",
    }


def safety_rows(db, flights):
    ids = [flight.id for flight in flights]
    counts = Counter()
    for flight_id, result, confirmed_at in db.execute(
        select(LoadCalculation.flight_id, LoadCalculation.result, LoadCalculation.confirmed_at)
        .where(LoadCalculation.flight_id.in_(ids))
    ):
        counts[flight_id, "checks"] += 1
        counts[flight_id, "weight"] += result["weight_ok"] is False
        counts[flight_id, "cg"] += result["cg_ok"] is False
        counts[flight_id, "confirmed"] += confirmed_at is not None
    approved = set(db.scalars(select(Crew.flight_id).where(Crew.flight_id.in_(ids))))
    rows = []
    for flight in flights:
        view = flight_view(flight)
        rows.append([
            view.scheduled_departure.strftime("%d.%m.%Y"), flight.flight_number,
            *(counts[flight.id, key] for key in ("checks", "weight", "cg", "confirmed")),
            "Утверждён" if flight.id in approved else "Нет утверждения",
        ])
    return rows, {
        "Рейсов": len(rows), "Проверок загрузки": sum(row[2] for row in rows),
        "Нарушения массы": sum(row[3] for row in rows), "Нарушения центровки": sum(row[4] for row in rows),
        "Подтверждённые проверки": sum(row[5] for row in rows), "Утверждённые экипажи": len(approved),
    }


def build_report(db, request):
    local_date = cast(func.timezone(Airport.time_zone, Flight.scheduled_departure), Date)
    query = select(Flight).join(Airport, Airport.code == Flight.origin_code).where(
        local_date.between(request.start, request.end)
    ).order_by(local_date, Flight.scheduled_departure, Flight.id)
    if request.kind == "departures":
        query = query.where(Flight.status == FlightStatus.DEPARTED)
    elif request.kind == "commercial":
        query = query.where(Flight.status != FlightStatus.CANCELLED)
    flights = list(db.scalars(query))
    if not flights:
        return None
    if request.kind == "departures":
        rows, totals = departure_rows(flights)
    elif request.kind == "commercial":
        rows, totals = commercial_rows(db, flights)
    else:
        rows, totals = safety_rows(db, flights)
    title, columns = TEMPLATES[request.kind]
    return {**request.model_dump(mode="json"), "title": title, "columns": columns, "rows": rows, "totals": totals}


def pdf(report, font_path):
    output = BytesIO()
    page = SimpleDocTemplate(output, pagesize=landscape(A4), title=report["title"])
    text = ParagraphStyle("ReportCell", fontName=ticket_font(font_path), fontSize=9, leading=12)
    headline = ParagraphStyle("ReportTitle", parent=text, fontSize=17, leading=22)
    table = LongTable(
        [[Paragraph(escape(str(value)), text) for value in row] for row in [report["columns"], *report["rows"]]],
        colWidths=[page.width / len(report["columns"])] * len(report["columns"]), repeatRows=1, hAlign="LEFT",
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf1fa")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    page.build([
        Paragraph(escape(report["title"]), headline), Paragraph(f"{report['start']} — {report['end']}", text),
        Spacer(1, 12), table, Spacer(1, 12),
        *(Paragraph(escape(f"{label}: {value}"), text) for label, value in report["totals"].items()),
    ])
    return output.getvalue()


def excel(report):
    output = BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = report["title"]
    sheet.append([report["title"]])
    sheet.append(["Период", report["start"], report["end"]])
    sheet.append(report["columns"])
    for row in report["rows"]:
        sheet.append(row)
    sheet.auto_filter.ref = f"A3:{sheet.cell(sheet.max_row, len(report['columns'])).coordinate}"
    sheet.freeze_panes = "C4"
    for column in sheet.iter_cols():
        sheet.column_dimensions[column[0].column_letter].width = max(
            (len(str(cell.value)) for cell in column[2:] if cell.value is not None), default=12
        ) + 4
    for cell in sheet[3]:
        cell.font = Font(bold=True)
    totals = workbook.create_sheet("Итоги")
    totals.append(["Показатель", "Значение"])
    for label, value in report["totals"].items():
        totals.append([label, value])
    totals.column_dimensions["A"].width = max(map(len, report["totals"])) + 4
    totals.column_dimensions["B"].width = 14
    for cell in totals[1]:
        cell.font = Font(bold=True)
    workbook.save(output)
    return output.getvalue()


def report_routes(router: APIRouter, get_db, dispatcher, settings):
    Db = Annotated[Session, Depends(get_db)]
    Dispatcher = Annotated[UserAccount, Depends(dispatcher)]
    ReportId = Annotated[int, Path(gt=0, le=2_147_483_647)]

    @router.post("/reports")
    def generate(payload: ReportInput, db: Db, user: Dispatcher):
        snapshot = build_report(db, payload)
        if snapshot is None:
            return {"report": None}
        record = SavedReport(actor_id=user.id, snapshot=snapshot)
        db.add(record)
        db.commit()
        return {"report": {"id": record.id, **snapshot}}

    @router.get("/reports")
    def history(db: Db, user: Dispatcher):
        reports = db.scalars(select(SavedReport).where(SavedReport.actor_id == user.id).order_by(SavedReport.id.desc()))
        return [{"id": item.id, "created_at": item.created_at, **{
            key: item.snapshot[key] for key in ("title", "start", "end")
        }} for item in reports]

    def saved(db, report_id, user):
        record = db.scalar(select(SavedReport).where(SavedReport.id == report_id, SavedReport.actor_id == user.id))
        if record is None:
            raise HTTPException(404, "Отчёт не найден.")
        return {"id": record.id, **record.snapshot}

    @router.get("/reports/{report_id}")
    def details(report_id: ReportId, db: Db, user: Dispatcher):
        return saved(db, report_id, user)

    @router.get("/reports/{report_id}/export/{format}")
    def export(report_id: ReportId, format: Literal["pdf", "xlsx"], db: Db, user: Dispatcher):
        report = saved(db, report_id, user)
        if format == "pdf":
            content, mime = pdf(report, settings.pdf_font), "application/pdf"
        else:
            content = excel(report)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(content, media_type=mime, headers={
            "Content-Disposition": f'attachment; filename="aviapro-{report["kind"]}-{report_id}.{format}"'
        })
