// Rough browser-step estimate for a navigation goal, used only to warn before a run hits its step cap.
// ponytail: keyword heuristic calibrated on SauceDemo runs (within ~1-3 steps); swap for an LLM estimate if it misleads.
const ACTION =
  /\b(click|tap|press|choose|select|pick|enter|type|fill|submit|add|remove|open|navigate|go to|visit|upload|toggle|scroll|hover|drag|sign in|log in|sign out|log out|logout)\b/gi;
const NUMBERS: Record<string, number> = { two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10 };

export function estimateSteps(goal: string): number {
  // "choose 'A', then 'B', then 'C'" is one verb but three actions.
  const listed = (goal.match(/\bthen\s+['"‘“]/gi) ?? []).length;
  // Drop quoted UI labels so "click 'Add to cart'" counts once.
  const text = goal.replace(/(^|\s)['"‘“][^'"’”]*['"’”](?=\W|$)/g, "$1");
  let steps = (text.match(ACTION) ?? []).length + listed;
  // "click Add on all six products" repeats the action per item.
  for (const m of text.matchAll(/\b(?:click|add|select|remove|tap)\b[^.]*?\b(?:all|each of(?: the)?) (\w+)/gi)) {
    steps += (NUMBERS[m[1].toLowerCase()] ?? (Number(m[1]) || 1)) - 1;
  }
  // Login is a fill plus a click; every run ends with a finish step.
  if (/\b(sign in|log in)\b/i.test(text)) steps += 1;
  return steps + 1;
}

// The estimate runs 1-3 steps low (verification steps aren't in the goal text), so keep a 2-step margin.
export const overBudget = (goal: string, maxSteps: number) => estimateSteps(goal) > maxSteps - 2;
