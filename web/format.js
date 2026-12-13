const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});

export function formatDate(date) {
  return dateFormat.format(new Date(`${date}T00:00:00Z`)).replace(/\sг\.$/, "");
}

export function dateInput(value) {
  return value.slice(0, 10);
}

export function timeInput(value) {
  return value.slice(11, 16);
}

export const dateLimits = { min: "1900-01-01", max: "9998-12-31" };
