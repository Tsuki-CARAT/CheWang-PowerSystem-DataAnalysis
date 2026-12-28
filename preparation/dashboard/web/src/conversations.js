export function readTurns(storage) {
  try {
    const data = JSON.parse(storage.getItem("cpwHistory") || "[]");
    if (!Array.isArray(data)) return [];
    return data
      .filter((t) => typeof t?.q === "string")
      .map((t, i) => ({
        ...t,
        turnId: t.turnId || "legacy-" + i,
        thread: t.thread || "legacy-" + i,
      }));
  } catch {
    return [];
  }
}

export function groupTurns(turns, filter = "", onlyStars = false) {
  const key = filter.trim().toLowerCase();
  const groups = new Map();
  for (const t of turns) {
    if (!groups.has(t.thread))
      groups.set(t.thread, {
        id: t.thread,
        title: t.q,
        turns: [],
        matches: [],
      });
    const group = groups.get(t.thread);
    group.turns.push(t);
    if (
      (!onlyStars || t.star) &&
      (!key || (t.q + " " + (t.conclusion || "")).toLowerCase().includes(key))
    )
      group.matches.push(t);
  }
  return [...groups.values()]
    .filter((g) => g.matches.length)
    .sort(
      (a, b) => turns.indexOf(b.turns.at(-1)) - turns.indexOf(a.turns.at(-1)),
    );
}
export function nextContext(base, previous) {
  const source = previous?.scope || base;
  return {
    ...source,
    district: previous?.link?.focus || source.district,
    previous: previous?.q,
  };
}
export function groupDate(ts, now = new Date()) {
  if (!ts) return "早期记录";
  const day = new Date(ts);
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (day >= today) return "今天";
  today.setDate(today.getDate() - 1);
  if (day >= today) return "昨天";
  today.setDate(today.getDate() - 6);
  return day >= today ? "近七天" : "更早";
}
