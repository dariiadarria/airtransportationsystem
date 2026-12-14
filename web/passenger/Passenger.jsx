import { useEffect, useState } from "react";
import { api } from "../api.js";
import { dateInput, dateLimits, formatDate, timeInput } from "../format.js";
import "./passenger.css";

export const PASSENGER_HOME = "#/passenger";
const BOOKING_ROUTE = /^\/booking\/([A-Z0-9]+)(?:\/(pay|ticket|telegram))?$/;
const FLIGHT_ROUTE = /^\/flight\/(\d+)$/;
const stages = ["Поиск", "Пассажир", "Оплата", "Билет"];
const BUDGET_FARE = 6000;
const PRICE_LIMITS = [BUDGET_FARE, 10000];
const PRICE_DIGITS = /^[0-9]{0,8}$/;
const prices = new Intl.NumberFormat("ru-RU", {
  style: "currency", currency: "RUB", minimumFractionDigits: 0, maximumFractionDigits: 2,
});

function rubles(value) {
  return prices.format(Number(value));
}

function bookingHref(reference, page = "") {
  return `${PASSENGER_HOME}/booking/${reference}${page ? `/${page}` : ""}`;
}

function bookingApi(reference) {
  return `/passenger/bookings/${reference}`;
}

function useData(path, onError) {
  const [state, setState] = useState({ path: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api(path, { signal: controller.signal }).then(
      (data) => setState({ path, data, error: null }),
      (error) => {
        if (error.name === "AbortError") return;
        setState({ path, data: null, error });
        onError(error);
      },
    );
    return () => controller.abort();
  }, [path, attempt, onError]);

  return {
    ...(state.path === path ? state : { data: null, error: null }),
    retry: () => {
      setState({ path: null, data: null, error: null });
      setAttempt((value) => value + 1);
    },
  };
}

function useAction(onError) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);

  async function submit(path, method, data, complete) {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      const result = await api(path, { method, data });
      complete(result);
    } catch (failure) {
      setError(failure);
      onError(failure);
    } finally {
      setPending(false);
    }
  }

  return { pending, error, setError, submit };
}

function LoadState({ resource }) {
  if (resource.error) {
    return (
      <div className="alert" role="alert">
        {resource.error.message}
        <button className="button secondary" onClick={resource.retry}>Повторить</button>
      </div>
    );
  }
  return <p className="table-state" role="status">Загрузка…</p>;
}

function ActionError({ error }) {
  if (!error) return null;
  return <p className="form-error" role="alert">{error.message}</p>;
}

export function PassengerHeader({ route, user, onLogout, pending }) {
  const path = route.split("?")[0];
  const booking = BOOKING_ROUTE.exec(path.slice(PASSENGER_HOME.length));
  const active = path.includes("/flight/") ? 1 : booking ? (booking[2] === "ticket" || booking[2] === "telegram" ? 3 : 2) : 0;
  const logout = (
    <button className="button secondary" type="button" onClick={onLogout} disabled={pending}>
      {pending ? "Выход…" : "Выйти"}
    </button>
  );
  return (
    <header className="header passenger-header">
      <div className="passenger-width passenger-header-inner">
        <a className="brand" href={PASSENGER_HOME}>АвиаПро</a>
        <ol className="purchase-steps" aria-label="Этапы покупки">
          {stages.map((label, index) => (
            <li key={label} aria-current={index === active ? "step" : undefined}>
              <span>{String(index + 1).padStart(2, "0")}</span> {label}
            </li>
          ))}
        </ol>
        <div className="passenger-header-actions">
          <a className="button secondary" href={PASSENGER_HOME + "/tickets"}>Мои билеты</a>
          {path === PASSENGER_HOME ? (
            <details className="passenger-menu">
              <summary className="button secondary">
                {user.full_name === user.login ? "Пассажир" : user.full_name} <span aria-hidden="true">▾</span>
              </summary>
              {logout}
            </details>
          ) : logout}
        </div>
      </div>
    </header>
  );
}

