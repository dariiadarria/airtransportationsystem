import { useEffect, useState } from "react";
import { api } from "./api.js";
import { dateInput, formatDate, timeInput } from "./format.js";

const statusNames = {
  scheduled: "Запланирован",
  check_in: "Регистрация",
  delayed: "Задержан",
  departed: "Вылетел",
  cancelled: "Отменён",
};

function FlightNotices() {
  const [notices, setNotices] = useState([]);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      try {
        setNotices(await api("/flight-notices", { signal: controller.signal }));
        setError("");
      } catch (failure) {
        if (failure.name !== "AbortError") setError(failure.message);
      }
    }
    refresh();
    const timer = window.setInterval(refresh, 30000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  if (error) return <p className="muted notice-feed" role="status">Уведомления: {error}</p>;
  if (notices.length === 0) return null;
  return (
    <details className="notice-feed">
      <summary>Уведомления сотрудников ({notices.length})</summary>
      <ul>{notices.map((notice) => <li key={notice.id}>{notice.message}</li>)}</ul>
    </details>
  );
}

function FlightAction({ flight, pending, onStatus, onArchive, onActuals }) {
  const [confirmingArchive, setConfirmingArchive] = useState(false);
  if (flight.archived_at) return null;
  if (flight.status === "departed") return (
    <details className="schedule-action">
      <summary>Фактическое время</summary>
      <form onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        onActuals(flight, { departure: values.get("departure"), arrival: values.get("arrival") || null });
      }}>
        <label><span>Вылет ({flight.origin.code})</span><input type="datetime-local" name="departure" required
          defaultValue={flight.actual_departure?.slice(0, 16) ?? ""} min="1900-01-01T00:00" max="9998-12-31T23:59" /></label>
        <label><span>Прилёт ({flight.destination.code})</span><input type="datetime-local" name="arrival"
          defaultValue={flight.actual_arrival?.slice(0, 16) ?? ""} min="1900-01-01T00:00" max="9998-12-31T23:59" /></label>
        <button type="submit" className="button primary" disabled={pending}>Сохранить время</button>
      </form>
    </details>
  );
  if (flight.status === "cancelled") {
    return confirmingArchive ? (
      <div className="schedule-action" role="group" aria-label="Подтверждение архивирования">
        <p>Перенести отменённый рейс в архив?</p>
        <button type="button" className="button primary" disabled={pending} onClick={() => onArchive(flight)}>Подтвердить архивирование</button>
        <button type="button" className="button secondary" onClick={() => setConfirmingArchive(false)}>Назад</button>
      </div>
    ) : <button type="button" className="button secondary row-button" disabled={pending}
      onClick={() => setConfirmingArchive(true)}>В архив</button>;
  }
  return (
    <details className="schedule-action">
      <summary>Изменить статус</summary>
      <button type="button" className="button primary" disabled={pending} onClick={() => onStatus(flight)}>Отметить вылет</button>
    </details>
  );
}

