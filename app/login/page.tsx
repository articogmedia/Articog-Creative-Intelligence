"use client";

import Image from "next/image";
import { FormEvent, useEffect, useState } from "react";
import { isDemoMode, loginDemoUser, loginUser, ReviewApiError } from "../lib/api";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [demoMode, setDemoMode] = useState(false);

  useEffect(() => {
    setDemoMode(isDemoMode());
    const reason = new URLSearchParams(window.location.search).get("reason");
    if (reason === "auth_not_configured") {
      setError("The app is not configured. Contact your administrator.");
    } else if (reason === "auth_unreachable" || reason === "auth_unavailable") {
      setError("The login service could not be reached. Try again shortly.");
    }
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      if (isDemoMode()) {
        await loginDemoUser(email, password);
      } else {
        await loginUser(email, password);
      }
      const requestedPath = new URLSearchParams(window.location.search).get("next");
      const destination =
        requestedPath?.startsWith("/") && !requestedPath.startsWith("//")
          ? requestedPath
          : "/";
      window.location.assign(destination);
    } catch (loginError) {
      if (loginError instanceof ReviewApiError) {
        if (loginError.status === 429 || loginError.code === "LOGIN_RATE_LIMITED") {
          setError("Too many sign-in attempts. Wait a little while, then try again.");
        } else if (loginError.status === 401 || loginError.code === "INVALID_CREDENTIALS") {
          setError("Email or password is incorrect. Check your details and try again.");
        } else if (
          loginError.code === "BACKEND_NOT_CONFIGURED" ||
          loginError.code === "BACKEND_CONFIGURATION_ERROR"
        ) {
          setError("The app is not configured. Contact your administrator.");
        } else if (loginError.code === "BACKEND_UNAVAILABLE") {
          setError("The login service could not be reached. Try again shortly.");
        } else if (loginError.code === "DEMO_SESSION_NOT_CONFIGURED") {
          setError("Demo sign-in is not configured. Contact your administrator.");
        } else {
          setError("Sign-in failed. Please try again.");
        }
      } else {
        setError("The login service could not be reached. Try again shortly.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-card" aria-labelledby="login-title">
        <Image
          className="login-logo"
          src="/articog-logo-white.png"
          alt="Articog"
          width={88}
          height={88}
          priority
        />
        <p className="eyebrow">Creative intelligence workspace</p>
        <h1 id="login-title">Sign in</h1>
        <p className="small muted">Use the account provided by your workspace administrator.</p>
        <form className="login-form" onSubmit={submit}>
          <label htmlFor="login-email">
            Email
            <input
              id="login-email"
              className="input"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label htmlFor="login-password">
            Password
            <input
              id="login-password"
              className="input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>
          {error && (
            <p className="error-message" role="alert" aria-live="assertive">
              {error}
            </p>
          )}
          <button
            className="btn login-submit"
            type="submit"
            disabled={submitting}
            aria-busy={submitting}
          >
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>
        {demoMode && (
          <p className="small muted login-demo-note">
            Demo workspace: sample data only. Nothing is uploaded or saved.
          </p>
        )}
      </section>
    </main>
  );
}
