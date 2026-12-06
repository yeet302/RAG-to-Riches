/** API timing fields remain milliseconds; display durations consistently in seconds. */
export const duration = (milliseconds: number): string => `${(milliseconds / 1000).toFixed(3)} seconds`;

/** A timing step's name as people read it: "agent:logs" -> "Logs", "answer_generation" -> "Answer generation". */
export function stepLabel(name: string): string {
  const text = name.replace('agent:', '').replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}
