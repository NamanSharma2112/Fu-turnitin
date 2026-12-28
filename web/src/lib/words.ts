// Numbers, dates and sizes in words.

export function count(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
}

export function times(n: number): string {
  return n === 1 ? "once" : `${n.toLocaleString("en-GB")} times`;
}

export function date(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

export function time(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function size(bytes: number): string {
  const units = ["bytes", "KB", "MB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 ? Number(value.toFixed(1)) : Math.round(value)} ${units[unit]}`;
}

export function list(items: string[], how: "and" | "or" = "and"): string {
  return new Intl.ListFormat("en-GB", { type: how === "and" ? "conjunction" : "disjunction" }).format(items);
}
