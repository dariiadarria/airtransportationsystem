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

export function Schedule({ createHref, success, onDismiss, onError }) {
  const [flights, setFlights] = useState(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [openingId, setOpeningId] = useState(null);
  const [registrationMessage, setRegistrationMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api("/flights", { signal: controller.signal })
      .then(setFlights)
      .catch((failure) => {
        if (failure.name === "AbortError") return;
        setError(failure.message);
        onError(failure);
      });
    return () => controller.abort();
  }, [attempt, onError]);

  const dates = new Set((flights ?? []).map((flight) => dateInput(flight.scheduled_departure)));
  const date = dates.size === 1 ? formatDate([...dates][0]) : "Все даты";

  async function openRegistration(flight) {
    setOpeningId(flight.id);
    setRegistrationMessage("");
    setError("");
    onDismiss();
    try {
      const updated = await api(`/flights/${flight.id}/open-registration`, { method: "POST" });
      setFlights((current) => current.map((item) => item.id === updated.id ? updated : item));
      setRegistrationMessage(`Открыта регистрация на рейс ${updated.flight_number}.`);
    } catch (failure) {
      setError(failure.message);
      onError(failure);
    } finally {
      setOpeningId(null);
    }
  }

  function retry() {
    setError("");
    setAttempt((value) => value + 1);
  }

  return (
    <>
      <div className="screen-heading schedule-heading">
        <div>
          <h1>Расписание рейсов</h1>
          <p>{date}<span className="subtitle-divider">/</span>Время местное для каждого аэропорта</p>
        </div>
        <a className="button primary create-button" href={createHref} onClick={onDismiss}>
          <span aria-hidden="true">+</span> Создать рейс
        </a>
      </div>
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
                <tr><td className="table-state" colSpan={7}>В расписании пока нет рейсов.</td></tr>
              )}
              {flights.map((flight) => (
                <tr key={flight.id}>
                  <th scope="row">{flight.flight_number}</th>
                  <td>{flight.origin.city} → {flight.destination.city}</td>
                  <td>
                    <time dateTime={flight.scheduled_departure}>{timeInput(flight.scheduled_departure)}</time>
                    {dates.size > 1 && <span className="table-date">{formatDate(dateInput(flight.scheduled_departure))}</span>}
                  </td>
                  <td>
                    <time dateTime={flight.scheduled_arrival}>{timeInput(flight.scheduled_arrival)}</time>
                    {dateInput(flight.scheduled_arrival) !== dateInput(flight.scheduled_departure) && (
                      <span className="table-date">{formatDate(dateInput(flight.scheduled_arrival))}</span>
                    )}
                  </td>
                  <td>{flight.aircraft_type.name.replace(/^Airbus /, "")}</td>
                  <td className={`status status-${flight.status}`}>{statusNames[flight.status]}</td>
                  <td>
                    <div className="flight-row-actions">
                      {flight.status === "scheduled" && new Date(flight.scheduled_departure) > new Date() && (
                        <button
                          type="button"
                          className="button secondary row-button"
                          disabled={openingId !== null}
                          onClick={() => openRegistration(flight)}
                        >
                          {openingId === flight.id ? "Открытие…" : "Открыть регистрацию"}
                        </button>
                      )}
                      <a className="button secondary row-button" href={`#/schedule/${flight.id}/edit`} onClick={onDismiss}>
                        Открыть
                      </a>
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
