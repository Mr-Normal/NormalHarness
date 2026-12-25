export const BRIDGE = "http://127.0.0.1:8790";
export const ACCENTS = ["#6CE0D5", "#EE8C41", "#9DBA80", "#F7E8AF", "#E96573", "#FEC460"];
export const PROVIDERS = ["local", "openai", "deepseek", "anthropic", "openrouter", "custom"];
export const PRIO = ["P0", "P1", "P2"];

/* пустой fallback, если бэкенд не запущен */
export const SEED = {
  settings: { runner: false },
  workers: [
    { id: "w-anymodel", name: "AnyModel · nemotron-3.5", provider: "custom",
      url: "https://anymodel.org/v1", key: "",
      model: "am/nemotron-3.5-lightning-30b-a3b", max: 2, color: "#6CE0D5", params: { mode: "api" } },
    { id: "w-local", name: "Локальная модель (llama.cpp)", provider: "local",
      url: "http://127.0.0.1:8080/v1", key: "", model: "qwen2.5-coder-32b", max: 1, color: "#9DBA80", params: { mode: "api" } }
  ],
  roles: [
    { id: "architect", name: "Архитектор", color: "#6CE0D5", workerIds: ["w-anymodel"], ask: true, askInstr: "",
      instr: "Ты — архитектор. Прими решение, не пиши реализацию.", tools: {} },
    { id: "developer", name: "Разработчик", color: "#EE8C41", workerIds: ["w-anymodel"], ask: false, askInstr: "",
      instr: "Ты — разработчик. Работай строго в рамках тикета.", tools: {} },
    { id: "analyst", name: "Аналитик", color: "#9DBA80", workerIds: ["w-anymodel"], ask: true, askInstr: "",
      instr: "Ты — аналитик. Отдели факты от гипотез.", tools: {} },
    { id: "writer", name: "Техписатель", color: "#F7E8AF", workerIds: ["w-anymodel"], ask: false, askInstr: "",
      instr: "Ты — техписатель. Описывай только подтверждённое.", tools: {} }
  ],
  tickets: [], questions: [], nextTicketId: 101
};
