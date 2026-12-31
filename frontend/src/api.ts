import type {
  AppInfo,
  JobSummary,
  ProjectDetail,
  ProjectPreview,
  RecentProject,
  StoredFont,
  VerificationLatest,
  WorkflowDocument,
} from "./types";

declare global {
  interface Window {
    __VOUCHREEL_BOOTSTRAP__?: { token: string; apiBase: string };
  }
}

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;

  constructor(
    message: string,
    code: string,
    status: number,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

interface ApiConfig {
  base: string;
  token: string;
}

function readConfig(): ApiConfig {
  const params = new URLSearchParams(window.location.search);
  const queryApi = params.get("api");
  const queryToken = params.get("token");
  const bootstrap = window.__VOUCHREEL_BOOTSTRAP__;
  return {
    base: queryApi || bootstrap?.apiBase || "",
    token: queryToken || bootstrap?.token || "",
  };
}

async function call<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const config = readConfig();
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {
    Authorization: `Bearer ${config.token}`,
  };
  let body: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  let response: Response;
  try {
    response = await fetch(`${config.base}${path}`, { method, headers, body });
  } catch {
    throw new ApiError(
      "Vouchreel's local service is not reachable. Restart the application.",
      "network_error",
      0,
    );
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const error = (
      payload as {
        error?: { code?: string; message?: string; details?: Record<string, unknown> };
      } | null
    )?.error;
    if (response.status === 401) {
      throw new ApiError(
        "Vouchreel's local session could not be authenticated. Restart the application.",
        "unauthorized",
        401,
      );
    }
    throw new ApiError(
      error?.message || "The request could not be completed.",
      error?.code || "request_failed",
      response.status,
      error?.details && typeof error.details === "object" ? error.details : {},
    );
  }
  return payload as T;
}

export const api = {
  info: () => call<AppInfo>("/api/app/info"),
  recent: () => call<{ projects: RecentProject[] }>("/api/projects/recent"),
  current: () => call<{ project: ProjectDetail | null }>("/api/projects/current"),
  preview: (name: string, parent: string) =>
    call<ProjectPreview>("/api/projects/preview", {
      method: "POST",
      body: { name, parent },
    }),
  create: (name: string, parent: string) =>
    call<{ project: ProjectDetail }>("/api/projects/create", {
      method: "POST",
      body: { name, parent },
    }),
  open: (path: string) =>
    call<{ project: ProjectDetail }>("/api/projects/open", {
      method: "POST",
      body: { path },
    }),
  document: () =>
    call<{ document: WorkflowDocument | null }>("/api/projects/document"),
  // Typed contract for the validated document update (GUI-02.4 save flow).
  updateDocument: (
    patch: Record<string, unknown>,
    documentSha256?: string,
  ) =>
    call<{ document: WorkflowDocument }>("/api/projects/update", {
      method: "POST",
      body: { patch, documentSha256 },
    }),
  // Branding edits are saved to the sidecar file when one is referenced, or
  // to the inline branding mapping otherwise.
  updateBranding: (
    values: Record<string, unknown>,
    documentSha256?: string,
    brandingSha256?: string,
  ) =>
    call<{ document: WorkflowDocument }>("/api/projects/branding", {
      method: "POST",
      body: { values, documentSha256, brandingSha256 },
    }),
  // Copies a picked .ttf/.otf font into the open project's fonts/ directory
  // and returns its project-relative reference.
  uploadFont: (path: string) =>
    call<{ font: StoredFont }>("/api/projects/branding/font", {
      method: "POST",
      body: { path },
    }),
  close: () => call<{ project: null }>("/api/projects/close", { method: "POST" }),
  chooseFolder: () =>
    call<{ path: string | null }>("/api/dialogs/folder", { method: "POST" }),
  chooseProject: () =>
    call<{ path: string | null }>("/api/dialogs/project", { method: "POST" }),
  chooseFont: () =>
    call<{ path: string | null }>("/api/dialogs/font", { method: "POST" }),
  jobs: () => call<{ jobs: JobSummary[] }>("/api/jobs"),
  job: (id: string) => call<{ job: JobSummary }>(`/api/jobs/${encodeURIComponent(id)}`),
  // Latest GUI-run (or output/verification/) verification report, verbatim.
  verification: () =>
    call<{ verification: VerificationLatest }>("/api/projects/verification"),
  // Starts a real verification run of the saved project as a tracked job;
  // poll `job(id)` until it reaches a terminal state. Not cancellable.
  runVerification: () =>
    call<{ job: JobSummary }>("/api/projects/verification/run", {
      method: "POST",
      body: {},
    }),
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}
