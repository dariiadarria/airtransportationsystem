import { useEffect, useState } from "react";
import { dateInput, formatDate, timeInput } from "../format.js";
import { Back, Pending, Status, Table, useOperation } from "./Operations.jsx";

export const DISRUPTIONS_HOME = "#/flight-management";
const reasons = {
  carrier: "Причина со стороны авиакомпании",
  weather: "Погодные условия",
  external: "Внешние обстоятельства",
};
const statuses = {
  scheduled: "Запланирован", check_in: "Регистрация", delayed: "Задержан",
  cancelled: "Отменён", departed: "Вылетел",
};
const deliveryLabels = {
  pending: "Ожидает отправки", accepted: "Принято сервером", delivered: "Доставлено",
  failed: "Не доставлено", not_configured: "Канал не настроен",
  simulated: "В кабинете пассажира",
};
const money = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });
const when = (value) => formatDate(dateInput(value)) + " в " + timeInput(value);
const routeName = (flight) => flight.origin.city + " → " + flight.destination.city;
const managementHref = (id) => DISRUPTIONS_HOME + "/" + id;

function Header({ title, flight, detail }) {
  return (
    <div className="screen-heading">
      <h1>{title}</h1>
      {flight && <p>{[flight.flight_number, routeName(flight), when(flight.scheduled_departure), detail].filter(Boolean).join("　/　")}</p>}
    </div>
  );
}

function FlightList({ onError }) {
  const operation = useOperation("/flights", onError);
  const flights = operation.data?.filter((flight) => flight.status !== "departed");
  return (
    <>
      <Header title="Управление рейсами" />
      {flights ? (
        <Table headers={["Рейс", "Маршрут", "Вылет", "Статус", ""]}>
          {flights.length === 0 && <tr><td className="table-state" colSpan={5}>Нет рейсов для обработки.</td></tr>}
          {flights.map((flight) => (
            <tr key={flight.id}>
              <th scope="row">{flight.flight_number}</th><td>{routeName(flight)}</td>
              <td>{when(flight.estimated_departure ?? flight.scheduled_departure)}</td>
              <td className={"status status-" + flight.status}>{statuses[flight.status]}</td>
              <td><a className="button secondary row-button" href={managementHref(flight.id)}>Выбрать</a></td>
            </tr>
          ))}
        </Table>
      ) : <Pending operation={operation} />}
    </>
  );
}

