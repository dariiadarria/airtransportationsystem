from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from sqlalchemy.orm import Session

from aviapro import checkin as service
from aviapro import checkin_documents as documents
from aviapro.checkin_schemas import (
    BaggageInput,
    CheckInView,
    CompleteCheckIn,
    FlightManifest,
    PassengerLookup,
    SeatSelection,
)
from aviapro.config import Settings
from aviapro.models import FlightStatus, Role, UserAccount
from aviapro.passenger_data import PassengerData
from aviapro.passenger_schemas import TicketNumber
from aviapro.schedule import find_flight, flight_view
from aviapro.schemas import FlightView

FlightId = Annotated[int, Path(gt=0, le=2_147_483_647)]


def checkin_routes(router: APIRouter, get_db, current_user, settings: Settings) -> None:
    data = PassengerData(settings.pii_key)
    desk = APIRouter(prefix="/check-in")
    Db = Annotated[Session, Depends(get_db)]

    def agent(user: Annotated[UserAccount, Depends(current_user)]) -> UserAccount:
        if user.role != Role.CHECK_IN_AGENT:
            raise HTTPException(status_code=403, detail="Эта операция доступна сотруднику регистрации.")
        return user

    Agent = Annotated[UserAccount, Depends(agent)]

    def mutable_case(db: Session, flight_id: int, ticket_number: str):
        flight = service.open_flight(db, flight_id, lock=True)
        booking = service.lookup_booking(db, flight.id, "ticket", ticket_number, lock=True)
        return flight, booking

    def completed_case(db: Session, flight_id: int, ticket_number: str) -> CheckInView:
        flight = find_flight(db, flight_id)
        booking = service.lookup_booking(db, flight.id, "ticket", ticket_number)
        if flight.status == FlightStatus.CANCELLED:
            raise HTTPException(409, "Документы регистрации на отменённый рейс недействительны.")
        if booking.check_in is None or booking.check_in.checked_in_at is None:
            raise HTTPException(status_code=409, detail="Сначала завершите регистрацию.")
        return service.view(db, flight, booking, data)

    @desk.get("/flights", response_model=list[FlightView])
    def flights(db: Db, _agent: Agent):
        return [flight_view(flight) for flight in service.registration_flights(db)]

    @desk.get("/flights/{flight_id}/passengers", response_model=FlightManifest)
    def manifest(flight_id: FlightId, db: Db, _agent: Agent):
        return service.flight_manifest(db, service.open_flight(db, flight_id), data)

    @desk.post("/flights/{flight_id}/lookup", response_model=CheckInView)
    def lookup(flight_id: FlightId, payload: PassengerLookup, db: Db, _agent: Agent):
        flight = service.open_flight(db, flight_id)
        booking = service.find_passenger(db, flight.id, payload)
        return service.view(db, flight, booking, data)

    @desk.get("/flights/{flight_id}/passengers/{ticket_number}", response_model=CheckInView)
    def read_case(flight_id: FlightId, ticket_number: TicketNumber, db: Db, _agent: Agent):
        flight = service.open_flight(db, flight_id)
        booking = service.lookup_booking(db, flight.id, "ticket", ticket_number)
        return service.view(db, flight, booking, data)

    @desk.put("/flights/{flight_id}/passengers/{ticket_number}/seat", response_model=CheckInView)
    def seat(flight_id: FlightId, ticket_number: TicketNumber, payload: SeatSelection, db: Db, _agent: Agent):
        flight, booking = mutable_case(db, flight_id, ticket_number)
        service.select_seat(db, flight, booking, payload.seat_number)
        return service.view(db, flight, booking, data)

    @desk.put("/flights/{flight_id}/passengers/{ticket_number}/baggage", response_model=CheckInView)
    def luggage(flight_id: FlightId, ticket_number: TicketNumber, payload: BaggageInput, db: Db, _agent: Agent):
        flight, booking = mutable_case(db, flight_id, ticket_number)
        service.save_baggage(db, booking, payload)
        return service.view(db, flight, booking, data)

    @desk.post("/flights/{flight_id}/passengers/{ticket_number}/complete", response_model=CheckInView)
    def complete(
        flight_id: FlightId, ticket_number: TicketNumber, payload: CompleteCheckIn,
        db: Db, _agent: Agent,
    ):
        flight, booking = mutable_case(db, flight_id, ticket_number)
        return service.finish(
            db, flight, booking, data, settings.pdf_font, manual_labels=payload.manual_labels
        )

    @desk.get("/flights/{flight_id}/passengers/{ticket_number}/boarding-pass.pdf")
    def boarding_pass(flight_id: FlightId, ticket_number: TicketNumber, db: Db, _agent: Agent):
        checkin = completed_case(db, flight_id, ticket_number)
        return pdf_response(documents.boarding_pass_pdf, checkin, settings, f"boarding-{ticket_number}.pdf")

    @desk.get("/flights/{flight_id}/passengers/{ticket_number}/baggage-tags.pdf")
    def baggage_tags(flight_id: FlightId, ticket_number: TicketNumber, db: Db, _agent: Agent):
        checkin = completed_case(db, flight_id, ticket_number)
        if not checkin.baggage:
            raise HTTPException(status_code=404, detail="На этого пассажира багажные бирки не оформлялись.")
        return pdf_response(documents.baggage_labels_pdf, checkin, settings, f"baggage-{ticket_number}.pdf")

    @desk.get("/flights/{flight_id}/passengers/{ticket_number}/tags/{tag_number}.svg")
    def tag_barcode(
        flight_id: FlightId, ticket_number: TicketNumber,
        tag_number: Annotated[str, Path(pattern=r"^[0-9]{12}$")], db: Db, _agent: Agent,
    ):
        checkin = completed_case(db, flight_id, ticket_number)
        if not any(bag.tag_number == tag_number for bag in checkin.baggage):
            raise HTTPException(status_code=404, detail="Багажная бирка не найдена.")
        return Response(
            documents.barcode_svg(tag_number), media_type="image/svg+xml",
            headers={"Cache-Control": "no-store"},
        )

    router.include_router(desk)


def pdf_response(renderer, checkin: CheckInView, settings: Settings, filename: str) -> Response:
    try:
        payload = renderer(checkin, settings.pdf_font)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=503, detail="Не удалось сформировать PDF. Повторите попытку."
        ) from exc
    return Response(
        payload, media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