export function Schedule({ createHref, success, onDismiss, onError }) {
  const [flights, setFlights] = useState(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [openingId, setOpeningId] = useState(null);
  const [archived, setArchived] = useState(false);
  const [actionError, setActionError] = useState("");
  const [registrationMessage, setRegistrationMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api(archived ? "/flights?archived=true" : "/flights", { signal: controller.signal })
      .then(setFlights)
      .catch((failure) => {
        if (failure.name === "AbortError") return;
        setError(failure.message);
        onError(failure);
      });
    return () => controller.abort();
  }, [archived, attempt, onError]);

  const dates = new Set((flights ?? []).map((flight) => dateInput(flight.scheduled_departure)));
  const date = dates.size === 1 ? formatDate([...dates][0]) : "Все даты";

  async function updateFlight(flight, action, method, data, message) {
    setOpeningId(flight.id);
    setRegistrationMessage("");
    setActionError("");
    onDismiss();
    try {
      const updated = await api("/flights/" + flight.id + "/" + action, { method, data });
      setFlights((current) => updated
        ? current.map((item) => item.id === updated.id ? updated : item)
        : current.filter((item) => item.id !== flight.id));
      setRegistrationMessage(message);
      return true;
    } catch (failure) {
      setActionError(failure.message);
      onError(failure);
      return false;
    } finally {
      setOpeningId(null);
    }
  }

  function switchArchive() {
    setFlights(null);
    setError("");
    setActionError("");
    setRegistrationMessage("");
    setArchived((value) => !value);
  }

  function retry() {
    setError("");
    setAttempt((value) => value + 1);
  }

  return (
    <>
      <div className="screen-heading schedule-heading">
        <div>
          <h1>{archived ? "Архив рейсов" : "Расписание рейсов"}</h1>
          <p>{date}<span className="subtitle-divider">/</span>Время местное для каждого аэропорта</p>
        </div>
        <div className="schedule-actions">
          <button type="button" className="button secondary" disabled={openingId !== null} onClick={switchArchive}>{archived ? "К расписанию" : "Архив рейсов"}</button>
          {!archived && <a className="button primary create-button" href={createHref} onClick={onDismiss}>
            <span aria-hidden="true">+</span> Создать рейс
          </a>}
        </div>
      </div>
      {actionError && <p className="alert" role="alert">{actionError}</p>}
      {(success || registrationMessage) && (
        <p className="notice success" role="status">{success || registrationMessage}</p>
      )}
      {error ? (
        <div className="alert" role="alert">
          <span>{error}</span>{" "}
          <button className="button secondary" type="button" onClick={retry}>Повторить</button>
        </div>
      ) : flights === null ? (
        <p className="table-state" role="status">Загрузка расписания…</p>
      ) : (
        <div className="schedule-card">
          <table>
            <thead>
              <tr>
                <th scope="col">Рейс</th>
                <th scope="col">Маршрут</th>
                <th scope="col">Вылет</th>
                <th scope="col">Прилёт</th>
                <th scope="col">Тип ВС</th>
                <th scope="col">Статус</th>
                <th scope="col"><span className="visually-hidden">Действия</span></th>
              </tr>
            </thead>
            <tbody>
              {flights.length === 0 && (
                <tr><td className="table-state" colSpan={7}>{archived ? "В архиве пока нет рейсов." : "В расписании пока нет рейсов."}</td></tr>
              )}
              {flights.map((flight) => (
                <tr key={flight.id}>
                  <th scope="row">{flight.flight_number}</th>
                  <td>{flight.origin.city} → {flight.destination.city}</td>
                  <td>
                    <time dateTime={flight.scheduled_departure}>{timeInput(flight.scheduled_departure)}</time>
                    <span className="table-date">{formatDate(dateInput(flight.scheduled_departure))}</span>
                  </td>
                  <td>
                    <time dateTime={flight.scheduled_arrival}>{timeInput(flight.scheduled_arrival)}</time>
                    <span className="table-date">{formatDate(dateInput(flight.scheduled_arrival))}</span>
                  </td>
                  <td>{flight.aircraft_type.name.replace(/^Airbus /, "")}</td>
                  <td className={`status status-${flight.status}`}>{statusNames[flight.status]}</td>
                  <td>
                    <div className="flight-row-actions">
                      {!archived && flight.status === "scheduled" && new Date(flight.scheduled_departure) > new Date() && (
                        <button
                          type="button"
                          className="button secondary row-button"
                          disabled={openingId !== null}
                          onClick={() => updateFlight(flight, "open-registration", "POST", undefined, "Открыта регистрация на рейс " + flight.flight_number + ".")}
                        >
                          {openingId === flight.id ? "Открытие…" : "Открыть регистрацию"}
                        </button>
                      )}
                      {!archived && flight.status !== "cancelled" && flight.status !== "departed" &&
                        <a className="button secondary row-button" href={"#/schedule/" + flight.id + "/edit"} onClick={onDismiss}>Открыть</a>}
                      {!archived && flight.status !== "departed" &&
                        <a className="button secondary row-button" href={"#/flight-management/" + flight.id}>Управление рейсом</a>}
                      <FlightAction key={flight.status} flight={flight} pending={openingId !== null}
                        onStatus={(item) => updateFlight(item, "status", "PUT", { status: "departed" }, "Статус рейса " + item.flight_number + " обновлён.")}
                        onActuals={(item, data) => updateFlight(item, "actuals", "PUT", data, "Фактическое время рейса " + item.flight_number + " сохранено.")}
                        onArchive={(item) => updateFlight(item, "archive", "POST", undefined, "Рейс " + item.flight_number + " перенесён в архив.")} />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <FlightNotices />
    </>
  );
}
