export class ApiError extends Error {
  constructor(status, detail) {
    super(
      typeof detail === "string"
        ? detail
        : detail?.message ?? "Не удалось выполнить запрос. Повторите попытку.",
    );
    this.status = status;
    this.code = detail?.code;
    this.fields = detail?.fields ?? {};
  }
}

export async function api(path, { method = "GET", data, signal } = {}) {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal,
      ...(data === undefined
        ? {}
        : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError(0, "Нет связи с сервером. Проверьте подключение и повторите попытку.");
  }

  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    throw new ApiError(response.status, body?.detail);
  }
  return body;
}
