import { expect, test } from "@playwright/test";

const password = process.env.AVIAPRO_BROWSER_PASSWORD;

async function requestLogin(request, login) {
  const response = await request.post("/api/session", { data: { login, password } });
  expect(response.ok()).toBeTruthy();
}

async function changeRole(page, name, heading) {
  const logout = page.getByRole("button", { name: "Выйти", exact: true });
  if (await logout.count()) await logout.click();
  await page.getByLabel("Логин").fill(name);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByRole("heading", { name: heading })).toBeVisible();
}

async function prepareFlight(page, browser, number, weights = ["16.5"]) {
  const request = page.context().request;
  const day = new Date(Date.now() + 6 * 86_400_000).toISOString().slice(0, 10);
  await requestLogin(request, "dispatcher");
  const catalog = await (await request.get("/api/schedule/catalog")).json();
  const response = await request.post("/api/flights", { data: {
    flight_number: number, origin_code: "SVO", destination_code: "KZN", fare: "7450",
    aircraft_type_id: catalog.aircraft_types.find((aircraft) => aircraft.name === "Airbus A320").id,
    scheduled_departure: day + (browser === "yandex" ? "T07:25" : "T19:25"),
    scheduled_arrival: day + (browser === "yandex" ? "T08:55" : "T20:55"),
  } });
  expect(response.ok()).toBeTruthy();
  const { id } = await response.json();
  await requestLogin(request, "passenger");
  const booking = await request.post("/api/passenger/bookings", { data: {
    flight_id: id, full_name: "Иванова Анна Игоревна", passport_number: "4518123456",
    phone: "+79000000001", email: "stage4@example.com",
  } });
  expect(booking.ok()).toBeTruthy();
  const { reference } = await booking.json();
  const payment = await request.post("/api/passenger/bookings/" + reference + "/pay", { data: { method: "demo-approved" } });
  expect(payment.ok()).toBeTruthy();
  const { ticket } = await payment.json();
  await requestLogin(request, "dispatcher");
  const opened = await request.post("/api/flights/" + id + "/open-registration");
  expect(opened.ok()).toBeTruthy();
  await requestLogin(request, "checkin");
  const path = "/api/check-in/flights/" + id + "/passengers/" + ticket.ticket_number;
  const { recommended_seat: seat } = await (await request.get(path)).json();
  const assigned = await request.put(path + "/seat", { data: { seat_number: seat } });
  expect(assigned.ok()).toBeTruthy();
  const excess = weights.reduce((sum, weight) => sum + Number(weight), 0) > 23;
  const baggage = await request.put(path + "/baggage", { data: { weights, excess_confirmed: excess } });
  expect(baggage.ok()).toBeTruthy();
  const completed = await request.post(path + "/complete", { data: {} });
  expect(completed.ok()).toBeTruthy();
  await request.delete("/api/session");
}

