import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const apiSource = readFileSync(new URL("./api.ts", import.meta.url), "utf8");
const routeSource = readFileSync(new URL("../api/backend/[...path]/route.ts", import.meta.url), "utf8");

test("the backend proxy exports every HTTP method used by the frontend", () => {
  const requestJsonSignature = apiSource.match(/async function requestJson<T>\([\s\S]*?\): Promise<T>/)?.[0] ?? "";
  const frontendMethods = new Set([
    ...[...requestJsonSignature.matchAll(/"(GET|POST|PUT|PATCH|DELETE)"/g)].map(([, method]) => method),
    ...[...apiSource.matchAll(/\bmethod:\s*"(GET|POST|PUT|PATCH|DELETE)"/g)].map(([, method]) => method),
  ]);
  const exportedMethods = new Set(
    [...routeSource.matchAll(/export const (GET|POST|PUT|PATCH|DELETE) = handle;/g)].map(([, method]) => method),
  );
  const missingMethods = [...frontendMethods].filter((method) => !exportedMethods.has(method));

  assert.deepEqual(missingMethods, [], `Backend proxy is missing handlers for: ${missingMethods.join(", ")}`);
});
