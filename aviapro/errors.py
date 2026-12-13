from fastapi import HTTPException


def invalid_fields(fields: dict[str, str]) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={
            "message": "Введенные данные не соответствуют требованиям",
            "fields": fields,
        },
    )
