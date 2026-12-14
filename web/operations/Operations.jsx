import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { dateInput, formatDate, timeInput } from "../format.js";
import "./operations.css";

export const LOAD_HOME = "#/load-control";
export const CREW_HOME = "#/crew";
const crewPath = "/crew/flights";
const loadPath = "/load-control/flights";
const duties = [
  ["captain", "Командир ВС"], ["first_officer", "Второй пилот"],
  ["lead", "Старший бортпроводник"], ["cabin", "Бортпроводник"],
];
const dutyLabel = Object.fromEntries(duties);
const routes = (base, id) => base + "/" + id;
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 3 });
const localTimestamp = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" });
const kg = (value) => number.format(value) + " кг";
const cityPair = (flight) => flight.origin.city + " → " + flight.destination.city;
const day = (flight) => formatDate(dateInput(flight.scheduled_departure));
const departure = (flight) => day(flight) + " в " + timeInput(flight.scheduled_departure);

export function useOperation(path, onError, options) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [fields, setFields] = useState({});
  const [pending, setPending] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const token = options?.token;

  useEffect(() => {
    const controller = new AbortController();
    api(path, { signal: controller.signal, token }).then(setData).catch((failure) => {
      if (controller.signal.aborted) return;
      setError(failure.message);
      if (!token) onError(failure);
    });
    return () => controller.abort();
  }, [path, attempt, onError, token]);

  async function run(action, input, method = "POST", update = true) {
    if (pending) return;
    setPending(true);
    setError("");
    setFields({});
    try {
      const result = await api(path + action, { method, data: input, token });
      if (update) setData(result);
      return result;
    } catch (failure) {
      setError(failure.message);
      setFields(failure.fields ?? {});
      if (!token) onError(failure);
    } finally {
      setPending(false);
    }
  }

  const refresh = useCallback(() => setAttempt((value) => value + 1), []);

  function retry() {
    setError("");
    refresh();
  }
  return { data, error, fields, pending, run, retry, refresh };
}

function Heading({ title, flight }) {
  return (
    <div className="screen-heading">
      <h1>{title}</h1>
      {flight && <p>{[flight.flight_number, cityPair(flight), departure(flight), flight.aircraft_type.name].join("　/　")}</p>}
    </div>
  );
}

export function Back({ href, children = "К списку рейсов" }) {
  return <a className="button secondary ops-back" href={href}>{children}</a>;
}

export function Status({ operation }) {
  if (operation.error) return <p className="alert" role="alert">{operation.error}</p>;
  return null;
}

export function Pending({ operation }) {
  if (operation.error) return (
    <>
      <Status operation={operation} />
      <button type="button" className="button secondary" onClick={operation.retry}>Повторить</button>
    </>
  );
  return <p role="status" className="table-state">Загрузка…</p>;
}

