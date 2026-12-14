import { expect, test } from "@playwright/test";

const password = process.env.AVIAPRO_BROWSER_PASSWORD;

async function loginRequest(request, login) {
  expect((await request.post("/api/session", { data: { login, password } })).ok()).toBeTruthy();
}

test("диспетчер обрабатывает задержку, перебронирует пассажира и видит начисления и доставку", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  const destination = testInfo.project.name === "yandex" ? "KUF" : "UFA";
  const number = testInfo.project.name === "yandex" ? "АС 894" : "АС 891";
  const alternativeNumber = testInfo.project.name === "yandex" ? "АС 895" : "АС 892";
  const day = new Date(Date.now() + 8 * 86_400_000).toISOString().slice(0, 10);
  const request = page.context().request;
  await loginRequest(request, "dispatcher");
  const catalog = await (await request.get("/api/schedule/catalog")).json();
  const common = {
    origin_code: "SVO", destination_code: destination,
    fare: "5400", aircraft_type_id: catalog.aircraft_types[0].id,
  };
  const created = await request.post("/api/flights", { data: {
    ...common, flight_number: number, scheduled_departure: day + "T08:00", scheduled_arrival: day + "T12:00",
  } });
  expect(created.ok()).toBeTruthy();
  const { id } = await created.json();
  expect((await request.post("/api/flights", { data: {
    ...common, flight_number: alternativeNumber, scheduled_departure: day + "T14:00", scheduled_arrival: day + "T18:00",
  } })).ok()).toBeTruthy();
  await loginRequest(request, "passenger");
  const passenger = await request.post("/api/passenger/bookings", { data: {
    flight_id: id, full_name: "Иванова Анна Игоревна", passport_number: "4518123456",
    phone: "+79000000001", email: "disruption@example.com",
  } });
  expect(passenger.ok()).toBeTruthy();
  const { reference } = await passenger.json();
  const payment = await request.post("/api/passenger/bookings/" + reference + "/pay", { data: { method: "demo-approved" } });
  expect(payment.ok()).toBeTruthy();
  const { ticket } = await payment.json();
  await loginRequest(request, "dispatcher");

  await page.goto("/");
  await page.getByRole("link", { name: "Управление рейсами" }).click();
  await page.getByRole("row", { name: new RegExp(number) }).getByRole("link", { name: "Выбрать" }).click();
  await page.getByRole("button", { name: "Оформить задержку" }).click();
  await page.getByLabel("Категория причины").selectOption("carrier");
  await page.getByLabel("Причина", { exact: true }).fill("Позднее прибытие самолёта");
  await page.getByLabel(/Расчётное время вылета/).fill(day + "T11:00");
  await page.getByRole("button", { name: "Подтвердить изменение" }).click();
  await expect(page.getByRole("heading", { name: "Перебронирование" })).toBeVisible();
  const row = page.getByRole("row", { name: /Иванова Анна/ });
  await expect(row.getByRole("combobox", { name: /Новый рейс/ }).locator("option:checked")).toContainText(alternativeNumber);
  await row.getByRole("combobox", { name: /Место для/ }).selectOption({ label: "1C" });
  await page.getByRole("button", { name: "Подтвердить перебронирование" }).click();
  await expect(page.getByRole("heading", { name: "Компенсации" })).toBeVisible();
  await expect(row).toContainText(/1\s200,00/);
  await page.getByRole("button", { name: "Открыть рассылку" }).click();
  await expect(page.getByRole("heading", { name: "Уведомления пассажирам" })).toBeVisible();
  await expect(page.getByText(new RegExp("Новый рейс " + alternativeNumber))).toBeVisible();
  await expect(row.getByText("Канал не настроен")).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath("disruption-deliveries.png") });

  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.getByLabel("Логин").fill("passenger");
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByRole("link", { name: "Мои билеты" })).toBeVisible();
  await page.getByRole("link", { name: "Мои билеты" }).click();
  await page.getByRole("link", { name: "Открыть билет № " + ticket.ticket_number }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Электронный билет" })).toBeVisible();
  await expect(page.getByText(alternativeNumber, { exact: true })).toBeVisible();
  await expect(page.getByText("Билет № " + ticket.ticket_number)).toBeVisible();
  await expect(page.getByText(/Место 1C/)).toBeVisible();
});