function StatusForm({ flight, operation, onSaved, onBack, initialKind }) {
  const [kind, setKind] = useState(initialKind ?? "");
  const [invalid, setInvalid] = useState([]);
  const canChange = !flight.archived_at && !["cancelled", "departed"].includes(flight.status);
  async function submit(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const empty = Object.keys(values).filter((key) => !values[key].trim());
    if (values.reason.trim().length < 3 && !empty.includes("reason")) empty.push("reason");
    setInvalid(empty);
    if (empty.length) return;
    if (await operation.run("", { ...values, status: kind })) onSaved();
  }
  return (
    <>
      <Header title="Изменить статус" flight={flight} />
      {canChange ? (
        <Table headers={["Новый статус", "Действие", ""]}>
          <tr><th scope="row">Задержан</th><td>Указать причину и расчётное время вылета</td>
            <td><button className="button secondary" type="button" onClick={() => { setKind("delayed"); setInvalid([]); }}>Оформить задержку</button></td></tr>
          <tr><th scope="row">Отменён</th><td>Указать причину и найти другие рейсы</td>
            <td><button className="button secondary" type="button" onClick={() => { setKind("cancelled"); setInvalid([]); }}>Оформить отмену</button></td></tr>
        </Table>
      ) : <p className="notice ops-info">Рейс завершён или отменён.</p>}
      {kind && (
        <form className="ops-card ops-actions ops-shift disruption-form" key={kind} onSubmit={submit} noValidate>
          <h2>{kind === "delayed" ? "Причина задержки" : "Причина отмены"}</h2>
          <label><span>Категория причины</span>
            <select name="reason_code" defaultValue="" aria-invalid={invalid.includes("reason_code")} disabled={operation.pending}>
              <option value="">Выберите категорию</option>
              {Object.entries(reasons).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
            </select>
          </label>
          <label><span>Причина</span><input name="reason" maxLength={240} aria-invalid={invalid.includes("reason")} disabled={operation.pending} /></label>
          {kind === "delayed" && <label><span>Расчётное время вылета ({flight.origin.code})</span>
            <input name="estimated_departure" type="datetime-local" min={flight.scheduled_departure.slice(0, 16)}
              max="9998-12-31T23:59" aria-invalid={invalid.includes("estimated_departure") || Boolean(operation.fields.estimated_departure)}
              disabled={operation.pending} />
          </label>}
          {invalid.length > 0 && <p className="form-error" role="alert">Введенные данные не соответствуют требованиям. Заполните выделенные поля.</p>}
          <Status operation={operation} />
          <button type="submit" className="button primary" disabled={operation.pending}>Подтвердить изменение</button>
        </form>
      )}
      <div className="ops-actions ops-footer">
        {onBack && <button className="button secondary" type="button" onClick={onBack}>К текущему изменению</button>}
        <Back href={DISRUPTIONS_HOME} />
      </div>
    </>
  );
}

function Rebooking({ data, operation, onConfirm }) {
  const [picks, setPicks] = useState({});
  const { event, flight, alternatives, passengers } = data;
  const choice = (passenger) => picks[passenger.id] ?? passenger.suggestion ?? { flight_id: null, seat_number: null };
  const occupiedByOther = (passenger, flightId, seat) => passengers.some((other) =>
    other.id !== passenger.id && choice(other).flight_id === flightId && choice(other).seat_number === seat);
  const unplaced = passengers.filter((passenger) => !choice(passenger).flight_id).length;
  function changeFlight(passenger, flightId) {
    const target = alternatives.find((option) => option.flight.id === flightId);
    const seat = target?.seats.find((value) => !occupiedByOther(passenger, flightId, value)) ?? null;
    setPicks((old) => ({ ...old, [passenger.id]: { flight_id: seat ? flightId : null, seat_number: seat } }));
  }
  async function confirm() {
    const result = await operation.run("/" + event.id + "/confirm", {
      selections: passengers.map((passenger) => ({ passenger_id: passenger.id, ...choice(passenger) })),
    });
    if (result?.event.confirmed_at) onConfirm();
  }
  return (
    <>
      <Header title="Перебронирование" flight={flight} detail={statuses[event.kind]} />
      <Table headers={["Пассажир", "Новый рейс", "Вылет", "Место"]}>
        {passengers.length === 0 && <tr><td className="table-state" colSpan={4}>На рейсе нет активных бронирований.</td></tr>}
        {passengers.map((passenger) => {
          const selected = choice(passenger);
          const target = alternatives.find((option) => option.flight.id === selected.flight_id);
          return (
            <tr key={passenger.id}>
              <th scope="row">{passenger.name}</th>
              <td><select value={selected.flight_id ?? ""} aria-label={"Новый рейс для " + passenger.name}
                disabled={operation.pending} onChange={(e) => changeFlight(passenger, Number(e.target.value))}>
                <option value="">Без перебронирования</option>
                {alternatives.map((option) => <option key={option.flight.id} value={option.flight.id}
                  disabled={option.flight.id !== selected.flight_id && option.seats.every((seat) => occupiedByOther(passenger, option.flight.id, seat))}>
                  {option.flight.flight_number} · {when(option.flight.scheduled_departure)}
                </option>)}
              </select></td>
              <td>{target ? when(target.flight.scheduled_departure) : "—"}</td>
              <td>{target ? <select value={selected.seat_number ?? ""} aria-label={"Место для " + passenger.name} disabled={operation.pending}
                onChange={(e) => setPicks((old) => ({ ...old, [passenger.id]: { ...selected, seat_number: e.target.value } }))}>
                {target.seats.filter((seat) => !occupiedByOther(passenger, target.flight.id, seat))
                  .map((seat) => <option key={seat}>{seat}</option>)}
              </select> : "Место не подобрано"}</td>
            </tr>
          );
        })}
      </Table>
      {unplaced > 0 && <p className="notice ops-info">Без нового места {unplaced} чел. Свяжитесь с пассажирами для подбора другого рейса или возврата.</p>}
      <Status operation={operation} />
      <div className="ops-actions ops-footer">
        <button className="button primary" type="button" disabled={operation.pending} onClick={confirm}>Подтвердить перебронирование</button>
        <button className="button secondary" type="button" disabled={operation.pending} onClick={() => { setPicks({}); operation.retry(); }}>Обновить предложения</button>
        <Back href={DISRUPTIONS_HOME} />
      </div>
    </>
  );
}

function Compensation({ data, onNotifications, onChange }) {
  const total = data.passengers.reduce((sum, item) => sum + Number(item.compensation?.amount ?? 0), 0);
  return (
    <>
      <Header title="Компенсации" flight={data.flight} detail={data.event.reason} />
      <Table headers={["Пассажир", "Рейс", "Основание", "Начислено"]}>
        {data.passengers.map((item) => (
          <tr key={item.id}><th scope="row">{item.name}</th><td>{item.replacement?.flight_number ?? data.flight.flight_number}</td>
            <td>{item.compensation?.reason ?? "Бронь отменена"}</td><td>{money.format(item.compensation?.amount ?? 0)}</td></tr>
        ))}
        <tr><th scope="row">Итого</th><td>{data.passengers.length} чел.</td><td>К последующей выплате</td><td>{money.format(total)}</td></tr>
      </Table>
      <div className="ops-actions ops-footer">
        <button className="button primary" type="button" onClick={onNotifications}>Открыть рассылку</button>
        {onChange && <button className="button secondary" type="button" onClick={onChange}>Оформить новое изменение</button>}
        <Back href={DISRUPTIONS_HOME} />
      </div>
    </>
  );
}

function Notifications({ data, operation, onBack }) {
  const { refresh } = operation;
  useEffect(() => {
    const interval = window.setInterval(refresh, 3000);
    return () => window.clearInterval(interval);
  }, [refresh]);
  const example = data.passengers.find((item) => item.notifications.email);
  return (
    <>
      <Header title="Уведомления пассажирам" flight={data.flight} detail="SMS и электронная почта" />
      {example && <section className="ops-card disruption-preview"><p className="muted">Сообщение для {example.name}</p><p>{example.notifications.email.message}</p></section>}
      <Table headers={["Пассажир", "SMS", "Электронная почта"]}>
        {data.passengers.length === 0 && <tr><td className="table-state" colSpan={3}>Уведомлений для этого рейса нет.</td></tr>}
        {data.passengers.map((item) => (
          <tr key={item.id}><th scope="row">{item.name}</th>
            {["sms", "email"].map((channel) => {
              const delivery = item.notifications[channel];
              return <td key={channel}>
                <span className={delivery?.status === "failed" ? "ops-danger" : ""}>{deliveryLabels[delivery?.status] ?? "—"}</span>
                {["failed", "not_configured"].includes(delivery?.status) &&
                  <button type="button" className="button secondary" disabled={operation.pending}
                    onClick={() => operation.run("/" + data.event.id + "/notifications/" + delivery.id + "/retry")}>Повторить отправку</button>}
              </td>;
            })}
          </tr>
        ))}
      </Table>
      <Status operation={operation} />
      <div className="ops-actions ops-footer"><button type="button" className="button secondary" onClick={onBack}>К компенсациям</button><Back href={DISRUPTIONS_HOME} /></div>
    </>
  );
}

function DisruptionFlight({ id, onError, initialKind }) {
  const operation = useOperation("/disruptions/flights/" + id, onError);
  const [step, setStep] = useState(initialKind ? "change" : null);
  if (!operation.data) return <Pending operation={operation} />;
  const { event, flight } = operation.data;
  if (!event || (step === "change" && event.confirmed_at)) return (
    <StatusForm flight={flight} operation={operation} initialKind={initialKind}
      onSaved={() => setStep(null)} onBack={event ? () => setStep(null) : null} />
  );
  if (!event.confirmed_at) return <Rebooking key={event.id} data={operation.data} operation={operation} onConfirm={() => setStep("compensation")} />;
  if (step === "notifications") return <Notifications data={operation.data} operation={operation} onBack={() => setStep("compensation")} />;
  return <Compensation data={operation.data} onNotifications={() => setStep("notifications")}
    onChange={event.kind === "delayed" && flight.status === "delayed" ? () => setStep("change") : null} />;
}

export function DisruptionWorkspace({ route, onError }) {
  const [, id, initialKind] = /^#\/flight-management\/([1-9]\d*)(?:\?status=(delayed|cancelled))?$/.exec(route) ?? [];
  return id ? <DisruptionFlight key={route} id={id} initialKind={initialKind} onError={onError} /> : <FlightList onError={onError} />;
}
