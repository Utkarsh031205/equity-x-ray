/**
 * Server-side proxy to the FastAPI backend. Keeps the backend URL and the optional API access token on the
 * server; the browser only ever talks to this origin.
 */
const BACKEND = process.env.BACKEND_URL ?? "http://localhost:8000";
const TOKEN = process.env.API_ACCESS_TOKEN;
const PASS_HEADERS = ["content-type", "content-disposition", "retry-after"];

async function forward(req: Request, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const url = new URL(req.url);
  const target = `${BACKEND}/api/${path.map(encodeURIComponent).join("/")}${url.search}`;
  const headers = new Headers();
  const ct = req.headers.get("content-type");
  if (ct) headers.set("content-type", ct);
  if (TOKEN) headers.set("authorization", `Bearer ${TOKEN}`);
  const init: RequestInit = { method: req.method, headers, cache: "no-store" };
  if (!["GET", "HEAD"].includes(req.method)) init.body = await req.arrayBuffer();
  let res: Response;
  try {
    res = await fetch(target, init);
  } catch {
    return Response.json(
      { detail: `Backend unreachable at ${BACKEND}. Start it with: cd backend && uv run uvicorn app.main:app` },
      { status: 502 },
    );
  }
  const out = new Headers();
  for (const h of PASS_HEADERS) {
    const v = res.headers.get(h);
    if (v) out.set(h, v);
  }
  return new Response(res.body, { status: res.status, headers: out });
}

export const GET = forward;
export const POST = forward;
export const DELETE = forward;
export const PUT = forward;