function FlightSearch({ criteria, onError }) {
  const catalog = useData("/passenger/catalog", onError);
  const [error, setError] = useState("");
  const [invalid, setInvalid] = useState({});
  const previousFare = criteria.get("max_fare") ?? "";
  const previousDay = criteria.get("day") ?? "";
  const [day, setDay] = useState(previousDay.length === 10 ? previousDay : "");
  const [priceChoice, setPriceChoice] = useState(() => {
    if (!previousFare) return "";
    return PRICE_LIMITS.includes(Number(previousFare)) ? String(Number(previousFare)) : "custom";
  });
  const [customFare, setCustomFare] = useState(
    PRICE_DIGITS.test(previousFare) ? previousFare : "",
  );
  if (!catalog.data) return <LoadState resource={catalog} />;

  function submit(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const fields = {
      origin_code: !values.origin_code,
      destination_code: !values.destination_code,
      day: !event.currentTarget.elements.namedItem("day").validity.valid,
    };
    if (Object.values(fields).some(Boolean)) {
      setInvalid(fields);
      setError("Выбери аэропорты и дату вылета.");
      return;
    }
    if (values.origin_code === values.destination_code) {
      setInvalid({ destination_code: true });
      setError("Аэропорты вылета и прилёта должны отличаться.");
      return;
    }
    const customInput = event.currentTarget.elements.namedItem("max_fare");
    if (priceChoice === "custom" && (!customInput.validity.valid || Number(customFare) < 1)) {
      setInvalid({ max_fare: true });
      setError("Укажи предел стоимости в целых рублях больше нуля.");
      customInput.focus();
      return;
    }
    const maxFare = priceChoice === "custom" ? values.max_fare : priceChoice;
    if (maxFare) values.max_fare = maxFare;
    else delete values.max_fare;
    window.location.hash = `${PASSENGER_HOME}/results?${new URLSearchParams(values)}`;
  }

  function airport(name, label) {
    return (
      <label className="field">
        <span>{label}</span>
        <select name={name} aria-label={label} defaultValue={criteria.get(name) || ""} aria-invalid={Boolean(invalid[name])} required>
          <option value="">Выбери аэропорт</option>
          {catalog.data.airports.map((option) => (
            <option key={option.code} value={option.code}>{option.city} · {option.code}</option>
          ))}
        </select>
      </label>
    );
  }

  return (
    <>
      <section className="search-hero">
        <div><h1>Куда полетим?</h1><p>Прямые рейсы по России</p></div>
        <div className="search-photo" aria-hidden="true" />
      </section>
      <form className="passenger-card search-form" onSubmit={submit} noValidate>
        <div className="search-fields">
          {airport("origin_code", "Откуда")}
          {airport("destination_code", "Куда")}
          <label className="field">
            <span>Дата вылета</span>
            <input
              name="day"
              type="date"
              aria-invalid={Boolean(invalid.day)}
              {...dateLimits}
              value={day}
              onChange={(event) => {
                const { value } = event.currentTarget;
                if (value.length <= 10) setDay(value);
              }}
              required
            />
          </label>
          <div className="price-fields">
            <label className="field">
              <span>Цена билета</span>
              <select aria-label="Цена билета" value={priceChoice} onChange={(event) => {
                setPriceChoice(event.target.value);
                setInvalid({});
                setError("");
              }}>
                <option value="">Любая цена</option>
                {PRICE_LIMITS.map((limit) => <option key={limit} value={limit}>До {rubles(limit)}</option>)}
                <option value="custom">Указать сумму</option>
              </select>
            </label>
            {priceChoice === "custom" && (
              <label className="field">
                <span>Максимальная цена, ₽</span>
                <input
                  name="max_fare"
                  type="text"
                  inputMode="numeric"
                  aria-invalid={Boolean(invalid.max_fare)}
                  pattern="[0-9]+"
                  required
                  value={customFare}
                  onChange={(event) => {
                    const value = event.currentTarget.value;
                    if (PRICE_DIGITS.test(value)) {
                      setCustomFare(value);
                      setInvalid((current) => ({ ...current, max_fare: false }));
                      setError("");
                    }
                  }}
                />
              </label>
            )}
          </div>
        </div>
        {error && <p className="form-error" role="alert">Введенные данные не соответствуют требованиям. {error}</p>}
        <div className="search-actions">
          <span>В одну сторону · 1 пассажир · Эконом</span>
          <button type="submit" className="button primary">Найти рейсы <span aria-hidden="true">→</span></button>
        </div>
      </form>
    </>
  );
}

