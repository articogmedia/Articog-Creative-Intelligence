import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type StreamingRequestInit = RequestInit & { duplex?: "half" };

async function proxy(request: NextRequest, path: string[]) {
  const isHealthRoute = path.length === 1 && path[0] === "health";
  const isVersionedApiRoute = path[0] === "api" && path[1] === "v1";
  if ((!isHealthRoute && !isVersionedApiRoute) || path.some((part) => part === "." || part === "..")) {
    return Response.json({ detail: { code: "NOT_FOUND", message: "Backend route not found." } }, { status: 404 });
  }

  const apiUrl = process.env.ARTICOG_API_URL;
  const apiToken = process.env.ARTICOG_API_TOKEN;
  if (!apiUrl || !apiToken) {
    return Response.json(
      { detail: { code: "BACKEND_NOT_CONFIGURED", message: "The review API is not configured." } },
      { status: 503 },
    );
  }

  let target: URL;
  try {
    target = new URL(`${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`, apiUrl.endsWith("/") ? apiUrl : `${apiUrl}/`);
    if (!["http:", "https:"].includes(target.protocol) || target.username || target.password) {
      throw new Error("Invalid API URL.");
    }
  } catch {
    return Response.json(
      { detail: { code: "BACKEND_CONFIGURATION_ERROR", message: "The review API URL is invalid." } },
      { status: 503 },
    );
  }

  const headers = new Headers();
  headers.set("Authorization", `Bearer ${apiToken}`);
  for (const headerName of ["accept", "content-type", "idempotency-key", "range"]) {
    const value = request.headers.get(headerName);
    if (value) headers.set(headerName, value);
  }

  const init: StreamingRequestInit = {
    method: request.method,
    headers,
    cache: "no-store",
  };
  if (!["GET", "HEAD"].includes(request.method)) {
    init.body = request.body;
    init.duplex = "half";
  }

  try {
    const upstream = await fetch(target, init);
    const responseHeaders = new Headers();
    for (const headerName of [
      "content-type",
      "cache-control",
      "retry-after",
      "content-range",
      "accept-ranges",
      "content-length",
    ]) {
      const value = upstream.headers.get(headerName);
      if (value) responseHeaders.set(headerName, value);
    }
    return new Response(upstream.body, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch {
    return Response.json(
      { detail: { code: "BACKEND_UNAVAILABLE", message: "The review API could not be reached." } },
      { status: 503 },
    );
  }
}

type RouteContext = { params: Promise<{ path: string[] }> };

async function handle(request: NextRequest, context: RouteContext) {
  const { path } = await context.params;
  return proxy(request, path);
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const DELETE = handle;
