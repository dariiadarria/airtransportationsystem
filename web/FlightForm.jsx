import { useEffect, useState } from "react";
import { api } from "./api.js";
import { dateInput, dateLimits, formatDate, timeInput } from "./format.js";

const emptyForm = {
  flight_number: "",
  origin_code: "",
  destination_code: "",
  departure_date: "",
  departure_time: "",
  arrival_date: "",
  arrival_time: "",
  aircraft_type_id: "",
  fare: "",
};

const requiredMessages = {
  flight_number: "Введите номер рейса.",
  origin_code: "Выберите аэропорт вылета.",
  destination_code: "Выберите аэропорт прилёта.",
  departure_date: "Укажите дату вылета.",
  departure_time: "Укажите время вылета.",
  arrival_date: "Укажите дату прилёта.",
  arrival_time: "Укажите время прилёта.",
  aircraft_type_id: "Выберите тип воздушного судна.",
};

const validationMessage = "Введенные данные не соответствуют требованиям";
const fareInput = /^[0-9]{0,8}(?:[.,][0-9]{0,2})?$/;
const fareValue = /^(?:[0-9]{1,8}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/;

const dateFields = [
  ["departure_date", "Дата вылета", "date", "scheduled_departure"],
  ["departure_time", "Время вылета", "time", "scheduled_departure"],
  ["arrival_date", "Дата прилёта", "date", "scheduled_arrival"],
  ["arrival_time", "Время прилёта", "time", "scheduled_arrival"],
];

function Field({ name, label, error, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {error && <span className="field-error" id={`error-${name}`}>{error}</span>}
    </label>
  );
}

function initialValues(flight) {
  if (!flight) return { ...emptyForm };
  return {
    flight_number: flight.flight_number,
    origin_code: flight.origin.code,
    destination_code: flight.destination.code,
    departure_date: dateInput(flight.scheduled_departure),
    departure_time: timeInput(flight.scheduled_departure),
    arrival_date: dateInput(flight.scheduled_arrival),
    arrival_time: timeInput(flight.scheduled_arrival),
    aircraft_type_id: String(flight.aircraft_type.id),
    fare: flight.fare ?? "",
  };
}

export function FlightForm({ flightId, onSaved, onError, scheduleHref }) {
  const editing = Boolean(flightId);
  const [catalog, setCatalog] = useState(null);
  const [flight, setFlight] = useState(null);
  const [values, setValues] = useState(emptyForm);
  const [fieldErrors, setFieldErrors] = useState({});
  const [loadError, setLoadError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [saveError, setSaveError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([
      api("/schedule/catalog", options),
      editing ? api(`/flights/${flightId}`, options) : null,
    ])
      .then(([loadedCatalog, loadedFlight]) => {
        setCatalog(loadedCatalog);
        setFlight(loadedFlight);
        setValues(initialValues(loadedFlight));
      })
      .catch((failure) => {
        if (failure.name === "AbortError") return;
        setLoadError(failure.message);
        onError(failure);
      });
    return () => controller.abort();
  }, [editing, flightId, loadAttempt, onError]);

  function fieldProps(name, errorKey = name) {
    const error = fieldErrors[name] ?? fieldErrors[errorKey];
    return {
      name,
      value: values[name],
      required: true,
      "aria-invalid": Boolean(error),
      "aria-describedby": error ? `error-${name}` : undefined,
      onChange: (event) => {
        const { type, value } = event.currentTarget;
        if ((name === "fare" && !fareInput.test(value)) || (type === "date" && value.length > 10)) return;
        setValues((current) => ({ ...current, [name]: value }));
        setFieldErrors((current) => ({ ...current, [name]: undefined, [errorKey]: undefined }));
      },
    };
  }

  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const invalid = Object.fromEntries(
      Object.entries(requiredMessages).filter(([name]) => (
        !values[name].trim() || !form.elements.namedItem(name).validity.valid
      )),
    );
    const fare = values.fare.replace(",", ".");
    if (fare && (!fareValue.test(fare) || Number(fare) <= 0)) {
      invalid.fare = "Укажите положительный тариф с точностью до копеек.";
    }
    if (Object.keys(invalid).length > 0) {
      setFieldErrors(invalid);
      setSaveError(validationMessage);
      return;
    }
    setPending(true);
    setSaveError("");
    setFieldErrors({});
    const data = {
      flight_number: values.flight_number,
      origin_code: values.origin_code,
      destination_code: values.destination_code,
      aircraft_type_id: Number(values.aircraft_type_id),
      fare: fare || null,
      scheduled_departure: `${values.departure_date}T${values.departure_time}`,
      scheduled_arrival: `${values.arrival_date}T${values.arrival_time}`,
    };
    try {
      const updated = await api(editing ? `/flights/${flightId}` : "/flights", {
        method: editing ? "PUT" : "POST",
        data,
      });
      onSaved(updated, editing);
    } catch (failure) {
      setSaveError(failure.message);
      setFieldErrors(failure.fields ?? {});
      onError(failure);
    } finally {
      setPending(false);
    }
  }

  function airportField(name, label) {
    return (
      <Field name={name} label={label} error={fieldErrors[name]}>
        <select {...fieldProps(name)}>
          <option value="">Выберите аэропорт</option>
          {catalog.airports.map((airport) => (
            <option key={airport.code} value={airport.code}>{airport.city} · {airport.code}</option>
          ))}
        </select>
      </Field>
    );
  }

  const title = editing ? `Редактировать рейс${flight ? ` ${flight.flight_number}` : ""}` : "Создать рейс";

  return (
    <>
      <div className="screen-heading">
        <h1>{title}</h1>
        {flight ? (
          <p>{flight.origin.city} → {flight.destination.city}<span className="subtitle-divider">/</span>{formatDate(dateInput(flight.scheduled_departure))}</p>
        ) : (
          <p>Выберите данные рейса из справочника. Время указано для каждого аэропорта по местному часовому поясу.</p>
        )}
      </div>
      {loadError ? (
        <div className="alert" role="alert">
          {loadError}{" "}
          <button type="button" className="button secondary" onClick={() => {
            setLoadError("");
            setLoadAttempt((attempt) => attempt + 1);
          }}>Повторить</button>
          <a className="button secondary" href={scheduleHref}>К расписанию</a>
        </div>
      ) : catalog === null ? (
        <p className="table-state" role="status">Загрузка данных рейса…</p>
      ) : (
        <form className="flight-form" onSubmit={submit} aria-label={title} noValidate>
          <fieldset disabled={pending}>
            <div className="form-grid">
              <Field name="flight_number" label="Номер рейса" error={fieldErrors.flight_number}>
                <input {...fieldProps("flight_number")} placeholder="АС 204" maxLength={20} autoComplete="off" />
              </Field>
              {airportField("origin_code", "Аэропорт вылета")}
              {airportField("destination_code", "Аэропорт прилёта")}
              {dateFields.map(([name, label, type, errorKey]) => (
                <Field key={name} name={name} label={label} error={fieldErrors[name] ?? fieldErrors[errorKey]}>
                  <input {...fieldProps(name, errorKey)} type={type} {...(type === "date" ? dateLimits : { step: 60 })} />
                </Field>
              ))}
              <Field name="aircraft_type_id" label="Тип воздушного судна" error={fieldErrors.aircraft_type_id}>
                <select {...fieldProps("aircraft_type_id")}>
                  <option value="">Выберите тип ВС</option>
                  {catalog.aircraft_types.map((type) => (
                    <option key={type.id} value={type.id}>{type.name}</option>
                  ))}
                </select>
              </Field>
              <Field name="fare" label="Тариф, ₽" error={fieldErrors.fare}>
                <input {...fieldProps("fare")} required={false} type="text" inputMode="decimal" placeholder="Для продажи билетов" />
              </Field>
            </div>
            {saveError && <p className="form-error" role="alert">{saveError}</p>}
            <div className="form-actions">
              <button type="submit" className="button primary">{pending ? "Сохранение…" : "Сохранить"}</button>
              <a className="button secondary" href={scheduleHref}>Отмена</a>
            </div>
          </fieldset>
        </form>
      )}
    </>
  );
}
