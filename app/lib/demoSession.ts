export const DEMO_SESSION_COOKIE = "articog_demo_session";
export const DEMO_SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 7;

const textEncoder = new TextEncoder();

export function getDemoSessionSecret(): string | null {
  const secret = process.env.DEMO_SESSION_SECRET;
  return secret && textEncoder.encode(secret).byteLength >= 32 ? secret : null;
}

function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fromHex(value: string): ArrayBuffer | null {
  if (!/^[\da-f]{64}$/i.test(value)) return null;
  const bytes = new Uint8Array(32);
  for (let index = 0; index < bytes.length; index += 1) {
    bytes[index] = Number.parseInt(value.slice(index * 2, index * 2 + 2), 16);
  }
  return bytes.buffer;
}

async function importHmacKey(secret: string): Promise<CryptoKey> {
  return globalThis.crypto.subtle.importKey(
    "raw",
    textEncoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"],
  );
}

export async function createDemoSessionToken(
  secret: string,
  now = Date.now(),
): Promise<string> {
  const expiresAt = Math.floor(now / 1000) + DEMO_SESSION_MAX_AGE_SECONDS;
  const payload = String(expiresAt);
  const signature = await globalThis.crypto.subtle.sign(
    "HMAC",
    await importHmacKey(secret),
    textEncoder.encode(payload),
  );
  return `${payload}.${toHex(new Uint8Array(signature))}`;
}

export async function verifyDemoSessionToken(
  token: string | undefined,
  secret: string | null,
  now = Date.now(),
): Promise<boolean> {
  if (!token || !secret) return false;
  const [expiresAtText, signatureText, ...extra] = token.split(".");
  if (extra.length > 0 || !/^\d{10}$/.test(expiresAtText)) return false;
  const expiresAt = Number(expiresAtText);
  const nowSeconds = Math.floor(now / 1000);
  if (
    !Number.isSafeInteger(expiresAt) ||
    expiresAt <= nowSeconds ||
    expiresAt > nowSeconds + DEMO_SESSION_MAX_AGE_SECONDS + 1
  ) {
    return false;
  }

  const signature = fromHex(signatureText);
  if (!signature) return false;
  try {
    return await globalThis.crypto.subtle.verify(
      "HMAC",
      await importHmacKey(secret),
      signature,
      textEncoder.encode(expiresAtText),
    );
  } catch {
    return false;
  }
}
