// Cloudflare Worker: fetches Yahoo prices for your intraday and live-board pages (free plan)
const SITE = "https://testyfautomation.github.io"; // only your site may use this helper
const SYMBOL = /^[A-Z0-9&^.\-]{1,20}$/;

export default {
  async fetch(request) {
    const cors = { "Access-Control-Allow-Origin": SITE, "Vary": "Origin" };
    const url = new URL(request.url);

    // Batch of up to 40 stocks: small price summaries for the live board
    const batch = url.searchParams.get("b");
    if (batch) {
      const symbols = batch.split(",").filter((x) => SYMBOL.test(x)).slice(0, 40);
      const rows = await Promise.all(symbols.map(async (s) => {
        try {
          const r = await fetch(
            `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(s)}?interval=1d&range=1d`,
            { headers: { "User-Agent": "Mozilla/5.0" }, cf: { cacheTtl: 60, cacheEverything: true } });
          if (!r.ok) return null;
          const m = (await r.json()).chart.result[0].meta;
          return { s, p: m.regularMarketPrice, pc: m.chartPreviousClose ?? m.previousClose,
                   h: m.regularMarketDayHigh, l: m.regularMarketDayLow, v: m.regularMarketVolume,
                   t: m.regularMarketTime, hi: m.fiftyTwoWeekHigh, lo: m.fiftyTwoWeekLow };
        } catch (e) { return null; }
      }));
      return new Response(JSON.stringify(rows.filter(Boolean)), {
        headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "public, max-age=60" } });
    }

    // One stock with 5 days of candles: for the intraday page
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
