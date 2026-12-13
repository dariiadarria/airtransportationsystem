import { useEffect, useState } from "react";
import { api } from "../api.js";
import { dateInput, formatDate, timeInput } from "../format.js";
import "./checkin.css";

export const CHECKIN_HOME = "#/registration";
const flightsApi = "/check-in/flights";
const manifestHref = (flightId) => CHECKIN_HOME + "/flights/" + flightId;
const manifestApi = (flightId) => flightsApi + "/" + flightId + "/passengers";
const caseHref = (flightId, ticket, step) => manifestHref(flightId) + "/passengers/" + ticket + "/" + step;
const progress = {
  ticketed: ["Билет оформлен", "seat"],
  seated: ["Место назначено", "baggage"],
  checked_in: ["Зарегистрирован", "done"],
};

function useData(path, onError) {
  const [result, setResult] = useState({ data: null, error: "" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api(path, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setResult({ data, error: "" });
    }).catch((failure) => {
      if (controller.signal.aborted) return;
      setResult({ data: null, error: failure.message });
      onError(failure);
    });
    return () => controller.abort();
  }, [path, attempt, onError]);
  return {
    ...result,
    retry() {
      setResult({ data: null, error: "" });
      setAttempt((value) => value + 1);
    },
  };
}

function useAction(onError) {
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState(null);

  async function run(action) {
    if (pending) return;
    setPending(true);
    setFailure(null);
    try {
      return await action();
    } catch (error) {
      setFailure(error);
      onError(error);
    } finally {
      setPending(false);
    }
  }

  return { pending, failure, run, clear: () => setFailure(null) };
}

function Heading({ title, children }) {
  return <div className="screen-heading"><h1>{title}</h1>{children && <p>{children}</p>}</div>;
}

function DataState({ resource }) {
  if (resource.error) return (
    <div className="alert" role="alert">
      {resource.error}{" "}
      <button className="button secondary" type="button" onClick={resource.retry}>Повторить</button>
    </div>
  );
  return <p className="table-state" role="status">Загрузка…</p>;
}

function Failure({ failure }) {
  return failure && <p className="form-error" role="alert">{failure.message}</p>;
}

function Back({ href, children }) {
  return <a className="button secondary" href={href}>{children}</a>;
}

function routeName(flight) {
  return flight.origin.city + " → " + flight.destination.city;
}

function departureDate(flight) {
  return formatDate(dateInput(flight.scheduled_departure));
}

function flightSummary(flight) {
  return [flight.flight_number, routeName(flight), timeInput(flight.scheduled_departure), departureDate(flight)].join(" / ");
}

