import { expect, test } from "@playwright/test";

const password = process.env.AVIAPRO_BROWSER_PASSWORD;

async function login(page, name, heading) {
  await page.getByLabel("Логин").fill(name);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByRole("heading", { name: heading })).toBeVisible();
}

test("диспетчер создаёт рейс, пассажир покупает билет и открывает экран Telegram", async ({ page }, testInfo) => {
  const number = testInfo.project.name === "yandex" ? "АС 642" : "АС 640";
  const day = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
  await page.goto("/");
  await login(page, "dispatcher", "Расписание рейсов");
  await page.getByRole("link", { name: "Создать рейс" }).click();
  const form = page.getByRole("form", { name: "Создать рейс" });
  await form.getByLabel("Номер рейса").fill(number);
  await form.getByLabel("Аэропорт вылета").selectOption("SVO");
  await form.getByLabel("Аэропорт прилёта").selectOption("KZN");
  await form.getByLabel("Дата вылета").fill(day);
  await form.getByLabel("Время вылета").fill("09:15");
  await form.getByLabel("Дата прилёта").fill(day);
  await form.getByLabel("Время прилёта").fill("11:40");
  await form.getByLabel("Тип воздушного судна").selectOption({ label: "Airbus A320" });
  const fare = form.getByLabel("Тариф, ₽");
  await fare.fill("123456789,00");
  await expect(fare).toHaveValue("");
  await fare.fill("5490,25");
  await form.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByRole("row", { name: new RegExp(number) })).toBeVisible();
  await page.getByRole("button", { name: "Выйти" }).click();
  await login(page, "passenger", "Куда полетим?");

  await page.getByRole("combobox", { name: "Откуда", exact: true }).selectOption("SVO");
  await page.getByRole("combobox", { name: "Куда", exact: true }).selectOption("KZN");
  await page.getByLabel("Дата вылета").fill(day);
  const price = page.getByRole("combobox", { name: "Цена билета", exact: true });
  await price.selectOption("custom");
  const maximum = page.getByLabel("Максимальная цена, ₽");
  await maximum.fill("123456789");
  await expect(maximum).toHaveValue("");
  await maximum.pressSequentially("-aE+.,");
  await expect(maximum).toHaveValue("");
  await page.keyboard.insertText("-5000");
  await expect(maximum).toHaveValue("");
  await page.getByRole("button", { name: "Найти рейсы" }).click();
  await expect(page.getByRole("alert")).toContainText("предел стоимости");
  await maximum.fill("0");
  await page.getByRole("button", { name: "Найти рейсы" }).click();
  await expect(page.getByRole("alert")).toContainText("больше нуля");
  await expect(maximum).toHaveAttribute("aria-invalid", "true");
  await maximum.fill("");
  await maximum.pressSequentially("5000");
  await maximum.pressSequentially("-x");
  await expect(maximum).toHaveValue("5000");
  await page.getByRole("button", { name: "Найти рейсы" }).click();
  await expect(page.getByText("По заданным параметрам доступных рейсов нет.")).toBeVisible();
  await page.getByRole("link", { name: "Изменить поиск" }).click();
  await expect(maximum).toHaveValue("5000");
  await price.selectOption("10000");
  await page.screenshot({ path: testInfo.outputPath("flight-search.png") });
  await page.getByRole("button", { name: "Найти рейсы" }).click();
  const result = page.getByRole("article").filter({ hasText: number });
  await expect(result).toBeVisible();
  await expect(result).toContainText(/5\s490,25/);
  await page.screenshot({ path: testInfo.outputPath("flight-results.png") });
  await result.getByRole("link", { name: "Забронировать" }).click();
  const name = page.getByLabel("Фамилия, имя, отчество");
  const passport = page.getByLabel("Серия и номер паспорта");
  const phone = page.getByLabel("Номер телефона");
  const email = page.getByLabel("Электронная почта");

  for (const field of [name, passport, phone, email]) {
    await field.fill("");
  }
  await passport.fill("7y8t7v7tvc");
  await expect(passport).toHaveValue("");
  await passport.fill("45181234567");
  await expect(passport).toHaveValue("");
  await phone.pressSequentially("-a+");
  await expect(phone).toHaveValue("");
  await phone.fill("79000000001");
  await expect(phone).toHaveValue("");
  await name.fill("Орлова2");
  await expect(name).toHaveValue("");
  await name.fill("А".repeat(161));
  await expect(name).toHaveValue("");
  await email.fill("anna<@example.com");
  await expect(email).toHaveValue("");
  await email.fill("a".repeat(245) + "@example.com");
  await expect(email).toHaveValue("");

  await name.fill("Орлова");
  await passport.fill("451812345");
  await phone.fill("900000001");
  await email.fill("anna@example");
  await page.getByRole("button", { name: "Подтвердить бронь" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  for (const field of [name, passport, phone, email]) {
    await expect(field).toHaveAttribute("aria-invalid", "true");
  }

  await name.fill("Орлова Анна Игоревна");
  await passport.fill("4518123456");
  await phone.fill("9000000001");
  await email.fill("anna@example.com");
  await page.getByRole("button", { name: "Подтвердить бронь" }).click();
  await expect(page.getByText("Ожидает оплаты")).toBeVisible();
  await page.getByRole("link", { name: "Оплатить", exact: true }).click();

  await page.getByRole("radio", { name: /0518/ }).check();
  await page.getByRole("button", { name: /^Оплатить/ }).click();
  await expect(page.getByRole("alert")).toContainText("Оплата не прошла");
  await page.getByRole("radio", { name: /4242/ }).check();
  await page.getByRole("button", { name: /^Оплатить/ }).click();
  await expect(page.getByRole("heading", { name: "Электронный билет" })).toBeVisible();
  await expect(page.getByRole("img", { name: "QR-код электронного билета" })).toBeVisible();
  await expect(page.getByText(/Билет № [0-9]{13}/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("electronic-ticket.png") });

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Скачать PDF" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^ticket-[0-9]{13}\.pdf$/);
  await download.saveAs(testInfo.outputPath(download.suggestedFilename()));
  await page.reload();
  await expect(page.getByRole("heading", { name: "Электронный билет" })).toBeVisible();
  await page.getByRole("link", { name: "Посмотреть статус в Telegram" }).click();
  await expect(page.getByRole("heading", { name: "Статус рейса в Telegram" })).toBeVisible();
  await expect(page.getByText("Telegram-бот пока не подключён.", { exact: false })).toBeVisible();
  await page.getByRole("link", { name: "Вернуться к билету" }).click();
  await expect(page.getByRole("heading", { name: "Электронный билет" })).toBeVisible();
});
