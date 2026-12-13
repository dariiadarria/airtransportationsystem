import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import { FlightForm } from "./FlightForm.jsx";
import { CHECKIN_HOME, CheckInWorkspace } from "./checkin/CheckIn.jsx";
import { Schedule } from "./Schedule.jsx";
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
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    if (!values.login.trim() || !values.password) {
      setError("Введите логин и пароль.");
      return;
    }
    setPending(true);
    setError("");
    try {
      onLogin(await api("/session", { method: "POST", data: values }));
    } catch (failure) {
      setError(failure.message);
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
              <input name="login" autoComplete="username" placeholder="Введите логин" required maxLength={80} />
            </label>
            <label>
              <span>Пароль</span>
              <input type="password" name="password" autoComplete="current-password" placeholder="Введите пароль" required maxLength={256} />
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

function Header({ user, onLogout, pending }) {
  const checkIn = user.role === "check_in_agent";
  const home = checkIn ? CHECKIN_HOME : SCHEDULE;
  return (
    <header className={checkIn ? "header desk-header" : "header"}>
      <div className="header-inner">
        <a className="brand" href={home}>АвиаПро</a>
        {(checkIn || user.role === "dispatcher") && (
          <nav aria-label="Основная навигация">
            <a className="nav-active" href={home} aria-current="page">{checkIn ? "Регистрация" : "Расписание"}</a>
          </nav>
        )}
        <div className="account">
          <div className="account-name">
            <strong>{user.full_name}</strong>
            {checkIn && <span>Сотрудник регистрации</span>}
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
    if (user?.role === "check_in_agent" && route !== CHECKIN_HOME && !route.startsWith(CHECKIN_HOME + "/")) {
      window.location.replace(CHECKIN_HOME);
    }
  }, [route, user]);

  function login(account) {
    setUser(account);
    setMessage("");
    const home = { passenger: PASSENGER_HOME, check_in_agent: CHECKIN_HOME };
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
      <Header user={user} onLogout={logout} pending={logoutPending} />
      <main className={user.role === "check_in_agent" ? "workspace desk-workspace" : "workspace"}>
        {message && <p className="alert" role="alert">{message}</p>}
        {user.role === "check_in_agent" ? (
          <CheckInWorkspace route={route} onError={handleError} />
        ) : user.role !== "dispatcher" ? (
          <p className="alert">У этой учётной записи нет доступа к расписанию диспетчера.</p>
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
