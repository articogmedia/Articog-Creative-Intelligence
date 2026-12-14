import { NextRequest, NextResponse } from "next/server";
import {
  DEMO_SESSION_COOKIE,
  getDemoSessionSecret,
  verifyDemoSessionToken,
} from "./app/lib/demoSession";

let developmentHealthCheck: Promise<void> | null = null;
let developmentConfigurationWarningLogged = false;

function loginRedirect(request: NextRequest, reason?: string): NextResponse {
  const loginUrl = new URL("/login", request.url);
  loginUrl.searchParams.set("next", `${request.nextUrl.pathname}${request.nextUrl.search}`);
  if (reason) loginUrl.searchParams.set("reason", reason);
  return NextResponse.redirect(loginUrl);
}

async function warnAboutDevelopmentBackend(apiUrl: string | undefined): Promise<void> {
  if (process.env.NODE_ENV !== "development") return;
  if (!apiUrl) {
    if (!developmentConfigurationWarningLogged) {
      console.warn("[Articog] ARTICOG_API_URL is not configured.");
      developmentConfigurationWarningLogged = true;
    }
    return;
  }
  if (developmentHealthCheck) {
    await developmentHealthCheck;
    return;
  }

  developmentHealthCheck = (async () => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2000);
    try {
      const baseUrl = apiUrl.endsWith("/") ? apiUrl : `${apiUrl}/`;
      const healthUrl = new URL("health", baseUrl);
      if (!["http:", "https:"].includes(healthUrl.protocol) || healthUrl.username || healthUrl.password) {
        throw new Error("Invalid backend URL.");
      }
      const response = await fetch(healthUrl, {
        cache: "no-store",
        redirect: "manual",
        signal: controller.signal,
      });
      if (response.status === 404 || response.status >= 500) {
        console.warn("[Articog] Backend /health endpoint is unreachable; check backend availability.");
      }
    } catch {
      console.warn("[Articog] Backend /health endpoint is unreachable; check ARTICOG_API_URL and backend availability.");
    } finally {
      clearTimeout(timeout);
    }
  })();
  await developmentHealthCheck;
}

export async function middleware(request: NextRequest) {
  const apiUrl = process.env.ARTICOG_API_URL;
  if (process.env.DEMO_MODE === "true") {
    if (request.nextUrl.pathname === "/login") return NextResponse.next();
    const demoSession = request.cookies.get(DEMO_SESSION_COOKIE)?.value;
    if (await verifyDemoSessionToken(demoSession, getDemoSessionSecret())) {
      return NextResponse.next();
    }
    return loginRedirect(request);
  }

  await warnAboutDevelopmentBackend(apiUrl);

  if (request.nextUrl.pathname === "/login") return NextResponse.next();

  if (!apiUrl) return loginRedirect(request, "auth_not_configured");

  try {
    const baseUrl = apiUrl.endsWith("/") ? apiUrl : `${apiUrl}/`;
    const authUrl = new URL("api/v1/auth/me", baseUrl);
    if (!["http:", "https:"].includes(authUrl.protocol) || authUrl.username || authUrl.password) {
      return loginRedirect(request, "auth_not_configured");
    }
    const response = await fetch(authUrl, {
      headers: { cookie: request.headers.get("cookie") ?? "" },
      cache: "no-store",
      redirect: "manual",
    });
    if (response.ok) return NextResponse.next();
    if (response.status === 404 || response.status >= 500) {
      return loginRedirect(request, "auth_unreachable");
    }
    return loginRedirect(request);
  } catch {
    return loginRedirect(request, "auth_unreachable");
  }
}

export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|.*\\..*).*)"],
};
