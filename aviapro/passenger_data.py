from cryptography.fernet import Fernet
from fastapi import HTTPException

from aviapro.models import Passenger
from aviapro.passenger_schemas import PassengerDetails, PassengerRecord


class PassengerData:
    def __init__(self, key: str | None):
        self.cipher = Fernet(key.encode("ascii")) if key else None

    def _cipher(self) -> Fernet:
        if self.cipher is None:
            raise HTTPException(status_code=503, detail="Хранилище данных пассажира не настроено.")
        return self.cipher

    def encrypt(self, details: PassengerDetails) -> Passenger:
        cipher = self._cipher()
        fields = {
            field: cipher.encrypt(getattr(details, field).encode("utf-8")).decode("ascii")
            for field in PassengerRecord.model_fields
        }
        return Passenger(**fields)

    def decrypt(self, passenger: Passenger) -> PassengerRecord:
        cipher = self._cipher()
        fields = {
            field: cipher.decrypt(getattr(passenger, field).encode("ascii")).decode("utf-8")
            for field in PassengerRecord.model_fields
        }
        return PassengerRecord(**fields)
