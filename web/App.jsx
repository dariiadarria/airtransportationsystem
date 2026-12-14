import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import { FlightForm } from "./FlightForm.jsx";
import { CHECKIN_HOME, CheckInWorkspace } from "./checkin/CheckIn.jsx";
import { DISRUPTIONS_HOME, DisruptionWorkspace } from "./operations/Disruptions.jsx";
import { CREW_HOME, LOAD_HOME, CrewInbox, OperationsWorkspace } from "./operations/Operations.jsx";
import { Schedule } from "./Schedule.jsx";
import { REPORTS_HOME, Reports } from "./operations/Reports.jsx";
import { PASSENGER_HOME, PassengerHeader, PassengerWorkspace } from "./passenger/Passenger.jsx";

const SCHEDULE = "#/schedule";
const CREATE = "#/schedule/new";

function useRoute() {
  const [route, setRoute] = useState(window.location.hash || SCHEDULE);
  useEffect(() => {
    const update = () => setRoute(window.location.hash || SCHEDULE);
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

function Login({ onLogin, message }) {
  const [error, setError] = useState("");
  const [invalid, setInvalid] = useState({});
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const fields = { login: !values.login.trim(), password: !values.password };
    setInvalid(fields);
    if (fields.login || fields.password) {
      setError("Введенные данные не соответствуют требованиям. Введите логин и пароль.");
      return;
    }
    setPending(true);
    setError("");
    try {
      onLogin(await api("/session", { method: "POST", data: values }));
    } catch (failure) {
      setError(failure.message);
      setInvalid(failure.fields ?? {});
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="login">
      <div className="login-photo" aria-hidden="true" />
      <div className="login-panel">
        <span className="brand login-brand">АвиаПро</span>
        <div className="login-content">
          <h1>Вход в личный кабинет</h1>
          <p>Введите логин и пароль для входа.</p>
          <form onSubmit={submit} noValidate>
            <label>
              <span>Логин</span>
              <input name="login" aria-invalid={Boolean(invalid.login)} autoComplete="username" placeholder="Введите логин" required maxLength={80} />
            </label>
            <label>
              <span>Пароль</span>
              <input type="password" name="password" aria-invalid={Boolean(invalid.password)} autoComplete="current-password" placeholder="Введите пароль" required maxLength={256} />
            </label>
            {(error || message) && <p className="form-error" role="alert">{error || message}</p>}
            <button type="submit" className="button primary login-button" disabled={pending}>
              {pending ? "Вход…" : "Войти"}
            </button>
          </form>
        </div>
      </div>
    </main>
  );
}

function Header({ user, route, onLogout, pending }) {
  const checkIn = user.role === "check_in_agent";
  const hr = user.role === "hr_manager";
  const loading = route === LOAD_HOME || route.startsWith(LOAD_HOME + "/");
  const managing = route === DISRUPTIONS_HOME || route.startsWith(DISRUPTIONS_HOME + "/");
  const reporting = route === REPORTS_HOME;
  const home = checkIn ? CHECKIN_HOME : hr ? CREW_HOME : SCHEDULE;
  const section = checkIn ? "Регистрация" : hr ? "Формирование экипажей" : "Расписание";
  return (
    <header className={checkIn ? "header desk-header" : "header ops-header"}>
      <div className="header-inner">
        <a className="brand" href={home}>АвиаПро</a>
        {(checkIn || hr || user.role === "dispatcher") && (
          <nav aria-label="Основная навигация">
            <a className={loading || managing || reporting ? "ops-nav-link" : "nav-active"} href={home} aria-current={loading || managing || reporting ? undefined : "page"}>{section}</a>
            {user.role === "dispatcher" && <a className={loading ? "nav-active" : "ops-nav-link"} href={LOAD_HOME}
              aria-current={loading ? "page" : undefined}>Контроль загрузки</a>}
            {user.role === "dispatcher" && <a className={managing ? "nav-active" : "ops-nav-link"} href={DISRUPTIONS_HOME}
              aria-current={managing ? "page" : undefined}>Управление рейсами</a>}
            {user.role === "dispatcher" && <a className={reporting ? "nav-active" : "ops-nav-link"} href={REPORTS_HOME}
              aria-current={reporting ? "page" : undefined}>Отчётность</a>}
          </nav>
        )}
        <div className="account">
          <div className="account-name">
            <strong>{user.full_name}</strong>
            {checkIn && <span>Сотрудник регистрации</span>}
            {hr && <span>Менеджер по персоналу</span>}
            {user.role === "dispatcher" && <span>Диспетчер</span>}
          </div>
          <button type="button" className="button secondary" onClick={onLogout} disabled={pending}>
            {pending ? "Выход…" : "Выйти"}
          </button>
        </div>
      </div>
    </header>
  );
}

export function App() {
  const route = useRoute();
  const inboxToken = /^#\/crew-inbox\/([A-Za-z0-9_-]{43})$/.exec(route)?.[1];
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [logoutPending, setLogoutPending] = useState(false);
  const [success, setSuccess] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api("/session", { signal: controller.signal })
      .then(setUser)
      .catch((error) => {
        if (error.name !== "AbortError" && error.status !== 401) setMessage(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (inboxToken) return;
    const home = { check_in_agent: CHECKIN_HOME, hr_manager: CREW_HOME }[user?.role];
    if (home && route !== home && !route.startsWith(home + "/")) window.location.replace(home);
  }, [route, user, inboxToken]);

  function login(account) {
    setUser(account);
    setMessage("");
    const home = { passenger: PASSENGER_HOME, check_in_agent: CHECKIN_HOME, hr_manager: CREW_HOME };
    window.location.hash = home[account.role] ?? SCHEDULE;
  }

  async function logout() {
    setLogoutPending(true);
    setMessage("");
    try {
      await api("/session", { method: "DELETE" });
      setUser(null);
      setSuccess("");
      window.location.hash = SCHEDULE;
    } catch (error) {
      setMessage(error.message);
    } finally {
      setLogoutPending(false);
    }
  }

  const handleError = useCallback((error) => {
    if (error.status !== 401) return;
    setUser(null);
    setSuccess("");
    setMessage("Сеанс завершён. Войдите в систему снова.");
  }, []);

  function saved(flight, editing) {
    setSuccess(editing ? `Рейс ${flight.flight_number} обновлён.` : `Рейс ${flight.flight_number} создан.`);
    window.location.hash = SCHEDULE;
  }

  if (inboxToken) return <CrewInbox key={inboxToken} token={inboxToken} />;
  if (loading) return <main className="centered" role="status">Загрузка…</main>;
  if (!user) return <Login onLogin={login} message={message} />;

  if (user.role === "passenger") {
    const passengerRoute = route.startsWith(PASSENGER_HOME) ? route : PASSENGER_HOME;
    return (
      <>
        <PassengerHeader route={passengerRoute} user={user} onLogout={logout} pending={logoutPending} />
        <main className="passenger-width passenger-workspace">
          {message && <p className="alert" role="alert">{message}</p>}
          <PassengerWorkspace route={passengerRoute} onError={handleError} />
        </main>
      </>
    );
  }

  const flightId = /^#\/schedule\/(\d+)\/edit$/.exec(route)?.[1];
  const editing = Boolean(flightId);
  const showForm = route === CREATE || editing;

  return (
    <>
      <Header user={user} route={route} onLogout={logout} pending={logoutPending} />
      <main className={user.role === "check_in_agent" ? "workspace desk-workspace" : "workspace"}>
        {message && <p className="alert" role="alert">{message}</p>}
        {user.role === "check_in_agent" ? (
          <CheckInWorkspace route={route} onError={handleError} />
        ) : user.role === "hr_manager" ? (
          <OperationsWorkspace key="crew" route={route} onError={handleError} />
        ) : user.role !== "dispatcher" ? (
          <p className="alert">У этой учётной записи нет доступа к расписанию диспетчера.</p>
        ) : (route === LOAD_HOME || route.startsWith(LOAD_HOME + "/")) ? (
          <OperationsWorkspace key="load" route={route} onError={handleError} load />
        ) : (route === DISRUPTIONS_HOME || route.startsWith(DISRUPTIONS_HOME + "/")) ? (
          <DisruptionWorkspace route={route} onError={handleError} />
        ) : route === REPORTS_HOME ? (
          <Reports onError={handleError} />
        ) : showForm ? (
          <FlightForm
            key={flightId ?? "new"}
            flightId={flightId}
            onSaved={saved}
            onError={handleError}
            scheduleHref={SCHEDULE}
          />
        ) : (
          <Schedule
            createHref={CREATE}
            success={success}
            onDismiss={() => setSuccess("")}
            onError={handleError}
          />
        )}
      </main>
    </>
  );
}
