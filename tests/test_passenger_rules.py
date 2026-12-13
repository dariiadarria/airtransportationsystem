import pytest
from pydantic import ValidationError

from aviapro.passenger_schemas import PassengerDetails


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("full_name", "1234"),
        ("full_name", "Орлова"),
        ("full_name", "Орлова Анна2"),
        ("full_name", "Орлова -Анна"),
        ("full_name", "Орлова " + "А" * 155),
        ("passport_number", "7y8t7v7tvc"),
        ("passport_number", "451812345"),
        ("passport_number", "45181234567"),
        ("passport_number", "45-18 123456"),
        ("passport_number", "４５１８１２３４５６"),
        ("email", "wrong-address"),
        ("email", "anna@example"),
        ("email", "Anna <anna@example.com>"),
        ("email", "a" * 245 + "@example.com"),
        ("phone", "text"),
        ("phone", "+79+00000001"),
        ("phone", "900000001"),
        ("phone", "+19000000001"),
    ],
)
def test_invalid_passenger_fields(field, value):
    details = {
        "full_name": "Орлова Анна Игоревна",
        "passport_number": "45 18 123456",
        "email": "anna@example.com",
        "phone": "+7 900 000-00-01",
    }
    details[field] = value
    with pytest.raises(ValidationError) as error:
        PassengerDetails.model_validate(details)
    assert error.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize(
    ("passport", "phone"),
    [
        ("4518123456", "+79000000001"),
        ("4518 123456", "89000000001"),
        ("45 18 123456", "9000000001"),
        ("45 18 123456", "+7 (900) 000-00-01"),
    ],
)
def test_normalizes_passport_and_russian_phone(passport, phone):
    details = PassengerDetails(
        full_name="Орлова Анна-Мария",
        passport_number=passport,
        email="anna+aviapro@example.com",
        phone=phone,
    )
    assert details.full_name == "Орлова Анна-Мария"
    assert details.passport_number == "4518 123456"
    assert details.phone == "+79000000001"
    assert details.email == "anna+aviapro@example.com"
