from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from aviapro import passenger_sales as sales
from aviapro.config import Settings
from aviapro.documents import qr_svg, ticket_pdf
from aviapro.models import Airport, Booking, BookingStatus, Flight, Role, Ticket, UserAccount
from aviapro.passenger_data import PassengerData
from aviapro.passenger_schemas import (
    BookingView,
    FlightSearch,
    PassengerCatalog,
    PaymentInput,
    PurchasedTicket,
    ReserveInput,
    SaleFlight,
    TelegramView,
    TicketLookup,
    TicketStatusView,
)
from aviapro.schedule import flight_view
from aviapro.telegram import TelegramBot


def passenger_routes(
    router: APIRouter, get_db, current_user, settings: Settings, bot: TelegramBot
) -> None:
    data = PassengerData(settings.pii_key)

    def passenger(user: Annotated[UserAccount, Depends(current_user)]) -> UserAccount:
        if user.role != Role.PASSENGER:
            raise HTTPException(status_code=403, detail="Эта операция доступна пассажиру.")
        return user

    Db = Annotated[Session, Depends(get_db)]
    Account = Annotated[UserAccount, Depends(passenger)]

    @router.get("/passenger/catalog", response_model=PassengerCatalog)
    def catalog(db: Db, account: Account) -> PassengerCatalog:
        return PassengerCatalog(
            airports=list(db.scalars(select(Airport).order_by(Airport.city, Airport.name))),
            details=data.decrypt(account.passenger) if account.passenger else None,
        )

    @router.get("/passenger/flights", response_model=list[SaleFlight])
    def search(criteria: Annotated[FlightSearch, Query()], db: Db, _account: Account):
        return sales.search(db, criteria)

    @router.get("/passenger/flights/{flight_id}", response_model=SaleFlight)
    def sale_flight(flight_id: int, db: Db, _account: Account):
        return sales.sale_flight(db, flight_id)

    @router.get("/passenger/tickets", response_model=list[PurchasedTicket])
    def purchased_tickets(db: Db, account: Account):
        tickets = db.execute(
            select(Booking.reference, Ticket.ticket_number, Flight).select_from(Booking)
            .join(Ticket, Ticket.booking_id == Booking.id)
            .join(Flight, Flight.id == Booking.flight_id)
            .where(Booking.owner_id == account.id, Booking.status == BookingStatus.PAID)
            .order_by(Ticket.issued_at.desc(), Booking.id.desc())
        )
        return [
            PurchasedTicket(reference=reference, ticket_number=number, flight=flight_view(flight))
            for reference, number, flight in tickets
        ]

    @router.post("/passenger/bookings", response_model=BookingView, status_code=201)
    def reserve(payload: ReserveInput, db: Db, account: Account):
        return sales.booking_view(db, sales.reserve(db, account, payload, data), data, settings)

    @router.get("/passenger/bookings/{reference}", response_model=BookingView)
    def read_booking(reference: str, db: Db, account: Account):
        return sales.booking_view(db, sales.find_booking(db, reference, account.id), data, settings)

    @router.post("/passenger/bookings/{reference}/pay", response_model=BookingView)
    def pay(reference: str, payment: PaymentInput, db: Db, account: Account):
        booking = sales.find_booking(db, reference, account.id, lock=True, lock_flight=True)
        sales.pay(db, booking, data, approved=payment.method == "demo-approved")
        sales.deliver(db, booking, data, settings)
        return sales.booking_view(db, booking, data, settings)

    @router.post("/passenger/bookings/{reference}/cancel", response_model=BookingView)
    def cancel(reference: str, db: Db, account: Account):
        booking = sales.find_booking(db, reference, account.id, lock=True)
        sales.cancel(db, booking)
        return sales.booking_view(db, booking, data, settings)

    def issued_ticket(reference: str, db: Db, account: Account) -> BookingView:
        view = sales.booking_view(db, sales.find_booking(db, reference, account.id), data, settings)
        if view.ticket is None:
            raise HTTPException(status_code=404, detail="Билет ещё не выпущен.")
        return view

    @router.get("/passenger/bookings/{reference}/ticket.pdf")
    def download(reference: str, db: Db, account: Account):
        view = issued_ticket(reference, db, account)
        return Response(
            ticket_pdf(view, settings.pdf_font),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="ticket-{view.ticket.ticket_number}.pdf"'},
        )

    @router.get("/passenger/bookings/{reference}/ticket.svg")
    def ticket_qr(reference: str, db: Db, account: Account):
        view = issued_ticket(reference, db, account)
        return Response(qr_svg(view.ticket.ticket_number), media_type="image/svg+xml")

    @router.post("/passenger/bookings/{reference}/email", response_model=BookingView)
    def email_ticket(reference: str, db: Db, account: Account):
        booking = sales.find_booking(db, reference, account.id)
        if booking.ticket is None:
            raise HTTPException(status_code=404, detail="Билет ещё не выпущен.")
        if settings.mail is None:
            raise HTTPException(status_code=503, detail="Отправка почты пока не настроена.")
        sales.deliver(db, booking, data, settings)
        return sales.booking_view(db, booking, data, settings)

    @router.get("/passenger/bookings/{reference}/telegram", response_model=TelegramView)
    def telegram_info(reference: str, db: Db, account: Account):
        issued_ticket(reference, db, account)
        return TelegramView(url=bot.url)

    @router.get("/passenger/bookings/{reference}/telegram.svg")
    def telegram_qr(reference: str, db: Db, account: Account):
        issued_ticket(reference, db, account)
        if not bot.url:
            raise HTTPException(status_code=503, detail="Telegram-бот пока не подключён.")
        return Response(qr_svg(bot.url), media_type="image/svg+xml")

    @router.post("/bot/ticket-status", response_model=TicketStatusView)
    def lookup(payload: TicketLookup, db: Db, authorization: Annotated[str, Header()] = ""):
        expected = f"Bearer {settings.telegram_token}"
        if not settings.telegram_token or not compare_digest(
            authorization.encode("utf-8"), expected.encode("utf-8")
        ):
            raise HTTPException(status_code=401, detail="Доступ разрешён только Telegram-боту.")
        return sales.ticket_status(db, payload.ticket_number)
