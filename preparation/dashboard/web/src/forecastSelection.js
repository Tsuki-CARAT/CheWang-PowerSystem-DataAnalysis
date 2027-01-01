import { ref } from "vue";

// The same tab owns one choice, including reload and browser back/forward.
const key = "cpw.forecast.model";
export const forecastModel = ref(
  sessionStorage.getItem(key) === "full82" ? "full82" : "v5",
);
export function chooseForecast(next) {
  if (!["v5", "full82"].includes(next)) throw new Error("未知预测版本");
  sessionStorage.setItem(key, next);
  forecastModel.value = next;
}