function FlightList({ onError }) {
  const resource = useData(flightsApi, onError);
  const dates = new Set((resource.data ?? []).map(departureDate));
  return (
    <>
      <Heading title="Регистрация пассажиров и багажа">
        {dates.size === 1 && <>{[...dates][0]}<span className="subtitle-divider">/</span></>}
        Рейсы, открытые для регистрации
      </Heading>
      {resource.data ? (
        <div className="schedule-card desk-table">
          <table>
            <thead><tr>
              <th scope="col">Рейс</th><th scope="col">Маршрут</th><th scope="col">Вылет</th>
              <th scope="col">Статус</th><th scope="col"><span className="visually-hidden">Действия</span></th>
            </tr></thead>
            <tbody>
              {resource.data.length === 0 && <tr><td className="table-state" colSpan={5}>Нет рейсов, открытых для регистрации.</td></tr>}
              {resource.data.map((flight) => (
                <tr key={flight.id}>
                  <th scope="row">{flight.flight_number}</th>
                  <td>{routeName(flight)}</td>
                  <td><time dateTime={flight.scheduled_departure}>{timeInput(flight.scheduled_departure)}</time>
                    {dates.size > 1 && <span className="table-date">{departureDate(flight)}</span>}
                  </td>
                  <td><span className="desk-pill desk-pill-green">Регистрация открыта</span></td>
                  <td><a className="button secondary" href={manifestHref(flight.id)}>Выбрать</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <DataState resource={resource} />}
    </>
  );
}

function Manifest({ flightId, onError }) {
  const resource = useData(manifestApi(flightId), onError);
  const lookup = useAction(onError);
  const [method, setMethod] = useState(null);
  const [code, setCode] = useState("");
  const [validation, setValidation] = useState("");

  function changeMethod(value) {
    setMethod(value);
    setCode("");
    setValidation("");
    lookup.clear();
  }

  function submit(event) {
    event.preventDefault();
    const matches = method === "ticket" ? /^[0-9]{13}$/.test(code) : /^BP[0-9A-F]{16}$/.test(code);
    if (!matches) {
      setValidation(method === "ticket" ? "Введите 13 цифр номера билета." : "Введите код посадочного талона в формате BP и 16 символов.");
      return;
    }
    void lookup.run(async () => {
      const result = await api(flightsApi + "/" + flightId + "/lookup", { method: "POST", data: { method, code } });
      window.location.hash = caseHref(flightId, result.passenger.ticket_number, progress[result.passenger.status][1]);
    });
  }

  if (!resource.data) return <><DataState resource={resource} /><Back href={CHECKIN_HOME}>К списку рейсов</Back></>;
  const { flight, passengers } = resource.data;
  return (
    <>
      <Heading title="Пассажиры рейса">{flightSummary(flight)}</Heading>
      <section className="desk-card desk-lookup">
        <div className="desk-actions">
          <button type="button" className="button primary" disabled={lookup.pending} aria-pressed={method === "ticket"} onClick={() => changeMethod("ticket")}>Ввести номер билета</button>
          <button type="button" className="button secondary" disabled={lookup.pending} aria-pressed={method === "barcode"} onClick={() => changeMethod("barcode")}>Сканировать штрихкод</button>
        </div>
        {method && (
          <form onSubmit={submit} noValidate className="desk-lookup-form">
            <label>
              <span>{method === "ticket" ? "Номер билета" : "Штрихкод посадочного талона"}</span>
              <input key={method} value={code} autoFocus autoComplete="off" disabled={lookup.pending}
                inputMode={method === "ticket" ? "numeric" : "text"} maxLength={method === "ticket" ? 13 : 18}
                aria-invalid={Boolean(validation || lookup.failure?.fields?.code)} onChange={(event) => {
                  const value = event.target.value.toUpperCase();
                  setCode(method === "ticket" ? value.replace(/[^0-9]/g, "") : value.replace(/[^0-9A-FP]/g, ""));
                  setValidation("");
                  lookup.clear();
                }} />
            </label>
            <button type="submit" className="button primary" disabled={lookup.pending}>Найти пассажира</button>
            {validation ? <p className="form-error" role="alert">Введенные данные не соответствуют требованиям. {validation}</p>
              : <Failure failure={lookup.failure} />}
          </form>
        )}
      </section>
      <div className="schedule-card desk-table desk-manifest">
        <table>
          <thead><tr><th scope="col">Пассажир</th><th scope="col">Номер билета</th><th scope="col">Место</th><th scope="col">Статус</th></tr></thead>
          <tbody>
            {passengers.length === 0 && <tr><td className="table-state" colSpan={4}>На рейс ещё нет оплаченных билетов.</td></tr>}
            {passengers.map((passenger) => (
              <tr key={passenger.ticket_number}>
                <th scope="row"><a href={caseHref(flightId, passenger.ticket_number, progress[passenger.status][1])}>{passenger.full_name}</a></th>
                <td>{passenger.ticket_number}</td><td>{passenger.seat_number ?? "—"}</td>
                <td><span className={"desk-pill" + (passenger.status === "checked_in" ? " desk-pill-green" : "")}>{progress[passenger.status][0]}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="desk-footer"><Back href={CHECKIN_HOME}>К списку рейсов</Back></div>
    </>
  );
}

function PassengerDetails({ data }) {
  return <div className="desk-passenger"><strong>{data.passenger.full_name}</strong><span>Билет № {data.passenger.ticket_number}</span></div>;
}

function Seat({ data, path, onError }) {
  const { flight, passenger, recommended_seat: recommended, available_seats: seats } = data;
  const [selection, setSelection] = useState(passenger.seat_number ?? recommended ?? "");
  const action = useAction(onError);
  const alternative = seats.some((seat) => seat !== recommended);
  function save(event) {
    event.preventDefault();
    void action.run(async () => {
      await api(path + "/seat", { method: "PUT", data: { seat_number: selection } });
      window.location.hash = caseHref(flight.id, passenger.ticket_number, "baggage");
    });
  }
  return (
    <>
      <Heading title="Выбор места" />
      <form className="desk-card desk-form desk-seat-card" id="desk-seat-form" onSubmit={save}>
        <PassengerDetails data={data} />
        <h2>Свободные места</h2>
        {recommended && <button className="desk-seat" type="button" aria-pressed={selection === recommended}
          disabled={action.pending} onClick={() => setSelection(recommended)}>
          <strong>{recommended}</strong><span>Рекомендовано для центровки</span>
        </button>}
        {seats.length === 0 && <p role="status">Свободных мест на рейсе нет.</p>}
        {alternative && <label><span>Другое свободное место</span>
          <select value={selection === recommended ? "" : selection} disabled={action.pending} onChange={(event) => setSelection(event.target.value || recommended || "")}>
            <option value="">Выберите место</option>
            {seats.filter((seat) => seat !== recommended).map((seat) => <option key={seat}>{seat}</option>)}
          </select>
        </label>}
        <p className="muted">Тариф «Эконом». Для этих мест доплата не требуется.</p>
        <Failure failure={action.failure} />
      </form>
      <div className="desk-footer desk-actions">
        <button type="submit" form="desk-seat-form" className="button primary" disabled={action.pending || !selection}>Сохранить место{selection ? " " + selection : ""}</button>
        <Back href={manifestHref(flight.id)}>К списку пассажиров</Back>
      </div>
    </>
  );
}

const weightFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const weightLabel = (value) => weightFormat.format(value) + " кг";
const validWeight = /^\d{1,4}(?:[.,]\d{1,2})?$/;
const hundredthsOfKg = (value) => Math.round(Number(value.replace(",", ".")) * 100);

function Baggage({ data, path, onError }) {
  const { flight, passenger } = data;
  const allowance = Number(data.baggage_allowance_kg);
  const [entries, setEntries] = useState(() => {
    if (data.baggage_recorded && data.baggage.length === 0) return [];
    return data.baggage.length ? data.baggage.map((bag, index) => ({ id: index, value: String(Number(bag.weight_kg)).replace(".", ",") })) : [{ id: 0, value: "" }];
  });
  const [nextId, setNextId] = useState(entries.length);
  const [confirmed, setConfirmed] = useState(data.excess_confirmed);
  const [saved, setSaved] = useState(data.baggage_recorded);
  const [printFailed, setPrintFailed] = useState(data.manual_labels_allowed);
  const [manualAvailable, setManualAvailable] = useState(data.manual_labels_allowed);
  const [validation, setValidation] = useState("");
  const [invalidWeights, setInvalidWeights] = useState([]);
  const [invalidConfirmation, setInvalidConfirmation] = useState(false);
  const action = useAction(onError);
  const total = entries.reduce((sum, entry) => sum + (hundredthsOfKg(entry.value) || 0), 0);
  const excess = Math.max(0, total - allowance * 100) / 100;

  function edit(values, confirmation = false) {
    setEntries(values);
    setConfirmed(confirmation);
    setSaved(false);
    setPrintFailed(false);
    setManualAvailable(false);
    setValidation("");
    setInvalidWeights([]);
    setInvalidConfirmation(false);
    action.clear();
  }

  function add() {
    edit([...entries, { id: nextId, value: "" }]);
    setNextId(nextId + 1);
  }

  function save(event) {
    event.preventDefault();
    const invalid = entries.filter(({ value }) => !validWeight.test(value) || hundredthsOfKg(value) <= 0);
    if (invalid.length) {
      setInvalidWeights(invalid.map(({ id }) => id));
      setValidation("Введите для каждого места вес больше 0 с точностью до двух знаков после запятой.");
      return;
    }
    if (excess > 0 && !confirmed) {
      setInvalidConfirmation(true);
      setValidation("Подтвердите оплату перевеса перед сохранением веса.");
      return;
    }
    void action.run(async () => {
      await api(path + "/baggage", { method: "PUT", data: {
        weights: entries.map(({ value }) => value.replace(",", ".")), excess_confirmed: excess > 0 && confirmed,
      } });
      setSaved(true);
    });
  }

  async function complete(manualLabels) {
    const result = await action.run(() => api(path + "/complete", { method: "POST", data: { manual_labels: manualLabels } }).catch((error) => {
      if (error.code === "baggage_label_failed" || error.code === "manual_labels_allowed") {
        setPrintFailed(true);
        setManualAvailable(error.code === "manual_labels_allowed");
      }
      throw error;
    }));
    if (result) window.location.hash = caseHref(flight.id, passenger.ticket_number, "done");
  }

  return (
    <>
      <Heading title="Регистрация багажа">{flightSummary(flight)}</Heading>
      <form className="desk-card desk-form" onSubmit={save} noValidate>
        <PassengerDetails data={data} />
        <dl className="desk-details"><div><dt>Место</dt><dd>{passenger.seat_number}</dd></div><div><dt>Тариф</dt><dd>Эконом</dd></div><div><dt>Норма багажа</dt><dd>{weightLabel(allowance)}</dd></div></dl>
        {entries.map((entry, index) => <div className="desk-weight" key={entry.id}>
          <label><span>{index === 0 ? "Вес багажа, кг" : "Вес места " + (index + 1) + ", кг"}</span>
            <input value={entry.value} inputMode="decimal" maxLength={7} placeholder="0,00" disabled={action.pending} aria-invalid={invalidWeights.includes(entry.id) || Boolean(action.failure?.fields?.weights)}
              onChange={(event) => {
                const value = event.target.value;
                if (/^\d{0,4}(?:[.,]\d{0,2})?$/.test(value)) edit(entries.map((item) => item.id === entry.id ? { ...item, value } : item));
              }} />
          </label>
          {entries.length > 1 && <button type="button" className="button secondary" disabled={action.pending}
            aria-label={"Убрать место " + (index + 1)} onClick={() => edit(entries.filter((item) => item.id !== entry.id))}>Убрать</button>}
        </div>)}
        {entries.length === 0 && <p className="muted">Пассажир без багажа.</p>}
        <div className="desk-actions">
          <button type="button" className="button secondary" disabled={action.pending || entries.length >= 10} onClick={add}>Добавить место багажа</button>
          {entries.length > 0 && <button type="button" className="button secondary" disabled={action.pending} onClick={() => edit([])}>Без багажа</button>}
        </div>
        {excess > 0 && <div className="desk-overweight">
          <p>Превышение нормы на {weightLabel(excess)}. Доплату принимают вне системы.</p>
          <label><input type="checkbox" checked={confirmed} disabled={action.pending} aria-invalid={invalidConfirmation}
            onChange={(event) => edit(entries, event.target.checked)} /> Доплата вне системы подтверждена</label>
        </div>}
        {validation && <p className="form-error" role="alert">Введенные данные не соответствуют требованиям. {validation}</p>}
        <Failure failure={action.failure} />
        {saved && <p className="muted" role="status">{entries.length ? "Вес багажа сохранён." : "Отметка об отсутствии багажа сохранена."}</p>}
        <div className="desk-actions">
          {!saved && <button type="submit" className="button primary" disabled={action.pending}>{entries.length ? "Сохранить вес" : "Сохранить без багажа"}</button>}
          {saved && <button type="button" className="button primary" disabled={action.pending} onClick={() => complete(false)}>
            {entries.length ? printFailed ? "Повторить печать" : "Печать бирки" : "Завершить регистрацию"}
          </button>}
          {manualAvailable && <button type="button" className="button secondary" disabled={action.pending} onClick={() => complete(true)}>Выдать бирку вручную</button>}
        </div>
      </form>
      <div className="desk-footer desk-actions">
        <Back href={caseHref(flight.id, passenger.ticket_number, "seat")}>К выбору места</Back>
        <Back href={manifestHref(flight.id)}>К списку пассажиров</Back>
      </div>
    </>
  );
}

function Result({ data, path }) {
  return (
    <>
      <Heading title="Пассажир зарегистрирован" />
      <div className="desk-results">
        <section className="desk-card desk-form">
          <h2>Посадочный талон</h2>
          <PassengerDetails data={data} />
          <p className="muted">{flightSummary(data.flight)}</p>
          <strong className="desk-result-seat">Место {data.passenger.seat_number}</strong>
          {data.baggage.length > 0 && <p className="muted">Багаж {weightLabel(data.baggage.reduce((sum, bag) => sum + Number(bag.weight_kg), 0))}</p>}
          <p className="desk-success">Передайте пассажиру посадочный талон{data.baggage.length ? " и багажную бирку." : "."}</p>
          <a className="button primary" href={"/api" + path + "/boarding-pass.pdf"} target="_blank" rel="noopener">Открыть посадочный талон (PDF)</a>
        </section>
        <section className="desk-card desk-form">
          <h2>{data.baggage.length > 1 ? "Багажные бирки" : "Багажная бирка"}</h2>
          {data.baggage.length === 0 ? <p className="muted">Пассажир без багажа.</p> : <>
            <strong className="desk-result-route">{data.flight.origin.code} → {data.flight.destination.code}</strong>
            {data.baggage.map((bag) => <div className="desk-tag" key={bag.tag_number}>
              <span className="muted">{data.flight.flight_number} / {weightLabel(Number(bag.weight_kg))}</span>
              <img src={"/api" + path + "/tags/" + bag.tag_number + ".svg"} alt={"Штрихкод бирки " + bag.tag_number} />
              <strong>{bag.tag_number}</strong>
            </div>)}
            <span className="desk-pill desk-pill-green">{data.manual_labels ? "Выдано вручную" : "Готово к печати"}</span>
            <a className="button secondary" href={"/api" + path + "/baggage-tags.pdf"} target="_blank" rel="noopener">Открыть багажные бирки (PDF)</a>
          </>}
        </section>
      </div>
      <div className="desk-footer desk-actions"><a className="button primary" href={manifestHref(data.flight.id)}>К списку пассажиров</a><Back href={CHECKIN_HOME}>К списку рейсов</Back></div>
    </>
  );
}

function PassengerCase({ flightId, ticket, step, onError }) {
  const path = manifestApi(flightId) + "/" + ticket;
  const resource = useData(path, onError);
  if (!resource.data) return <><DataState resource={resource} /><Back href={manifestHref(flightId)}>К списку пассажиров</Back></>;
  const data = resource.data;
  if (data.passenger.status === "checked_in") return <Result data={data} path={path} />;
  if (step === "seat" || !data.passenger.seat_number) return <Seat data={data} path={path} onError={onError} />;
  return <Baggage data={data} path={path} onError={onError} />;
}

export function CheckInWorkspace({ route, onError }) {
  const match = /^#\/registration\/flights\/([1-9]\d*)(?:\/passengers\/(\d{13})\/(seat|baggage|done))?$/.exec(route);
  const [, flightId, ticket, step] = match ?? [];
  if (ticket) return <PassengerCase key={route} flightId={flightId} ticket={ticket} step={step} onError={onError} />;
  if (flightId) return <Manifest key={flightId} flightId={flightId} onError={onError} />;
  return <FlightList onError={onError} />;
}
