import { expect, test } from "@playwright/test";

const password = process.env.AVIAPRO_BROWSER_PASSWORD;

async function login(page, name, heading) {
  await page.getByLabel("Логин").fill(name);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByRole("heading", { name: heading })).toBeVisible();
}

test("сотрудник регистрирует пассажира и багаж, затем открывает посадочный талон и бирку", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  const number = testInfo.project.name === "yandex" ? "АС 671" : "АС 670";
  const day = new Date(Date.now() + 4 * 86_400_000).toISOString().slice(0, 10);
  await page.goto("/");
  await login(page, "dispatcher", "Расписание рейсов");
  await page.getByRole("link", { name: "Создать рейс" }).click();
  const form = page.getByRole("form", { name: "Создать рейс" });
  await form.getByLabel("Номер рейса").fill(number);
  await form.getByLabel("Аэропорт вылета").selectOption("SVO");
  await form.getByLabel("Аэропорт прилёта").selectOption("PEE");
  await form.getByLabel("Дата вылета").fill(day);
  await form.getByLabel("Время вылета").fill("10:00");
  await form.getByLabel("Дата прилёта").fill(day);
  await form.getByLabel("Время прилёта").fill("14:00");
  await form.getByLabel("Тип воздушного судна").selectOption({ label: "Airbus A320" });
  await form.getByLabel("Тариф, ₽").fill("7100");
  await form.getByRole("button", { name: "Сохранить" }).click();
  const scheduleRow = page.getByRole("row", { name: new RegExp(number) });
  await expect(scheduleRow).toBeVisible();
  const flightId = /\/schedule\/(\d+)\/edit$/.exec(await scheduleRow.getByRole("link", { name: "Открыть" }).getAttribute("href"))[1];
  await page.getByRole("button", { name: "Выйти" }).click();
  await expect(page.getByRole("heading", { name: "Вход в личный кабинет" })).toBeVisible();

  const passenger = await page.context().request.post("/api/session", { data: { login: "passenger", password } });
  expect(passenger.ok()).toBeTruthy();
  const booking = await page.context().request.post("/api/passenger/bookings", { data: {
    flight_id: Number(flightId), full_name: "Орлова Анна Игоревна", passport_number: "4518123456",
    phone: "+79000000001", email: "anna@example.com",
  } });
  expect(booking.ok()).toBeTruthy();
  const { reference } = await booking.json();
  const payment = await page.context().request.post("/api/passenger/bookings/" + reference + "/pay", { data: { method: "demo-approved" } });
  expect(payment.ok()).toBeTruthy();
  const { ticket } = await payment.json();
  await page.context().request.delete("/api/session");

  await login(page, "dispatcher", "Расписание рейсов");
  await scheduleRow.getByRole("button", { name: "Открыть регистрацию" }).click();
  await expect(page.getByRole("status").filter({ hasText: number })).toContainText("Открыта регистрация");
  await page.getByRole("button", { name: "Выйти" }).click();
  await login(page, "checkin", "Регистрация пассажиров и багажа");
  await expect(page.getByText("Сотрудник регистрации")).toBeVisible();
  await page.evaluate(() => history.replaceState(null, "", "#/schedule"));
  const restored = await page.reload();
  expect(restored.headers()["cache-control"]).toBe("no-cache");
  await expect(page).toHaveURL(/#\/registration$/);
  await expect(page.getByRole("heading", { name: "Регистрация пассажиров и багажа" })).toBeVisible();

  const flight = page.getByRole("row", { name: new RegExp(number) });
  await expect(flight).toContainText("Регистрация открыта");
  await page.screenshot({ path: testInfo.outputPath("registration-flights.png") });
  await flight.getByRole("link", { name: "Выбрать" }).click();
  await expect(page.getByRole("heading", { name: "Пассажиры рейса" })).toBeVisible();
  await expect(page.getByRole("row", { name: /Орлова Анна/ })).toContainText(ticket.ticket_number);
  await page.getByRole("button", { name: "Сканировать штрихкод" }).click();
  await page.getByLabel("Штрихкод посадочного талона").fill("BP0000000000000000");
  await page.getByRole("button", { name: "Найти пассажира" }).click();
  await expect(page.getByRole("alert")).toContainText("Пассажир с таким билетом не найден");
  await page.getByRole("button", { name: "Ввести номер билета" }).click();
  const ticketInput = page.getByLabel("Номер билета", { exact: true });
  await ticketInput.pressSequentially("a-12");
  await expect(ticketInput).toHaveValue("12");
  await ticketInput.press("Enter");
  await expect(page.getByRole("alert")).toContainText("13 цифр");
  await ticketInput.fill(ticket.ticket_number);
  await page.screenshot({ path: testInfo.outputPath("registration-manifest.png") });
  await ticketInput.press("Enter");

  await expect(page.getByRole("heading", { name: "Выбор места" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Рекомендовано для центровки/ })).toBeVisible();
  const options = page.getByLabel("Другое свободное место");
  const alternateSeat = await options.locator("option").nth(1).evaluate((option) => option.value);
  await options.selectOption(alternateSeat);
  await page.screenshot({ path: testInfo.outputPath("registration-seat.png") });
  await page.getByRole("button", { name: "Сохранить место " + alternateSeat }).click();
  await expect(page.getByRole("heading", { name: "Регистрация багажа" })).toBeVisible();

  const weight = page.getByLabel("Вес багажа, кг");
  await weight.fill("-34");
  await expect(weight).toHaveValue("");
  await weight.fill("24,25");
  await expect(page.getByText("Превышение нормы на 1,25 кг.")).toBeVisible();
  await page.getByRole("button", { name: "Сохранить вес" }).click();
  await expect(page.getByRole("alert")).toContainText("Подтвердите оплату перевеса");
  await page.getByRole("checkbox", { name: "Доплата вне системы подтверждена" }).check();
  await page.getByRole("button", { name: "Сохранить вес" }).click();
  await expect(page.getByRole("status")).toContainText("Вес багажа сохранён");
  await page.reload();
  await expect(page.getByLabel("Вес багажа, кг")).toHaveValue("24,25");
  await expect(page.getByRole("checkbox", { name: "Доплата вне системы подтверждена" })).toBeChecked();
  await page.screenshot({ path: testInfo.outputPath("registration-baggage.png") });

  await page.getByRole("button", { name: "Печать бирки" }).click();
  await expect(page.getByRole("heading", { name: "Пассажир зарегистрирован" })).toBeVisible();
  const barcode = page.getByRole("img", { name: /Штрихкод бирки \d{12}/ });
  await expect(barcode).toBeVisible();
  await expect.poll(() => barcode.evaluate((element) => element.naturalWidth)).toBeGreaterThan(0);
  for (const name of ["Открыть посадочный талон (PDF)", "Открыть багажные бирки (PDF)"]) {
    const link = page.getByRole("link", { name });
    await expect(link).toBeVisible();
    const response = await page.request.get(await link.getAttribute("href"));
    expect(response.ok()).toBeTruthy();
    expect(response.headers()["content-type"]).toBe("application/pdf");
    expect((await response.body()).subarray(0, 4).toString()).toBe("%PDF");
  }
  await page.screenshot({ path: testInfo.outputPath("registration-complete.png") });
  await page.getByRole("link", { name: "К списку пассажиров" }).click();
  await expect(page.getByRole("row", { name: /Орлова Анна/ })).toContainText("Зарегистрирован");
});
