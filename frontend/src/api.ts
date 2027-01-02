import type {
  AppInfo,
  DialogOutcome,
  EngineInfo,
  JobSummary,
  NarrationCandidateResponse,
  NarrationScriptPayload,
  NarrationScriptState,
  NarrationTtsState,
  NarrationApproveResponse,
  NarrationSynthesisStatus,
  ProjectDetail,
  ProjectPreview,
  RecentProject,
  RenderLatest,
  RenderPreflight,
  RenderStartResponse,
  SapiVoice,
  StoredFont,
  TtsConfig,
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

async function fetchArtifact(
  runId: string,
  key: string,
): Promise<{ blob: Blob; contentType: string }> {
  const config = readConfig();
  const path = `/api/projects/render/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(key)}`;
  let response: Response;
  try {
    response = await fetch(`${config.base}${path}`, {
      method: "GET",
      headers: { Authorization: `Bearer ${config.token}` },
    });
  } catch {
    throw new ApiError(
      "Vouchreel's local service is not reachable. Restart the application.",
      "network_error",
      0,
    );
  }
  if (!response.ok) {
    let payload: { error?: { message?: string; code?: string } } | null = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    if (response.status === 401) {
      throw new ApiError(
        "Vouchreel's local session could not be authenticated. Restart the application.",
        "unauthorized",
        401,
      );
    }
    throw new ApiError(
      payload?.error?.message || "The artifact could not be loaded.",
      payload?.error?.code || "render_artifact_not_found",
      response.status,
    );
  }
  return {
    blob: await response.blob(),
    contentType: response.headers.get("Content-Type") || "",
  };
}

export const api = {
  info: () => call<AppInfo>("/api/app/info"),
  recent: () => call<{ projects: RecentProject[] }>("/api/projects/recent"),
  removeRecent: (path: string) =>
    call<{ projects: RecentProject[] }>("/api/projects/recent/remove", {
      method: "POST",
      body: { path },
    }),
  current: () => call<{ project: ProjectDetail | null; missingPath?: string }>("/api/projects/current"),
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
  close: () => call<{ project: null }>("/api/projects/close", { method: "POST", body: {} }),
  chooseFolder: () =>
    call<DialogOutcome>("/api/dialogs/folder", { method: "POST", body: {} }),
  chooseProject: () =>
    call<DialogOutcome>("/api/dialogs/project", { method: "POST", body: {} }),
  chooseFont: () =>
    call<DialogOutcome>("/api/dialogs/font", { method: "POST", body: {} }),
  jobs: () => call<{ jobs: JobSummary[] }>("/api/jobs"),
  job: (id: string) => call<{ job: JobSummary }>(`/api/jobs/${encodeURIComponent(id)}`),
  // GUI-06.2 narration script workspace.
  narration: () =>
    call<{ narration: NarrationScriptState }>("/api/projects/narration"),
  narrationDraft: () =>
    call<NarrationCandidateResponse>("/api/projects/narration/draft", {
      method: "POST",
      body: {},
    }),
  narrationPreview: (script: NarrationScriptPayload) =>
    call<NarrationCandidateResponse>("/api/projects/narration/preview", {
      method: "POST",
      body: { script },
    }),
  narrationSave: (
    script: NarrationScriptPayload,
    scriptSha256: string | null,
  ) =>
    call<{ narration: NarrationScriptState }>("/api/projects/narration/save", {
      method: "POST",
      body: { script, scriptSha256 },
    }),
  // GUI-06.3.1 narration engine configuration.
  narrationTts: () =>
    call<NarrationTtsState>("/api/projects/narration/tts"),
  narrationEngines: () =>
    call<{ engines: EngineInfo[] }>("/api/projects/narration/engines"),
  narrationVoices: () =>
    call<{ voices: SapiVoice[]; error?: string }>(
      "/api/projects/narration/voices",
    ),
  narrationValidateTts: (config: Record<string, unknown>) =>
    call<{ config: TtsConfig }>("/api/projects/narration/tts/validate", {
      method: "POST",
      body: { config },
    }),
  narrationSaveTts: (
    config: Record<string, unknown>,
    documentSha256: string | null,
  ) =>
    call<NarrationTtsState>("/api/projects/narration/tts/save",
      {
        method: "POST",
        body: { config, documentSha256 },
      },
    ),
  // GUI-06.3.2 narration approval lifecycle.
  narrationApprove: () =>
    call<NarrationApproveResponse>("/api/projects/narration/approve", {
      method: "POST",
      body: {},
    }),
  // GUI-06.3.3 narration synthesis.
  narrationSynthesis: () =>
    call<NarrationSynthesisStatus>("/api/projects/narration/synthesis"),
  narrationSynthesize: () =>
    call<{ job: JobSummary }>("/api/projects/narration/synthesize", {
      method: "POST",
      body: {},
    }),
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
  // GUI-05.4 Export Workspace: read models, explicit actions and
  // authenticated artifact streaming (no direct API URL is set on media).
  render: () => call<{ render: RenderLatest }>("/api/projects/render"),
  renderPreflight: () =>
    call<{ preflight: RenderPreflight }>("/api/projects/render/preflight"),
  startRender: () =>
    call<RenderStartResponse>("/api/projects/render/run", {
      method: "POST",
      body: {},
    }),
  openRenderFolder: (runId: string) =>
    call<{ opened: boolean; runId: string }>(
      "/api/projects/render/open-folder",
      { method: "POST", body: { runId } },
    ),
  renderArtifact: (runId: string, key: string) => fetchArtifact(runId, key),
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}
