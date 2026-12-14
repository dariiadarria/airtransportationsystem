import { useEffect, useState } from "react";
import { api } from "../api.js";
import { formatDate } from "../format.js";
import { Table } from "./Operations.jsx";
export const REPORTS_HOME = "#/reports";

const types = {
  departures: "По вылетам",
  commercial: "Коммерческая загрузка",
  safety: "Авиационная безопасность",
};

const description = {
  departures: "В отчёт войдут вылетевшие рейсы. Время местное для каждого аэропорта.",
  commercial: "Занятость считается по оплаченным билетам, вес багажа — с учётом выгрузки.",
  safety: "Проверки загрузки, превышения по массе и центровке, утверждение экипажей.",
};

function period({ start, end }) {
  return start === end ? formatDate(start) : formatDate(start) + " — " + formatDate(end);
}

function ReportResult({ report, onBack }) {
  const exportUrl = "/api/reports/" + report.id + "/export/";
  return (
    <>
      <h1>{report.title}</h1>
      <p className="ops-note">{period(report)} ／ Отчёт сохранён</p>
      <Table headers={report.columns}>
        {report.rows.map((row) => (
          <tr key={row[1]}>{row.map((value, index) => <td key={report.columns[index]}>{value}</td>)}</tr>
        ))}
      </Table>
      <div className="ops-card ops-footer">
        <dl className="ops-metrics">{Object.entries(report.totals).map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}</dl>
      </div>
      <div className="ops-actions ops-footer">
        <details className="schedule-action">
          <summary className="button primary">Экспорт</summary>
          <div className="ops-actions">
            <a className="button secondary" href={exportUrl + "pdf"}>PDF</a>
            <a className="button secondary" href={exportUrl + "xlsx"}>Excel</a>
          </div>
        </details>
        <button type="button" className="button secondary" onClick={onBack}>Изменить параметры</button>
      </div>
    </>
  );
}

export function Reports({ onError }) {
  const [kind, setKind] = useState("departures");
  const [history, setHistory] = useState([]);
  const [report, setReport] = useState(null);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [empty, setEmpty] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (report) return;
    const controller = new AbortController();
    api("/reports", { signal: controller.signal }).then(setHistory).catch((failure) => {
      if (failure.name !== "AbortError") {
        setError(failure.message);
        onError(failure);
      }
    });
    return () => controller.abort();
  }, [report, onError]);

  async function load(path, options) {
    setPending(true);
    setError("");
    setEmpty(false);
    try {
      const result = await api(path, options);
      const snapshot = options ? result.report : result;
      if (!snapshot) {
        setEmpty(true);
        return;
      }
      setKind(snapshot.kind);
      setStart(snapshot.start);
      setEnd(snapshot.end);
      setReport(snapshot);
    } catch (failure) {
      setError(failure.message);
      onError(failure);
    } finally {
      setPending(false);
    }
  }

  if (report) return <ReportResult report={report} onBack={() => setReport(null)} />;
  return (
    <>
      <h1>Отчётность</h1>
      <p className="ops-note">Выберите тип отчёта и период формирования.</p>
      <form className="ops-card" onSubmit={(event) => {
        event.preventDefault();
        if (start > end) {
          setEmpty(false);
          setError("Дата начала должна быть не позже даты окончания.");
          return;
        }
        load("/reports", { method: "POST", data: { kind, start, end } });
      }}>
        <div className="report-types" role="group" aria-label="Тип отчёта">
          {Object.entries(types).map(([value, name]) => (
            <button type="button" key={value} aria-pressed={kind === value}
              disabled={pending} className={"button " + (kind === value ? "primary" : "secondary")}
              onClick={() => { setKind(value); setError(""); setEmpty(false); }}>{name}</button>
          ))}
        </div>
        <div className="report-dates ops-actions">
          <label><span>Дата начала</span><input type="date" required min="1900-01-01" max="9998-12-31"
            value={start} onChange={(event) => { setStart(event.target.value); setError(""); setEmpty(false); }} disabled={pending} /></label>
          <label><span>Дата окончания</span><input type="date" required min="1900-01-01" max="9998-12-31"
            value={end} onChange={(event) => { setEnd(event.target.value); setError(""); setEmpty(false); }} disabled={pending} /></label>
        </div>
        <p className="ops-note">{description[kind]}</p>
        <button type="submit" className="button primary" disabled={pending}>{pending ? "Формирование…" : "Сформировать"}</button>
        {empty && <p className="notice" role="status">За выбранный период данных нет. Измените период или тип отчёта.</p>}
        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
      {history.length > 0 && (
        <details className="ops-card ops-footer notice-feed">
          <summary>Сохранённые отчёты</summary>
          <ul>{history.map((item) => (
            <li key={item.id}><button className="button secondary" type="button" disabled={pending}
              onClick={() => load("/reports/" + item.id)}>{item.title} · {period(item)} · № {item.id}</button></li>
          ))}</ul>
        </details>
      )}
    </>
  );
}
