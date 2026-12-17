// Cloudflare Worker: fetches Yahoo prices for your intraday page (free plan)
const SITE = "https://testyfautomation.github.io"; // only your site may use this helper
const SYMBOL = /^[A-Z0-9&^.\-]{1,20}$/;

export default {
  async fetch(request) {
    const cors = { "Access-Control-Allow-Origin": SITE, "Vary": "Origin" };
    const url = new URL(request.url);
    const s = url.searchParams.get("s");
    const i = url.searchParams.get("i") || "5m";
    if (!s || !SYMBOL.test(s) || !["5m", "15m"].includes(i)) {
      return new Response("bad request", { status: 400, headers: cors });
    }
    const api = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(s)}?interval=${i}&range=5d`;
    const r = await fetch(api, { headers: { "User-Agent": "Mozilla/5.0" }, cf: { cacheTtl: 30, cacheEverything: true } });
    return new Response(r.body, {
      status: r.status,
      headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "public, max-age=30" },
    });
  },
};
