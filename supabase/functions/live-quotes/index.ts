// Supabase Edge Function: live-quotes. Deploy with verify_jwt OFF (the member's token is checked inside, with Supabase Auth, because the new
// publishable and secret API keys are not JWTs):   supabase functions deploy live-quotes --no-verify-jwt
// Secret it needs:   supabase secrets set UPSTOX_ANALYTICS_TOKEN=<your Upstox Analytics token>
import { handle } from "./core.ts";

const keyOf = (dict: string | undefined, legacy: string | undefined): string | undefined => {
  try { const v = JSON.parse(dict ?? "{}") as Record<string, string>; if (typeof v.default === "string" && v.default) return v.default; } catch { /* not JSON */ }
  return legacy || undefined;
};

Deno.serve((req: Request) => handle(req, {
  fetch: (input, init) => fetch(input, init),
  now: () => Date.now(),
  env: () => ({
    SUPABASE_URL: Deno.env.get("SUPABASE_URL") ?? "",
    UPSTOX_ANALYTICS_TOKEN: Deno.env.get("UPSTOX_ANALYTICS_TOKEN") ?? undefined,
    PUBLISHABLE_KEY: keyOf(Deno.env.get("SUPABASE_PUBLISHABLE_KEYS"), Deno.env.get("SUPABASE_ANON_KEY")),
    SECRET_KEY: keyOf(Deno.env.get("SUPABASE_SECRET_KEYS"), Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")),
  }),
}));
