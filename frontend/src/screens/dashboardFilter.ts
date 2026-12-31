import type { RecentProject } from "../types";

/** Client-side filters for the Dashboard's recent-project library. */

export type ProjectAvailabilityFilter = "all" | "available" | "missing";

export function filterRecentProjects(
  projects: RecentProject[],
  query: string,
  availability: ProjectAvailabilityFilter,
): RecentProject[] {
  const tokens = query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);

  return projects.filter((project) => {
    if (availability === "available" && !project.exists) return false;
    if (availability === "missing" && project.exists) return false;
    if (tokens.length === 0) return true;
    const haystack = `${project.name}\n${project.path}`.toLowerCase();
    return tokens.every((token) => haystack.includes(token));
  });
}
