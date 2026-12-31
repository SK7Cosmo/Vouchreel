import {
  collectionScrollDelta,
  type CollectionRect,
} from "../src/screens/collectionScroll";
import { filterRecentProjects } from "../src/screens/dashboardFilter";
import type { RecentProject } from "../src/types";

function assert(condition: unknown, message: string): void {
  if (!condition) throw new Error(message);
}

function rect(top: number, bottom: number, left = 0, right = 100): CollectionRect {
  return { top, bottom, left, right };
}

// --- Collection scrolling -------------------------------------------------

// Visible item: no movement.
assert(
  collectionScrollDelta(rect(0, 300), rect(100, 140), "vertical") === 0,
  "visible vertical item must not scroll",
);
assert(
  collectionScrollDelta(rect(0, 300), rect(100, 140, 10, 90), "horizontal") === 0,
  "visible horizontal item must not scroll",
);

// Item above the viewport: scroll back, leaving the comfort margin.
const above = collectionScrollDelta(rect(100, 400), rect(20, 60), "vertical");
assert(above === 20 - (100 + 8), "item above viewport should scroll up with margin");

// Item below the viewport: scroll forward, leaving the comfort margin.
const below = collectionScrollDelta(rect(0, 300), rect(280, 320), "vertical");
assert(below === 320 - (300 - 8), "item below viewport should scroll down with margin");

// Horizontal math mirrors vertical math on the left/right edges.
assert(
  collectionScrollDelta(rect(0, 100, 0, 300), rect(0, 100, 280, 320), "horizontal") ===
    320 - (300 - 8),
  "horizontal end overflow should scroll right",
);
assert(
  collectionScrollDelta(rect(0, 100, 100, 400), rect(0, 100, 20, 60), "horizontal") ===
    20 - (100 + 8),
  "horizontal start overflow should scroll left",
);

// Oversized item aligns its start rather than its end.
const oversized = collectionScrollDelta(rect(0, 200), rect(-10, 300), "vertical");
assert(oversized < 0, "oversized item should align against the leading margin");

// --- Dashboard project filters -------------------------------------------

const projects: RecentProject[] = [
  { path: "C:/work/alpha", name: "Alpha", lastOpenedAt: null, exists: true },
  { path: "C:/archive/beta", name: "Beta", lastOpenedAt: null, exists: false },
  { path: "D:/demo/onboarding", name: "Onboarding", lastOpenedAt: null, exists: true },
];

assert(filterRecentProjects(projects, "", "all").length === 3, "empty filter keeps all");
assert(filterRecentProjects(projects, "", "available").length === 2, "available filter");
assert(filterRecentProjects(projects, "", "missing").length === 1, "missing filter");
assert(
  filterRecentProjects(projects, "ALPHA", "all").map((p) => p.name).join() === "Alpha",
  "name matching is case-insensitive",
);
assert(
  filterRecentProjects(projects, "archive", "all").map((p) => p.name).join() === "Beta",
  "path matching works",
);
assert(
  filterRecentProjects(projects, "demo onboarding", "available").map((p) => p.name).join() ===
    "Onboarding",
  "multi-token matching requires every token",
);
assert(
  filterRecentProjects(projects, "beta", "available").length === 0,
  "availability and query filters combine",
);
assert(
  filterRecentProjects(projects, "no-such-project", "all").length === 0,
  "non-matching query returns empty list",
);

console.log("layout utility checks passed");