test("формирование экипажа, личное уведомление и подтверждение загрузки рейса", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  const number = testInfo.project.name === "yandex" ? "АС 826" : "АС 825";
  await prepareFlight(page, testInfo.project.name, number);
  await page.goto("/");
  await changeRole(page, "hr", "Формирование экипажей");
  const request = page.context().request;
  const timetable = await (await request.get("/api/crew/timetable")).json();
  const unavailable = timetable.employees.find((employee) => employee.name === "Олег Зорин");
  const previousDate = new Date(Date.now() + 5 * 86_400_000).toISOString().slice(0, 10);
  const added = await request.post("/api/crew/timetable", { data: {
    employee_id: unavailable.id, origin_code: "SVO", destination_code: "KZN",
    starts_at: previousDate + "T08:00", ends_at: previousDate + "T11:00",
  } });
  expect(added.ok()).toBeTruthy();
  await page.getByRole("row", { name: new RegExp(number) }).getByRole("link", { name: "Выбрать" }).click();
  await expect(page.getByRole("heading", { name: "Требования к экипажу" })).toBeVisible();
  await page.getByRole("button", { name: "Подобрать экипаж автоматически" }).click();
  await expect(page.getByRole("heading", { name: "Экипаж готов к утверждению" })).toBeVisible();
  await expect(page.getByText("Олег Зорин — Предыдущая смена заканчивается в аэропорту KZN, новый рейс вылетает из SVO")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("crew-proposal.png") });
  await page.getByRole("button", { name: "Изменить состав" }).click();
  const candidate = page.getByRole("combobox", { name: /Замена для/ }).first();
  const replacement = await candidate.locator("option").nth(1).textContent();
  await candidate.selectOption({ label: replacement });
  await page.getByRole("button", { name: "К составу" }).click();
  await expect(page.getByRole("row").filter({ hasText: replacement })).toBeVisible();
  await page.getByRole("button", { name: "Утвердить", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Уведомления экипажу" })).toBeVisible();
  const recipient = page.getByRole("row").filter({ hasText: replacement });
  await expect(recipient).toContainText("Доставлено");
  await recipient.getByRole("button", { name: "Выдать личную ссылку" }).click();
  const personal = page.context().waitForEvent("page");
  await recipient.getByRole("link", { name: "Открыть личную ссылку" }).click();
  const inbox = await personal;
  await expect(inbox.getByRole("heading", { name: "Личные уведомления экипажа" })).toBeVisible();
  const messageRow = inbox.getByRole("row", { name: new RegExp(number) });
  await expect(messageRow).toBeVisible();
  await messageRow.getByRole("button", { name: "Отметить прочитанным" }).click();
  await expect(messageRow.getByText("Прочитано", { exact: true })).toBeVisible();
  await inbox.close();
  await page.bringToFront();
  await expect(recipient).toContainText("Прочитано", { timeout: 8000 });
  await expect(page.getByText("Доставлено 6. Прочитано 1.", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "К списку рейсов" }).click();
  await page.getByRole("link", { name: "График смен" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Рейс " + number })).toHaveCount(6);
  await expect(page.getByRole("button", { name: "Сохранить смену" })).not.toBeVisible();
  await changeRole(page, "dispatcher", "Расписание рейсов");
  await page.getByRole("link", { name: "Контроль загрузки" }).click();
  await expect(page.getByRole("heading", { name: "Контроль загрузки" })).toBeVisible();
  await page.getByRole("row", { name: new RegExp(number) }).getByRole("link", { name: "Выбрать" }).click();
  await expect(page.getByText("Утверждённый экипаж: 6 чел.")).toBeVisible();
  await page.getByRole("button", { name: "Рассчитать загрузку" }).click();
  await expect(page.getByRole("heading", { name: "В норме" })).toBeVisible();
  await expect(page.getByText(/^91,5 кг\s*\//)).toBeVisible();
  await page.getByText("Размещение багажа").click();
  await expect(page.getByRole("button", { name: "Отметить выгрузку" })).toHaveCount(0);
  await page.getByRole("combobox", { name: /^Размещение багажа/ }).selectOption("front");
  await expect(page.getByText("Исходные данные изменились. Повторите расчёт.")).toBeVisible();
  await page.getByRole("button", { name: "Рассчитать загрузку" }).click();
  await page.getByRole("button", { name: "Подтвердить расчёт" }).click();
  await expect(page.getByText("Расчёт подтверждён.")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("load-calculation.png") });
  await page.reload();
  await expect(page.getByText("Расчёт подтверждён.")).toBeVisible();
});


test("выгрузка багажа доступна после превышения и требует подтверждения", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  const number = testInfo.project.name === "yandex" ? "АС 828" : "АС 827";
  await prepareFlight(page, testInfo.project.name, number, ["8100", "8000"]);
  await page.goto("/");
  await changeRole(page, "dispatcher", "Расписание рейсов");
  await page.getByRole("link", { name: "Контроль загрузки" }).click();
  await page.getByRole("row", { name: new RegExp(number) }).getByRole("link", { name: "Выбрать" }).click();
  await page.getByRole("button", { name: "Рассчитать загрузку" }).click();
  await expect(page.getByRole("heading", { name: "Превышены допустимые пределы" })).toBeVisible();
  await page.getByText("Размещение багажа").click();
  const bag = page.getByRole("row").filter({ hasText: /8\s100 кг/ });
  await bag.getByRole("button", { name: "Отметить выгрузку" }).click();
  const confirm = bag.getByRole("button", { name: "Подтвердить выгрузку" });
  await expect(confirm).toBeDisabled();
  await bag.getByRole("checkbox", { name: "Багаж выгружен из самолёта" }).check();
  await confirm.click();
  await expect(bag.getByText("Выгружен из самолёта", { exact: true })).toBeVisible();
  await expect(page.getByText("Исходные данные изменились. Повторите расчёт.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Отметить выгрузку" })).toHaveCount(0);
  await bag.getByRole("button", { name: "Вернуть в задний отсек" }).click();
  await expect(bag.getByRole("combobox")).toHaveValue("rear");
});
