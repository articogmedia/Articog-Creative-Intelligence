import { NextRequest, NextResponse } from "next/server";

function loginRedirect(request: NextRequest, reason?: string): NextResponse {
  const loginUrl = new URL("/login", request.url);
  loginUrl.searchParams.set("next", `${request.nextUrl.pathname}${request.nextUrl.search}`);
  if (reason) loginUrl.searchParams.set("reason", reason);
  return NextResponse.redirect(loginUrl);
}

export async function middleware(request: NextRequest) {
  if (request.nextUrl.pathname === "/login") return NextResponse.next();

  const apiUrl = process.env.ARTICOG_API_URL;
  if (!apiUrl) return loginRedirect(request, "auth_unavailable");

  try {
    const baseUrl = apiUrl.endsWith("/") ? apiUrl : `${apiUrl}/`;
    const authUrl = new URL("api/v1/auth/me", baseUrl);
    if (!["http:", "https:"].includes(authUrl.protocol) || authUrl.username || authUrl.password) {
      return loginRedirect(request, "auth_unavailable");
    }
    const response = await fetch(authUrl, {
      headers: { cookie: request.headers.get("cookie") ?? "" },
      cache: "no-store",
      redirect: "manual",
    });
    if (response.ok) return NextResponse.next();
    return loginRedirect(request);
  } catch {
    return loginRedirect(request, "auth_unavailable");
  }
}

export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|.*\\..*).*)"],
};
