import { expect, test } from "@playwright/test";

test("диспетчер сохраняет отчёт, открывает его снова и скачивает PDF и Excel", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  const number = testInfo.project.name === "yandex" ? "АС 963" : "АС 962";
  const request = page.context().request;
  const day = new Date(Date.now() + 10 * 86_400_000).toISOString().slice(0, 10);
  const login = await request.post("/api/session", { data: {
    login: "dispatcher", password: process.env.AVIAPRO_BROWSER_PASSWORD,
  } });
  expect(login.ok()).toBeTruthy();
  const catalog = await (await request.get("/api/schedule/catalog")).json();
  const created = await request.post("/api/flights", { data: {
    flight_number: number, origin_code: "SVO", destination_code: "KZN", fare: "5400",
    aircraft_type_id: catalog.aircraft_types[0].id,
    scheduled_departure: day + "T08:30", scheduled_arrival: day + "T12:30",
  } });
  expect(created.ok()).toBeTruthy();
  await page.goto("/");
  await page.getByRole("link", { name: "Отчётность" }).click();
  await page.getByLabel("Дата начала").fill(day);
  await page.getByLabel("Дата окончания").fill(day);
  await page.getByRole("button", { name: "Сформировать" }).click();
  await expect(page.getByRole("status")).toContainText("За выбранный период данных нет");
  await page.getByRole("button", { name: "Коммерческая загрузка" }).click();
  await page.getByRole("button", { name: "Сформировать" }).click();
  await expect(page.getByRole("row", { name: new RegExp(number) })).toBeVisible();
  await page.getByText("Экспорт", { exact: true }).click();
  for (const [label, extension] of [["PDF", ".pdf"], ["Excel", ".xlsx"]]) {
    const pending = page.waitForEvent("download");
    await page.getByRole("link", { name: label, exact: true }).click();
    expect((await pending).suggestedFilename()).toContain(extension);
  }
  await page.reload();
  await page.getByText("Сохранённые отчёты", { exact: true }).click();
  await page.getByRole("button", { name: /Коммерческая загрузка ·/ }).first().click();
  await expect(page.getByRole("heading", { name: "Коммерческая загрузка" })).toBeVisible();
});