function Results({ criteria, onError, notice }) {
  const query = criteria.toString();
  const results = useData(`/passenger/flights?${query}`, onError);
  const catalog = useData("/passenger/catalog", onError);
  const [budgetOnly, setBudgetOnly] = useState(false);
  const airports = catalog.data?.airports ?? [];
  const city = (name) => {
    const code = criteria.get(name);
    return airports.find((airport) => airport.code === code)?.city ?? code;
  };
  if (!results.data) return <LoadState resource={results} />;

  const filtered = budgetOnly ? results.data.filter(({ fare }) => Number(fare) <= BUDGET_FARE) : results.data;
  const day = criteria.get("day");
  const maxFare = criteria.get("max_fare");

  return (
    <>
      {notice && <p role="status" className="notice success">{notice}</p>}
      <div className="results-heading">
        <div>
          <h1>{city("origin_code")} <span className="route-arrow">→</span> {city("destination_code")}</h1>
          <p>{formatDate(day)} <span>/</span> {maxFare ? `До ${rubles(maxFare)}` : "Любая цена"} <span>/</span> 1 пассажир</p>
        </div>
        <div className="result-actions">
          <label><input type="checkbox" checked={budgetOnly} onChange={(event) => setBudgetOnly(event.target.checked)} /> До {rubles(BUDGET_FARE)}</label>
          <a className="button white" href={`${PASSENGER_HOME}?${query}`}>Изменить поиск</a>
        </div>
      </div>
      {filtered.length === 0 && <p className="passenger-card passenger-empty" role="status">По заданным параметрам доступных рейсов нет.</p>}
      <div className="flight-results">
        {filtered.map((flight) => (
          <article className="passenger-card flight-result" key={flight.id}>
            <div>
              <strong className="flight-number">{flight.flight_number}</strong>
              <span className={flight.available_seats === 1 ? "last-seat" : "muted"}>{flight.available_seats === 1 ? "Последнее место" : "Эконом"}</span>
            </div>
            <div><strong>{timeInput(flight.scheduled_departure)}</strong><span>{flight.origin.city}</span></div>
            <div className="direct-flight">Без пересадок</div>
            <div><strong>{timeInput(flight.scheduled_arrival)}</strong><span>{flight.destination.city}</span></div>
            <strong className="result-fare">{rubles(flight.fare)}</strong>
            <a className="button primary" href={`${PASSENGER_HOME}/flight/${flight.id}?${query}`}>Забронировать</a>
          </article>
        ))}
      </div>
    </>
  );
}

function FlightSummary({ flight, fare }) {
  return (
    <aside className="flight-summary">
      <p>{flight.flight_number} <span>/</span> Эконом</p>
      <h2>{formatDate(dateInput(flight.scheduled_departure))}</h2>
      <dl>
        <div><dt>{timeInput(flight.scheduled_departure)}</dt><dd>{flight.origin.city}</dd></div>
        <div><dt>{timeInput(flight.scheduled_arrival)}</dt><dd>{flight.destination.city}</dd></div>
      </dl>
      <div className="flight-total"><span>Итого</span><strong>{rubles(fare)}</strong></div>
    </aside>
  );
}

const completeName = /^\p{L}+(?:[-'’]\p{L}+)*(?: +\p{L}+(?:[-'’]\p{L}+)*)+$/u;
const tenDigits = /^[0-9]{10}$/;
const digitsInput = /^[0-9]*$/;