export function Table({ headers, children }) {
  return (
    <div className="schedule-card ops-table">
      <table>
        <thead><tr>{headers.map((header, index) => <th scope="col" key={header || index}>{header}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function metric(label, value, detail) {
  return (
    <div key={label}>
      <dt>{label}</dt>
      <dd>{value}{detail && <span>{detail}</span>}</dd>
    </div>
  );
}

function FlightList({ load, onError }) {
  const operation = useOperation(load ? loadPath : crewPath, onError);
  const home = load ? LOAD_HOME : CREW_HOME;
  const title = load ? "Контроль загрузки" : "Формирование экипажей";
  const dates = new Set((operation.data ?? []).map(({ flight }) => day(flight)));
  return (
    <>
      <div className="screen-heading"><h1>{title}</h1><p>{dates.size === 1 ? [...dates][0] : "Рейсы перед вылетом"}</p></div>
      {!load && <div className="ops-actions ops-timetable-link"><a className="button secondary ops-back" href="#/crew/timetable">График смен</a></div>}
      {operation.data ? (
        <Table headers={["Рейс", "Маршрут", "Вылет", "Тип ВС", ...(load ? [] : ["Состав", "Статус"]), ""]}>
          {operation.data.length === 0 && <tr><td className="table-state" colSpan={load ? 5 : 7}>Нет доступных рейсов.</td></tr>}
          {operation.data.map(({ flight, required, approved }) => (
            <tr key={flight.id}>
              <th scope="row">{flight.flight_number}</th>
              <td>{cityPair(flight)}</td>
              <td>{timeInput(flight.scheduled_departure)}{dates.size > 1 && <span className="table-date">{day(flight)}</span>}</td>
              <td>{flight.aircraft_type.name}</td>
              {!load && <><td>{required ? required + " чел." : "—"}</td>
                <td className={approved ? "ops-positive" : "ops-pending"}>{approved ? "Утверждён" : "Требуется подбор"}</td></>}
              <td><a className="button secondary row-button" href={routes(home, flight.id)}>Выбрать</a></td>
            </tr>
          ))}
        </Table>
      ) : <Pending operation={operation} />}
    </>
  );
}

function BaggageControls({ bags, operation, overloadId }) {
  const [unloading, setUnloading] = useState(null);
  const [confirmed, setConfirmed] = useState(false);
  const zones = { front: "Передний отсек", rear: "Задний отсек" };

  function moveBag(bag, zone) {
    return operation.run("/baggage/" + bag.id, { zone }, "PUT");
  }

  async function offload(bag) {
    const result = await operation.run("/baggage/" + bag.id + "/offload", {
      calculation_id: overloadId, confirmed,
    });
    if (result) setUnloading(null);
  }

  return (
    <details className="ops-bags">
      <summary>Размещение багажа</summary>
      <Table headers={["Бирка", "Вес", "Зона загрузки", "Действия"]}>
        {bags.map((bag) => {
          const removed = bag.zone === "offload";
          const confirmOffload = unloading?.bag === bag.id && unloading.calculation === overloadId;
          return (
            <tr key={bag.id}>
              <th scope="row">{bag.tag}</th><td>{kg(bag.weight)}</td>
              <td>{removed ? "Выгружен из самолёта" :
                <select value={bag.zone} aria-label={"Размещение багажа " + bag.tag} disabled={operation.pending}
                  onChange={(event) => moveBag(bag, event.target.value)}>
                  {Object.entries(zones).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
                </select>}</td>
              <td>{removed ? (
                <button type="button" className="button secondary" disabled={operation.pending}
                  onClick={() => moveBag(bag, "rear")}>Вернуть в задний отсек</button>
              ) : overloadId && (confirmOffload ? (
                <div className="ops-offload">
                  <label><input type="checkbox" checked={confirmed} disabled={operation.pending}
                    onChange={(event) => setConfirmed(event.target.checked)} /> Багаж выгружен из самолёта</label>
                  <div className="ops-actions">
                    <button type="button" className="button primary" disabled={!confirmed || operation.pending}
                      onClick={() => offload(bag)}>Подтвердить выгрузку</button>
                    <button type="button" className="button secondary" disabled={operation.pending}
                      onClick={() => setUnloading(null)}>Отмена</button>
                  </div>
                </div>
              ) : (
                <button type="button" className="button secondary" disabled={operation.pending}
                  onClick={() => {
                    setConfirmed(false);
                    setUnloading({ bag: bag.id, calculation: overloadId });
                  }}>Отметить выгрузку</button>
              ))}</td>
            </tr>
          );
        })}
      </Table>
    </details>
  );
}

function LoadPanel({ data, operation }) {
  const { flight, profile, calculation } = data;
  const [fuel, setFuel] = useState(calculation?.fuel.replace(".", ",") ?? profile?.fuel.replace(".", ",") ?? "");
  const [validation, setValidation] = useState("");
  const [aircraft, setAircraft] = useState("");
  const current = calculation && !calculation.stale && Number(calculation.fuel) === Number(fuel.replace(",", "."));
  const excessive = current && !(calculation.weight_ok && calculation.cg_ok);
  function calculate(event) {
    event.preventDefault();
    const weight = fuel.replace(",", ".");
    if (!/^\d{1,5}(?:\.\d{1,2})?$/.test(weight) || Number(weight) > 50000) {
      setValidation("Введите массу топлива от 0 до 50 000 кг.");
      return;
    }
    void operation.run("/calculate", { fuel_kg: weight });
  }
  return (
    <>
      <Heading title={flight.flight_number + "　" + cityPair(flight)} flight={flight} />
      <section className="ops-card">
        <dl className="ops-metrics">
          {metric("Зарегистрировано", data.registered + " чел.")}
          {metric("Вес пассажиров", kg(data.passenger_weight))}
          {metric("Вес багажа", kg(data.baggage_weight))}
          {metric("Вместимость", (data.capacity ?? "—") + " мест")}
        </dl>
        <p className="ops-note">Модель учебная. {data.approved_crew_count ? "Утверждённый экипаж: " + data.approved_crew_count + " чел." : "Экипаж ожидает утверждения."}</p>
        {current && profile && (
          <section aria-label="Результат расчёта">
            <h2 className={excessive ? "ops-danger" : "ops-positive"}>{excessive ? "Превышены допустимые пределы" : "В норме"}</h2>
            <dl className="ops-metrics ops-result">
              <div className={calculation.weight_ok ? "" : "ops-danger"}><dt>Общий вес пассажиров и багажа</dt>
                <dd>{kg(calculation.payload)} / {kg(profile.max_payload)}</dd></div>
              <div className={calculation.cg_ok ? "" : "ops-danger"}><dt>Центровка</dt>
                <dd>{number.format(calculation.cg)} % САХ / {number.format(profile.min_cg)}–{number.format(profile.max_cg)} %</dd></div>
            </dl>
            <p className="ops-note">Расчётная масса самолёта с топливом и загрузкой {kg(calculation.gross)}.</p>
          </section>
        )}
        {calculation && !current && <p className="ops-pending" role="status">Исходные данные изменились. Повторите расчёт.</p>}
        {data.bags.length > 0 && <BaggageControls bags={data.bags} operation={operation} overloadId={excessive ? calculation.id : null} />}
        {profile ? (
          <form onSubmit={calculate} className="ops-actions ops-fuel" noValidate>
            <label><span>Масса топлива, кг</span>
              <input value={fuel} maxLength={8} inputMode="decimal" disabled={operation.pending} aria-invalid={Boolean(validation || operation.fields.fuel_kg)} onChange={(event) => {
                if (/^\d{0,5}(?:[.,]\d{0,2})?$/.test(event.target.value)) {
                  setFuel(event.target.value);
                  setValidation("");
                }
              }} /></label>
            <button type="submit" className="button primary" disabled={operation.pending}>Рассчитать загрузку</button>
            {current && !excessive && !calculation.confirmed && <button className="button secondary" type="button" disabled={operation.pending}
              onClick={() => operation.run("/confirm", { calculation_id: calculation.id })}>Подтвердить расчёт</button>}
          </form>
        ) : <p className="alert" role="alert">Для этого типа ВС отсутствуют характеристики загрузки.</p>}
        {data.aircraft_options.length > 0 && <details className="ops-bags">
          <summary>Заменить тип ВС</summary>
          <div className="ops-actions ops-fuel">
            <label><span>Новый тип ВС</span><select value={aircraft} disabled={operation.pending} onChange={(event) => setAircraft(event.target.value)}>
              <option value="">Выберите тип ВС</option>
              {data.aircraft_options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
            </select></label>
            <button type="button" className="button secondary" disabled={!aircraft || operation.pending} onClick={async () => {
              const result = await operation.run("/aircraft", { aircraft_type_id: Number(aircraft) }, "PUT");
              if (result) {
                setAircraft("");
                setFuel(result.profile.fuel.replace(".", ","));
              }
            }}>Применить замену</button>
          </div>
        </details>}
        {validation && <p className="form-error" role="alert">Введенные данные не соответствуют требованиям. {validation}</p>}
        {current && calculation.confirmed && <p className="ops-positive" role="status">Расчёт подтверждён.</p>}
        <Status operation={operation} />
      </section>
      {excessive && <p className="alert ops-warning" role="status">Диспетчеру отправлено предупреждение.
        {!calculation.weight_ok && " Перевес " + kg(calculation.weight_excess) + "."}
        {!calculation.cg_ok && " Выход центровки за предел на " + number.format(calculation.cg_excess) + " п. п."}</p>}
      {data.missing > 0 && <p className="notice ops-info" role="status">Регистрацию не завершили {data.missing} чел. Дождитесь окончания регистрации или свяжитесь со службой регистрации.</p>}
      {data.booked === 0 && <p className="notice ops-info">На рейс ещё нет оплаченных билетов.</p>}
      <div className="ops-actions ops-footer"><Back href={LOAD_HOME} /></div>
    </>
  );
}

function LoadFlight({ id, onError }) {
  const operation = useOperation(routes(loadPath, id), onError);
  return operation.data ? <LoadPanel data={operation.data} operation={operation} /> : <Pending operation={operation} />;
}

function CrewRequirements({ data, onSuggest, operation }) {
  const { flight, required } = data;
  const total = Object.values(required).reduce((sum, value) => sum + value, 0);
  return (
    <>
      <Heading title="Требования к экипажу" flight={flight} />
      <section className="ops-card ops-requirements">
        {total ? <>
          <dl className="ops-metrics">
            {metric("Пилоты", required.captain + required.first_officer, "Командир и второй пилот")}
            {metric("Бортпроводники", required.lead + required.cabin, "Включая старшего")}
            {metric("Всего", total, "Допуск к типу " + flight.aircraft_type.name)}
          </dl>
          <p>При подборе учитываются допуск к типу ВС, срок действия сертификатов, график рейсов и время отдыха.</p>
        </> : <p className="alert" role="alert">Требования к этому типу ВС не внесены в справочник.</p>}
      </section>
      <Status operation={operation} />
      <div className="ops-actions ops-footer">
        {total > 0 && <button type="button" className="button primary" disabled={operation.pending} onClick={onSuggest}>Подобрать экипаж автоматически</button>}
        <Back href={CREW_HOME} />
      </div>
    </>
  );
}

function Exclusions({ data }) {
  return data.excluded.length > 0 && (
    <details className="notice ops-info" open>
      <summary>Почему исключены кандидаты ({data.excluded.length})</summary>
      <ul>{data.excluded.map((member) => <li key={member.id}>{member.name} — {member.reason}</li>)}</ul>
    </details>
  );
}

function CrewMembers({ data, members }) {
  return (
    <Table headers={["Сотрудник", "Должность", "Допуск", "Сертификат до", "Отдых и график"]}>
      {members.length === 0 && <tr><td colSpan={5} className="table-state">Подходящих кандидатов нет.</td></tr>}
      {members.map((member) => (
        <tr key={member.id}>
          <th scope="row">{member.name}</th>
          <td>{dutyLabel[member.duty]}</td><td className="ops-positive">{data.flight.aircraft_type.name}</td>
          <td>{member.certificate_until ? formatDate(member.certificate_until) : "Проверен при утверждении"}</td>
          <td className="ops-positive">{data.approved ? "Проверено при утверждении" : "Без нарушений"}</td>
        </tr>
      ))}
    </Table>
  );
}

function Replacements({ data, members, onReplace, onBack }) {
  const choices = members.map((member) => ({
    member,
    options: data.options.filter((option) => option.duty === member.duty && !members.some((item) => item.id === option.id)),
  })).filter((row) => row.options.length > 0);
  return (
    <>
      <Heading title="Изменить состав" flight={data.flight} />
      {choices.length > 0 ? <Table headers={["Должность", "В составе", "Доступная замена", "Допуск и отдых", ""]}>
        {choices.map(({ member, options }) => <tr key={member.id}>
          <th scope="row">{dutyLabel[member.duty]}</th><td>{member.name}</td>
          <td><select aria-label={"Замена для " + member.name} value="" onChange={(event) => {
            if (event.target.value) onReplace(member.id, Number(event.target.value));
          }}><option value="">Выберите сотрудника</option>
            {options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
          </select></td><td className="ops-positive">Проверено</td><td />
        </tr>)}
      </Table> : <p className="notice ops-info">Свободных кандидатов на замену нет.</p>}
      <Exclusions data={data} />
      <div className="ops-actions ops-footer"><button type="button" className="button primary" onClick={onBack}>К составу</button></div>
    </>
  );
}

function CrewNotifications({ data, onBack, operation }) {
  const [links, setLinks] = useState({});
  const { refresh } = operation;
  useEffect(() => {
    const interval = window.setInterval(refresh, 3000);
    window.addEventListener("focus", refresh);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("focus", refresh);
    };
  }, [refresh]);

  const read = data.notifications.filter((notice) => notice.read_at).length;
  return (
    <>
      <Heading title="Уведомления экипажу" flight={data.flight} />
      <Table headers={["Получатель", "Роль на рейсе", "Рейс и вылет", "Канал", "Статус доставки", "Личные уведомления"]}>
        {data.notifications.map((notice) => (
          <tr key={notice.id}>
            <th scope="row">{notice.name}</th>
            <td>{dutyLabel[data.members.find((member) => member.id === notice.employee_id)?.duty]}</td>
            <td>{data.flight.flight_number} · {departure(data.flight)}</td>
            <td>Внутренние уведомления</td><td className="ops-positive">{notice.read_at ? "Прочитано" : "Доставлено"}</td>
            <td>{links[notice.employee_id] ? <a href={links[notice.employee_id]} className="button secondary" target="_blank" rel="noopener">Открыть личную ссылку</a> :
              <button type="button" className="button secondary" disabled={operation.pending} onClick={async () => {
                const result = await operation.run("/members/" + notice.employee_id + "/inbox-link", undefined, "POST", false);
                if (result) setLinks((current) => ({ ...current, [notice.employee_id]: result.href }));
              }}>Выдать личную ссылку</button>}</td>
          </tr>
        ))}
      </Table>
      <Status operation={operation} />
      <p className="notice success ops-warning">Доставлено {data.notifications.length}. Прочитано {read}.</p>
      <div className="ops-actions ops-footer">
        <button type="button" className="button primary" onClick={onBack}>К экипажу</button>
        <Back href={CREW_HOME} />
      </div>
    </>
  );
}

function CrewFlight({ id, onError }) {
  const operation = useOperation(routes(crewPath, id), onError);
  const [selected, setSelected] = useState(null);
  const [step, setStep] = useState("members");
  const { data } = operation;
  if (!data) return <Pending operation={operation} />;

  async function suggest() {
    const result = await operation.run("/suggest");
    if (result?.members) setSelected(result.members.map((member) => member.id));
  }
  async function approve() {
    const result = await operation.run("/approve", { employees: selected });
    if (result?.approved) setStep("notifications");
  }

  if (!data.members) return <CrewRequirements data={data} operation={operation} onSuggest={suggest} />;
  if (data.approved && step === "notifications") {
    return <CrewNotifications data={data} operation={operation} onBack={() => setStep("members")} />;
  }
  const members = data.approved || !selected ? data.members
    : selected.map((identifier) => data.options.find((item) => item.id === identifier)).filter(Boolean);
  if (!data.approved && step === "change") return (
    <Replacements data={data} members={members}
      onReplace={(before, after) => setSelected((current) => current.map((identifier) => identifier === before ? after : identifier))}
      onBack={() => setStep("members")} />
  );

  const shortages = Object.entries(data.missing ?? {});
  return (
    <>
      <Heading title={data.approved ? "Экипаж утверждён" : shortages.length ? "Не удалось подобрать полный экипаж" : "Экипаж готов к утверждению"} flight={data.flight} />
      <CrewMembers data={data} members={members} />
      {!data.approved && <Exclusions data={data} />}
      {shortages.length > 0 && (
        <div className="alert ops-warning" role="alert">
          <p>Не хватает специалистов.</p>
          <ul>{shortages.map(([duty, count]) => <li key={duty}>{dutyLabel[duty]} — {count}</li>)}</ul>
          <p>Уточните расписание рейса или привлеките сотрудников из резерва.</p>
        </div>
      )}
      <Status operation={operation} />
      <div className="ops-actions ops-footer">
        {data.approved ? <button className="button primary" type="button" onClick={() => {
          operation.retry();
          setStep("notifications");
        }}>Уведомления экипажу</button> : <>
          {shortages.length === 0 && <button type="button" className="button primary" disabled={operation.pending || !selected} onClick={approve}>Утвердить</button>}
          <button type="button" className="button secondary" disabled={operation.pending} onClick={() => setStep("change")}>Изменить состав</button>
          <button type="button" className="button secondary" disabled={operation.pending} onClick={suggest}>Повторить подбор</button>
        </>}
        <Back href={CREW_HOME} />
      </div>
    </>
  );
}

function CrewTimetable({ onError }) {
  const operation = useOperation("/crew/timetable", onError);
  const [invalid, setInvalid] = useState([]);
  if (!operation.data) return <Pending operation={operation} />;
  const { airports, employees, periods } = operation.data;
  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    const empty = Object.keys(values).filter((key) => !values[key]);
    setInvalid(empty);
    if (empty.length) return;
    const result = await operation.run("", { ...values, employee_id: Number(values.employee_id) });
    if (result) form.reset();
  }
  return (
    <>
      <Heading title="График смен экипажа" />
      <p className="ops-note">Смены утверждённых экипажей появляются здесь автоматически. Добавляйте вручную смены, которые прошли или запланированы вне системы.</p>
      <Table headers={["Сотрудник", "Начало смены", "Окончание смены", "Источник"]}>
        {periods.length === 0 && <tr><td className="table-state" colSpan={4}>В графике пока нет смен.</td></tr>}
        {periods.map((period) => <tr key={period.id}><th scope="row">{period.name}</th>
          <td>{period.origin} · {formatDate(dateInput(period.start))} в {timeInput(period.start)}</td>
          <td>{period.destination} · {formatDate(dateInput(period.end))} в {timeInput(period.end)}</td>
          <td>{period.flight_number ? "Рейс " + period.flight_number : "Добавлена вручную"}</td>
        </tr>)}
      </Table>
      <details className="ops-bags ops-timetable-entry">
        <summary>Добавить смену вручную</summary>
        <form className="ops-card ops-actions ops-shift" onSubmit={submit} noValidate>
          <label><span>Сотрудник</span><select name="employee_id" defaultValue="" disabled={operation.pending} aria-invalid={invalid.includes("employee_id") || Boolean(operation.fields.employee_id)}>
            <option value="">Выберите сотрудника</option>
            {employees.map((employee) => <option key={employee.id} value={employee.id}>{employee.name} · {dutyLabel[employee.duty]}</option>)}
          </select></label>
          {[["origin_code", "Аэропорт начала смены", "starts_at", "Начало смены"], ["destination_code", "Аэропорт окончания смены", "ends_at", "Окончание смены"]].map(([airport, airportLabel, time, timeLabel]) => (
            <div className="ops-shift-row" key={airport}>
              <label><span>{airportLabel}</span><select name={airport} defaultValue="" disabled={operation.pending} aria-invalid={invalid.includes(airport) || Boolean(operation.fields[airport])}>
                <option value="">Выберите аэропорт</option>
                {airports.map((item) => <option key={item.code} value={item.code}>{item.city} ({item.code})</option>)}
              </select></label>
              <label><span>{timeLabel} (местное время)</span><input type="datetime-local" name={time}
                min="1900-01-01T00:00" max="9998-12-31T23:59" disabled={operation.pending}
                aria-invalid={invalid.includes(time) || Boolean(operation.fields[time] || operation.fields[time === "starts_at" ? "scheduled_departure" : "scheduled_arrival"])} /></label>
            </div>
          ))}
          <button type="submit" className="button primary" disabled={operation.pending}>Сохранить смену</button>
          {invalid.length > 0 && <p className="form-error" role="alert">Введенные данные не соответствуют требованиям. Выберите сотрудника, аэропорты и время смены.</p>}
          <Status operation={operation} />
        </form>
      </details>
      <div className="ops-actions ops-footer"><Back href={CREW_HOME} /></div>
    </>
  );
}

export function OperationsWorkspace({ route, onError, load = false }) {
  if (!load && route === "#/crew/timetable") return <CrewTimetable onError={onError} />;
  const identifier = /^#\/(?:crew|load-control)\/([1-9]\d*)$/.exec(route)?.[1];
  if (!identifier) return <FlightList load={load} onError={onError} />;
  return load ? <LoadFlight key={identifier} id={identifier} onError={onError} />
    : <CrewFlight key={identifier} id={identifier} onError={onError} />;
}

const noop = () => {};

export function CrewInbox({ token }) {
  const operation = useOperation("/crew/inbox", noop, { token });
  return (
    <main className="workspace ops-workspace">
      <Heading title="Личные уведомления экипажа" />
      {operation.data ? (
        <>
          <p className="ops-note">{operation.data.name}</p>
          <Status operation={operation} />
          <Table headers={["Назначение", "Получено", "Статус"]}>
            {operation.data.messages.length === 0 && <tr><td colSpan={3} className="table-state">Назначений пока нет.</td></tr>}
            {operation.data.messages.map((item) => (
              <tr key={item.id}>
                <th scope="row">{item.message}</th>
                <td>{localTimestamp.format(new Date(item.delivered_at))}</td>
                <td>{item.read_at ? <span className="ops-positive">Прочитано</span> :
                  <button type="button" className="button secondary" disabled={operation.pending} onClick={async () => {
                    const result = await operation.run("/" + item.id + "/read", undefined, "POST", false);
                    if (result === null) operation.retry();
                  }}>Отметить прочитанным</button>}
                </td>
              </tr>
            ))}
          </Table>
        </>
      ) : <Pending operation={operation} />}
    </main>
  );
}
