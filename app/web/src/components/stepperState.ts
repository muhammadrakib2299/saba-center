/** Where one step of a horizontal stepper stands against the current one. */
export function stepState(index: number, current: number): "done" | "active" | "todo" {
  if (index < current) return "done";
  return index === current ? "active" : "todo";
}