const passengerFields = [
  {
    name: "full_name",
    label: "Фамилия, имя, отчество",
    autoComplete: "name",
    input: /^[\p{L} '’-]*$/u,
    maxLength: 160,
    valid: (value) => completeName.test(value.trim()),
    message: "Введите фамилию и имя буквами. Отчество укажите при наличии.",
  },
  {
    name: "passport_number",
    label: "Серия и номер паспорта",
    autoComplete: "off",
    input: digitsInput,
    inputMode: "numeric",
    maxLength: 10,
    placeholder: "4 цифры серии и 6 цифр номера",
    valid: (value) => tenDigits.test(value),
    message: "Укажите 4 цифры серии и 6 цифр номера паспорта РФ.",
  },
  {
    name: "phone",
    label: "Номер телефона",
    autoComplete: "tel-national",
    input: digitsInput,
    inputMode: "numeric",
    maxLength: 10,
    prefix: "+7",
    placeholder: "9000000001",
    valid: (value) => tenDigits.test(value),
    message: "Укажите 10 цифр российского номера после +7.",
  },
  {
    name: "email",
    label: "Электронная почта",
    autoComplete: "email",
    type: "email",
    input: /^[a-zA-Z0-9.!#$%&'*+\/=?^_\x60{|}~@-]*$/,
    maxLength: 254,
    valid: (value, field) => field.validity.valid && value.split("@").at(-1).includes("."),
    message: "Укажите адрес электронной почты, например anna@example.com.",
  },
];

function profileValue(field, profile) {
  const value = profile?.[field.name] ?? "";
  if (field.name === "passport_number") {
    const digits = value.replace(/ /g, "");
    return tenDigits.test(digits) ? digits : "";
  }
  if (field.name === "phone") {
    const digits = value.replace(/[ ()-]/g, "").replace(/^(?:\+7|[78])(?=[0-9]{10}$)/, "");
    return tenDigits.test(digits) ? digits : "";
  }
  return value;
}

function PassengerForm({ flightId, criteria, onError }) {
  const flight = useData(`/passenger/flights/${flightId}`, onError);
  const catalog = useData("/passenger/catalog", onError);
  const action = useAction(onError);
  const [edits, setEdits] = useState({});
  const back = `${PASSENGER_HOME}/results?${criteria}`;
  if (!flight.data && flight.error?.status === 409) {
    return <p className="alert" role="alert">{flight.error.message} <a className="button secondary" href={back}>К рейсам</a></p>;
  }
  if (!flight.data || !catalog.data) return <LoadState resource={!flight.data ? flight : catalog} />;

  function reserve(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    const invalid = passengerFields.filter(({ name, valid }) => !valid(values[name], form.elements.namedItem(name)));
    if (invalid.length) {
      action.setError({
        message: "Введенные данные не соответствуют требованиям",
        fields: Object.fromEntries(invalid.map(({ name, message }) => [name, message])),
      });
      form.elements.namedItem(invalid[0].name).focus();
      return;
    }
    const payload = { ...values, phone: "+7" + values.phone, flight_id: Number(flightId) };
    action.submit("/passenger/bookings", "POST", payload, (booking) => {
      window.location.hash = bookingHref(booking.reference, booking.ticket ? "ticket" : "");
    });
  }

  return (
    <>
      <div className="passenger-heading">
        <h1>Данные пассажира</h1>
        <p>Укажи данные как в паспорте. Билет придёт на электронную почту.</p>
      </div>
      <div className="booking-layout">
        <form className="passenger-card passenger-form" onSubmit={reserve} noValidate>
          <fieldset disabled={action.pending}>
            <div className="personal-fields">
              {passengerFields.map((field) => {
                const { name, label, prefix } = field;
                const error = action.error?.fields?.[name];
                return (
                  <label key={name} className="field">
                    <span>{label}</span>
                    <span className={prefix ? "contact-with-prefix" : undefined}>
                      {prefix && <span aria-hidden="true">{prefix}</span>}
                      <input
                        name={name}
                        aria-label={label}
                        type={field.type ?? "text"}
                        inputMode={field.inputMode}
                        autoComplete={field.autoComplete}
                        placeholder={field.placeholder}
                        value={edits[name] ?? profileValue(field, catalog.data.details)}
                        aria-invalid={Boolean(error)}
                        aria-describedby={error ? "passenger-error-" + name : undefined}
                        onChange={(event) => {
                          const value = event.currentTarget.value;
                          if (value.length <= field.maxLength && field.input.test(value)) {
                            setEdits((current) => ({ ...current, [name]: value }));
                          }
                        }}
                        required
                      />
                    </span>
                    {error && <span className="field-error" id={"passenger-error-" + name}>{error}</span>}
                  </label>
                );
              })}
            </div>
            {catalog.data.details && <p className="muted profile-caption">Данные из профиля пассажира</p>}
            <ActionError error={action.error} />
            <div className="booking-actions">
              <a className="button secondary" href={back}>К рейсам</a>
              <button type="submit" className="button primary">Подтвердить бронь</button>
            </div>
          </fieldset>
        </form>
        <FlightSummary flight={flight.data} fare={flight.data.fare} />
      </div>
    </>
  );
}

function backToResults(flight) {
  const query = new URLSearchParams({
    origin_code: flight.origin.code,
    destination_code: flight.destination.code,
    day: dateInput(flight.scheduled_departure),
  });
  return `${PASSENGER_HOME}/results?${query}`;
}

function useCancel(booking, onError, onNotice) {
  const action = useAction(onError);
  return {
    ...action,
    cancel: () => action.submit(`${bookingApi(booking.reference)}/cancel`, "POST", undefined, () => {
      onNotice("Бронирование отменено. Место освобождено.");
      window.location.hash = backToResults(booking.flight);
    }),
  };
}

function BookingReview({ booking, onError, onNotice }) {
  const action = useCancel(booking, onError, onNotice);
  return (
    <>
      <div className="passenger-heading">
        <h1>Проверь бронирование</h1>
        <p>{booking.flight.origin.city} → {booking.flight.destination.city} <span>/</span> {formatDate(dateInput(booking.flight.scheduled_departure))}</p>
      </div>
      <div className="booking-layout">
        <section className="passenger-card passenger-form booking-review">
          <div className="booking-heading">
            <h2>Бронь {booking.reference}</h2>
            <span className="awaiting">Ожидает оплаты</span>
          </div>
          <strong>{booking.passenger.full_name}</strong>
          <p>Паспорт {booking.passenger.passport_number} <span>·</span> {booking.passenger.phone}</p>
          <p>Отправим билет на {booking.passenger.email}</p>
          <ActionError error={action.error} />
          <div className="booking-actions">
            <button type="button" className="button secondary" onClick={action.cancel} disabled={action.pending}>Отменить бронь</button>
            <a className="button primary" href={bookingHref(booking.reference, "pay")}>Оплатить</a>
          </div>
        </section>
        <FlightSummary flight={booking.flight} fare={booking.fare} />
      </div>
    </>
  );
}

function Payment({ booking, onError, onNotice }) {
  const payment = useAction(onError);
  const cancellation = useCancel(booking, onError, onNotice);
  const pending = payment.pending || cancellation.pending;

  function submit(event) {
    event.preventDefault();
    const method = new FormData(event.currentTarget).get("method");
    payment.submit(`${bookingApi(booking.reference)}/pay`, "POST", { method }, () => {
      window.location.hash = bookingHref(booking.reference, "ticket");
    });
  }

  return (
    <form className="passenger-card payment-card" onSubmit={submit}>
      <p className="payment-label">Оплата билета</p>
      <h1>К оплате {rubles(booking.fare)}</h1>
      <fieldset disabled={pending}>
        <legend>Способ оплаты</legend>
        <div className="payment-methods">
          <label><input type="radio" name="method" value="demo-approved" defaultChecked /> Мир •••• 4242</label>
          <label><input type="radio" name="method" value="demo-declined" /> Мир •••• 0518</label>
        </div>
        <ActionError error={payment.error || cancellation.error} />
        <div className="payment-actions">
          <button className="button primary" type="submit">{payment.pending ? "Обработка…" : `Оплатить ${rubles(booking.fare)}`}</button>
          <a className="text-link" href={bookingHref(booking.reference)}>Вернуться к брони</a>
        </div>
        {(payment.error || cancellation.error) && (
          <button type="button" className="button secondary cancel-payment" onClick={cancellation.cancel}>Отменить бронь</button>
        )}
      </fieldset>
    </form>
  );
}

const emailMessages = {
  sent: "Билет отправлен на",
  failed: "Не удалось отправить билет на",
  not_configured: "Отправка билетов по email пока не настроена.",
  pending: "Билет готов к отправке на",
};

function ElectronicTicket({ booking, onError }) {
  const [current, setCurrent] = useState(booking);
  const email = useAction(onError);
  const { flight, passenger, ticket } = current;
  const path = `/api${bookingApi(booking.reference)}`;
  const emailStatus = ticket.email_status;
  const telegram = bookingHref(booking.reference, "telegram");
  return (
    <>
      <div className="passenger-heading">
        <h1>Электронный билет</h1>
        <p>Оплачено <span>·</span> {emailMessages[emailStatus]} {emailStatus !== "not_configured" && passenger.email}</p>
        <ActionError error={email.error} />
        {flight.status === "cancelled" && <p className="alert" role="status">Рейс отменён. Обратись к авиакомпании для подбора рейса или возврата.</p>}
        {flight.estimated_departure && <p className="notice" role="status">Расчётное время вылета {formatDate(dateInput(flight.estimated_departure))} в {timeInput(flight.estimated_departure)}.</p>}
      </div>
      <article className="passenger-card ticket-card">
        <div className="ticket-main">
          <div className="ticket-meta">
            <strong>{flight.flight_number}</strong>
            <span>{formatDate(dateInput(flight.scheduled_departure))}</span>
            <span>Эконом · Бронь {booking.reference} · Место {current.seat_number}</span>
          </div>
          <div className="ticket-route">
            <div><strong>{timeInput(flight.scheduled_departure)}</strong><span>{flight.origin.city}</span></div>
            <p>Прямой рейс <span>→</span></p>
            <div><strong>{timeInput(flight.scheduled_arrival)}</strong><span>{flight.destination.city}</span></div>
          </div>
          <div className="ticket-passenger"><strong>{passenger.full_name}</strong><strong>{rubles(booking.fare)}</strong></div>
        </div>
        <div className="ticket-code">
          <img alt="QR-код электронного билета" width="168" height="168" src={`${path}/ticket.svg`} />
          <strong>Билет № {ticket.ticket_number}</strong>
        </div>
      </article>
      {current.demo_sms?.length > 0 && (
        <details className="passenger-card ticket-details" open>
          <summary>Входящие SMS</summary>
          <ul>{current.demo_sms.map((message, index) => <li key={index}>{message}</li>)}</ul>
        </details>
      )}
      <details className="passenger-card ticket-details">
        <summary>Детали перелёта</summary>
        <p>{flight.origin.city} · {flight.origin.code} → {flight.destination.city} · {flight.destination.code}</p>
        <p>Вылет {formatDate(dateInput(flight.scheduled_departure))} в {timeInput(flight.scheduled_departure)}. Прилёт {formatDate(dateInput(flight.scheduled_arrival))} в {timeInput(flight.scheduled_arrival)}.</p>
      </details>
      <div className="ticket-actions">
        <a className="button white" href={`${path}/ticket.pdf`}>Скачать PDF</a>
        <a className="button white" href={telegram}>Посмотреть статус в Telegram</a>
        {(emailStatus === "failed" || emailStatus === "pending") && (
          <button className="button white" type="button" disabled={email.pending} onClick={() => email.submit(`${bookingApi(booking.reference)}/email`, "POST", undefined, setCurrent)}>Отправить билет на email</button>
        )}
        <a className="button white new-search" href={PASSENGER_HOME}>Новый поиск</a>
      </div>
    </>
  );
}

function TelegramScreen({ booking, onError }) {
  const status = useData(`${bookingApi(booking.reference)}/telegram`, onError);
  if (!status.data) return <LoadState resource={status} />;
  return (
    <>
      <section className={`passenger-card telegram-card${status.data.url ? "" : " telegram-unavailable"}`}>
        {status.data.url && <img src={`/api${bookingApi(booking.reference)}/telegram.svg`} width="250" height="250" alt="QR-код для открытия Telegram-бота" />}
        <div>
          <h1>Статус рейса в Telegram</h1>
          {status.data.url ? (
            <>
              <p>Отсканируй QR-код камерой телефона или открой бота по ссылке.</p>
              <p>Нажми «Начать» или отправь /start, затем введи номер билета.</p>
            </>
          ) : <p role="status">Telegram-бот пока не подключён. После подключения обнови статус.</p>}
          <strong className="telegram-number">Билет № {booking.ticket.ticket_number}</strong>
          {status.data.url ? (
            <a className="button primary" href={status.data.url} target="_blank" rel="noopener noreferrer">Открыть бота</a>
          ) : <button className="button secondary" onClick={status.retry}>Проверить подключение</button>}
        </div>
      </section>
      <a className="button primary telegram-back" href={bookingHref(booking.reference, "ticket")}>Вернуться к билету</a>
    </>
  );
}

function CurrentBooking({ reference, page, onError, onNotice }) {
  const resource = useData(bookingApi(reference), onError);
  if (!resource.data) return <LoadState resource={resource} />;
  const booking = resource.data;
  if (booking.status === "cancelled") {
    return <p className="alert" role="status">Бронирование отменено. <a className="button white" href={backToResults(booking.flight)}>К рейсам</a></p>;
  }
  if (booking.ticket) {
    return page === "telegram"
      ? <TelegramScreen booking={booking} onError={onError} />
      : <ElectronicTicket key={booking.reference} booking={booking} onError={onError} />;
  }
  return page === "pay"
    ? <Payment booking={booking} onError={onError} onNotice={onNotice} />
    : <BookingReview booking={booking} onError={onError} onNotice={onNotice} />;
}

function PurchasedTickets({ onError }) {
  const resource = useData("/passenger/tickets", onError);
  return (
    <>
      <div className="passenger-heading"><h1>Мои билеты</h1></div>
      {!resource.data ? <LoadState resource={resource} /> : resource.data.length ? (
        <ul className="passenger-card ticket-details">
          {resource.data.map(({ reference, ticket_number, flight }) => (
            <li key={reference}>
              <p>{flight.flight_number} · {flight.origin.city} → {flight.destination.city} · {formatDate(dateInput(flight.scheduled_departure))}</p>
              <a className="button secondary" href={bookingHref(reference, "ticket")}>Открыть билет № {ticket_number}</a>
            </li>
          ))}
        </ul>
      ) : <p className="notice">У вас пока нет купленных билетов.</p>}
    </>
  );
}

export function PassengerWorkspace({ route, onError }) {
  const [notice, setNotice] = useState("");
  const [path, query] = route.slice(PASSENGER_HOME.length).split("?");
  const criteria = new URLSearchParams(query);
  const flight = FLIGHT_ROUTE.exec(path);
  const booking = BOOKING_ROUTE.exec(path);

  if (flight) return <PassengerForm key={flight[1]} flightId={flight[1]} criteria={criteria} onError={onError} />;
  if (booking) return <CurrentBooking key={`${booking[1]}/${booking[2] ?? ""}`} reference={booking[1]} page={booking[2]} onError={onError} onNotice={setNotice} />;
  if (path === "/tickets") return <PurchasedTickets onError={onError} />;
  if (path === "/results" && criteria.has("day")) return <Results key={query} criteria={criteria} onError={onError} notice={notice} />;
  return <FlightSearch key={query ?? "search"} criteria={criteria} onError={onError} />;
}
