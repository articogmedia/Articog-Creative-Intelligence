import { NextRequest, NextResponse } from "next/server";
import {
  createDemoSessionToken,
  DEMO_SESSION_COOKIE,
  DEMO_SESSION_MAX_AGE_SECONDS,
  getDemoSessionSecret,
} from "../../lib/demoSession";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function demoModeDisabled(): NextResponse {
  return NextResponse.json(
    { detail: { code: "DEMO_MODE_DISABLED", message: "Demo sign-in is disabled." } },
    { status: 404 },
  );
}

function hasSameOrigin(request: NextRequest): boolean {
  return request.headers.get("origin") === request.nextUrl.origin;
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  if (process.env.DEMO_MODE !== "true") return demoModeDisabled();
  if (!hasSameOrigin(request)) {
    return NextResponse.json(
      { detail: { code: "ORIGIN_NOT_ALLOWED", message: "The request origin is not allowed." } },
      { status: 403 },
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { detail: { code: "INVALID_DEMO_CREDENTIALS", message: "Enter an email and password." } },
      { status: 400 },
    );
  }
  if (
    typeof body !== "object" ||
    body === null ||
    !("email" in body) ||
    typeof body.email !== "string" ||
    !body.email.trim() ||
    !("password" in body) ||
    typeof body.password !== "string" ||
    body.password.length === 0
  ) {
    return NextResponse.json(
      { detail: { code: "INVALID_DEMO_CREDENTIALS", message: "Enter an email and password." } },
      { status: 400 },
    );
  }

  const secret = getDemoSessionSecret();
  if (!secret) {
    return NextResponse.json(
      {
        detail: {
          code: "DEMO_SESSION_NOT_CONFIGURED",
          message: "Demo sign-in is not configured on this server.",
        },
      },
      { status: 503 },
    );
  }

  const token = await createDemoSessionToken(secret);
  const response = NextResponse.json({ signed_in: true });
  response.cookies.set(DEMO_SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: DEMO_SESSION_MAX_AGE_SECONDS,
  });
  return response;
}

export async function DELETE(request: NextRequest): Promise<NextResponse> {
  if (process.env.DEMO_MODE !== "true") return demoModeDisabled();
  if (!hasSameOrigin(request)) {
    return NextResponse.json(
      { detail: { code: "ORIGIN_NOT_ALLOWED", message: "The request origin is not allowed." } },
      { status: 403 },
    );
  }
  const response = new NextResponse(null, { status: 204 });
  response.cookies.set(DEMO_SESSION_COOKIE, "", {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 0,
  });
  return response;
}
