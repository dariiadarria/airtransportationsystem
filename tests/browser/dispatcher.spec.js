import { expect, test } from "@playwright/test";

const login = process.env.AVIAPRO_BROWSER_LOGIN;
const password = process.env.AVIAPRO_BROWSER_PASSWORD;

test.beforeAll(() => {
  if (!login || !password) throw new Error("Укажите AVIAPRO_BROWSER_LOGIN и AVIAPRO_BROWSER_PASSWORD.");
});

async function signIn(page) {
  await page.goto("/");
  await page.getByLabel("Логин").fill(login);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Расписание рейсов" })).toBeVisible();
}

test("вход, создание, редактирование и сохранение рейса после перезагрузки", async ({ page }, testInfo) => {
  const number = testInfo.project.name === "yandex" ? "АС 638" : "АС 636";
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Вход в личный кабинет" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("login.png") });
  await signIn(page);
  await page.getByRole("link", { name: "Создать рейс" }).click();
  const form = page.getByRole("form", { name: "Создать рейс" });

  await form.getByLabel("Номер рейса").fill(number);
  await form.getByLabel("Аэропорт вылета").selectOption("SVO");
  await form.getByLabel("Аэропорт прилёта").selectOption("PEE");
  await form.getByLabel("Дата вылета").fill("2026-12-18");
  await form.getByLabel("Время вылета").fill("20:00");
  await form.getByLabel("Дата прилёта").fill("2026-12-19");
  await form.getByLabel("Время прилёта").fill("00:10");
  await form.getByLabel("Тип воздушного судна").selectOption({ label: "Airbus A320" });
  await page.screenshot({ path: testInfo.outputPath("create-flight.png") });
  await form.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByRole("status").filter({ hasText: number })).toHaveText(`Рейс ${number} создан.`);

  let row = page.getByRole("row", { name: new RegExp(number) });
  await expect(row).toContainText("Москва → Пермь");
  await expect(row).toContainText("Запланирован");
  await page.screenshot({ path: testInfo.outputPath("schedule.png") });
  await row.getByRole("link", { name: "Открыть" }).click();
  await expect(page.getByRole("heading", { name: `Редактировать рейс ${number}` })).toBeVisible();
  await page.getByLabel("Время вылета").fill("19:45");
  await page.screenshot({ path: testInfo.outputPath("edit-flight.png") });
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByRole("status").filter({ hasText: number })).toHaveText(`Рейс ${number} обновлён.`);

  await page.reload();
  row = page.getByRole("row", { name: new RegExp(number) });
  await expect(row).toContainText("19:45");
  await page.getByRole("button", { name: "Выйти" }).click();
  await expect(page.getByRole("heading", { name: "Вход в личный кабинет" })).toBeVisible();
});

test("ошибка входа и локализованная ошибка маршрута", async ({ page }) => {
  await page.goto("/");
  const loginField = page.getByLabel("Логин");
  const passwordField = page.getByLabel("Пароль");
  await loginField.fill("x".repeat(90));
  await expect(loginField).toHaveValue("x".repeat(80));
  await passwordField.fill("x".repeat(270));
  await expect(passwordField).toHaveValue("x".repeat(256));
  await loginField.fill(login);
  await passwordField.fill("неверный пароль");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Неверный логин или пароль.");

  await signIn(page);
  await page.getByRole("link", { name: "Создать рейс" }).click();
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByRole("alert")).toHaveText("Введенные данные не соответствуют требованиям");
  await expect(page.getByLabel("Номер рейса")).toHaveAttribute("aria-invalid", "true");
  const flightNumber = page.getByLabel("Номер рейса");
  await flightNumber.fill("А".repeat(25));
  await expect(flightNumber).toHaveValue("А".repeat(20));
  await flightNumber.fill("АС 637");
  await expect(page.getByLabel("Дата вылета")).toHaveAttribute("max", "9998-12-31");
  await page.getByLabel("Аэропорт вылета").selectOption("SVO");
  await page.getByLabel("Аэропорт прилёта").selectOption("SVO");
  await page.getByLabel("Дата вылета").fill("2026-12-18");
  await page.getByLabel("Время вылета").fill("12:00");
  await page.getByLabel("Дата прилёта").fill("2026-12-18");
  await page.getByLabel("Время прилёта").fill("13:00");
  await page.getByLabel("Тип воздушного судна").selectOption({ label: "Airbus A320" });
  await page.getByRole("button", { name: "Сохранить" }).click();

  await expect(page.getByRole("alert")).toHaveText("Введенные данные не соответствуют требованиям");
  await expect(page.getByText("Аэропорты вылета и прилёта должны отличаться.")).toBeVisible();
  await expect(page.getByLabel("Аэропорт прилёта")).toHaveAttribute("aria-invalid", "true");
  await page.getByRole("link", { name: "Отмена" }).click();
  await expect(page.getByRole("heading", { name: "Расписание рейсов" })).toBeVisible();
  await expect(page.getByRole("row", { name: /АС 637/ })).toHaveCount(0);
});


test("диспетчер меняет статус, подтверждает архивирование и видит архив", async ({ page }, testInfo) => {
  const number = testInfo.project.name === "yandex" ? "АС 698" : "АС 697";
  const day = new Date(Date.now() + 4 * 86_400_000).toISOString().slice(0, 10);
  const request = page.context().request;
  expect((await request.post("/api/session", { data: { login, password } })).ok()).toBeTruthy();
  const catalog = await (await request.get("/api/schedule/catalog")).json();
  const flight = await request.post("/api/flights", { data: {
    flight_number: number, origin_code: "SVO", destination_code: "KZN", fare: "5400",
    aircraft_type_id: catalog.aircraft_types[0].id,
    scheduled_departure: day + "T08:00", scheduled_arrival: day + "T10:00",
  } });
  expect(flight.ok()).toBeTruthy();
  await page.goto("/");
  const row = page.getByRole("row", { name: new RegExp(number) });
  for (const [status, label] of [["delayed", "Задержан"], ["cancelled", "Отменён"]]) {
    await row.getByRole("link", { name: "Управление рейсом" }).click();
    if (status === "cancelled") await page.getByRole("button", { name: "Оформить новое изменение" }).click();
    await page.getByRole("button", { name: status === "delayed" ? "Оформить задержку" : "Оформить отмену" }).click();
    await page.getByLabel("Категория причины").selectOption("carrier");
    await page.getByLabel("Причина", { exact: true }).fill("Технические работы");
    if (status === "delayed") await page.getByLabel(/Расчётное время вылета/).fill(day + "T12:00");
    await page.getByRole("button", { name: "Подтвердить изменение" }).click();
    await page.getByRole("button", { name: "Подтвердить перебронирование" }).click();
    await expect(page.getByRole("heading", { name: "Компенсации" })).toBeVisible();
    await page.getByRole("link", { name: "Расписание", exact: true }).click();
    await expect(row.getByText(label, { exact: true })).toBeVisible();
  }
  await row.getByRole("button", { name: "В архив" }).click();
  await row.getByRole("button", { name: "Подтвердить архивирование" }).click();
  await expect(row).toHaveCount(0);
  await page.getByRole("button", { name: "Архив рейсов" }).click();
  await expect(row.getByText("Отменён", { exact: true })).toBeVisible();
});
