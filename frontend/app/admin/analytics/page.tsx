'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/auth-context';
import AdminAPI from '@/lib/admin-api';

type Row = Record<string, any>;
const inr = (n: any) => (n == null ? '–' : '₹' + Number(n).toLocaleString('en-IN', { maximumFractionDigits: 0 }));
const num = (n: any) => (n == null ? '–' : Number(n).toLocaleString('en-IN'));
const pct = (n: any) => (n == null ? '–' : (Number(n) * 100).toFixed(1) + '%');

/** Loads one analytics endpoint; every panel fails on its own so one bad query doesn't blank the page. */
function useAnalytics<T = any>(path: string, params: Record<string, string | number | undefined> = {}) {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true });
  const key = JSON.stringify(params);
  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: undefined }));
    AdminAPI.analytics<T>(path, JSON.parse(key))
      .then((data) => setState({ data, loading: false }))
      .catch((e) => setState({ error: e.message, loading: false }));
  }, [path, key]);
  useEffect(load, [load]);
  return { ...state, reload: load };
}

function Panel({ title, note, state, children }: { title: string; note?: string; state: { loading: boolean; error?: string; reload: () => void }; children: React.ReactNode }) {
  return (
    <section className="bg-white rounded-2xl border border-gray-100 p-6">
      <h2 className="text-lg font-bold text-gray-900">{title}</h2>
      {note && <p className="text-sm text-gray-500 mb-4">{note}</p>}
      {state.loading ? (
        <div className="h-32 animate-pulse bg-gray-50 rounded-xl" />
      ) : state.error ? (
        <div className="text-sm text-red-600">
          {state.error}{' '}
          <button className="underline" onClick={state.reload}>Retry</button>
        </div>
      ) : (
        children
      )}
    </section>
  );
}

function Table({ cols, rows }: { cols: { key: string; label: string; fmt?: (v: any) => string }[]; rows: Row[] }) {
  if (!rows.length) return <p className="text-sm text-gray-400">No data yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-gray-500 border-b border-gray-100">
            {cols.map((c) => <th key={c.key} className="py-2 pr-4 font-medium">{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-gray-50">
              {cols.map((c) => <td key={c.key} className="py-2 pr-4 text-gray-800">{c.fmt ? c.fmt(r[c.key]) : r[c.key] ?? '–'}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Dependency-free SVG chart: bars for daily revenue plus a 7-day average line. */
function RevenueChart({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="text-sm text-gray-400">No data yet.</p>;
  const W = 800, H = 220, P = 28;
  const max = Math.max(1, ...rows.map((r) => Number(r.net_revenue) || 0), ...rows.map((r) => Number(r.net_revenue_7d_avg) || 0));
  const bw = (W - P * 2) / rows.length;
  const y = (v: number) => H - P - (v / max) * (H - P * 2);
  const line = rows.map((r, i) => `${i ? 'L' : 'M'}${(P + i * bw + bw / 2).toFixed(1)},${y(Number(r.net_revenue_7d_avg) || 0).toFixed(1)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Daily net revenue">
      <text x={P} y={14} fontSize="11" fill="#6b7280">max {inr(max)}</text>
      {rows.map((r, i) => (
        <rect key={i} x={P + i * bw + 0.5} y={y(Number(r.net_revenue) || 0)} width={Math.max(bw - 1, 1)}
          height={H - P - y(Number(r.net_revenue) || 0)} fill="#93c5fd">
          <title>{`${r.order_date}: ${inr(r.net_revenue)}`}</title>
        </rect>
      ))}
      <path d={line} fill="none" stroke="#1d4ed8" strokeWidth="2" />
      <text x={P} y={H - 8} fontSize="11" fill="#6b7280">{rows[0].order_date}</text>
      <text x={W - P} y={H - 8} fontSize="11" fill="#6b7280" textAnchor="end">{rows[rows.length - 1].order_date}</text>
    </svg>
  );
}

function Kpi({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="bg-white rounded-2xl border border-gray-100 p-5">
      <p className="text-sm text-gray-500">{label}</p>
      <p className="text-2xl font-black text-gray-900 mt-1">{value}</p>
      {sub && <p className="text-xs text-gray-400 mt-1">{sub}</p>}
    </div>
  );
}

export default function AnalyticsPage() {
  const { isSuperAdmin, isAuthenticated } = useAuth();
  const router = useRouter();
  const [days, setDays] = useState(30);
  const [risk, setRisk] = useState('');
  const ok = isAuthenticated && isSuperAdmin;

  useEffect(() => { if (!ok) router.push('/'); }, [ok, router]);

  const status = useAnalytics('status');
  const summary = useAnalytics('revenue/summary', { date_from: isoDaysAgo(days - 1), date_to: isoDaysAgo(0) });
  const daily = useAnalytics('revenue/daily', { date_from: isoDaysAgo(days - 1), date_to: isoDaysAgo(0) });
  const products = useAnalytics('products/top', { limit: 10 });
  const sellers = useAnalytics('sellers', { limit: 10 });
  const monthly = useAnalytics('sales/monthly', { months: 12 });
  const retention = useAnalytics('customers/retention');
  const repeat = useAnalytics('customers/repeat-purchase');
  const inventory = useAnalytics('inventory/demand', { limit: 15, risk: risk || undefined });

  if (!ok) return null;
  const s: Row = summary.data || {};
  const notConfigured = status.data && !status.data.configured;

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-6">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-4xl font-black text-gray-900 tracking-tight">Analytics</h1>
          <p className="text-gray-500 mt-2">
            Net revenue is money collected excluding GST: cancelled orders, failed payments and refunds are not counted.
          </p>
        </div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="border border-gray-200 rounded-xl px-3 py-2 text-sm bg-white">
          {[7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </div>

      {notConfigured && (
        <div className="rounded-xl bg-amber-50 border border-amber-200 text-amber-800 p-4 text-sm">
          Analytics is not connected to Snowflake yet. Set the SNOWFLAKE_* variables on the admin API (see docs/analytics-api.md).
        </div>
      )}
      {status.data?.configured && !status.data.reachable && (
        <div className="rounded-xl bg-red-50 border border-red-200 text-red-800 p-4 text-sm">The analytics warehouse is not reachable right now.</div>
      )}
      {status.data?.reachable && (
        <p className="text-xs text-gray-400">
          Data last refreshed: {status.data.last_success_at ? new Date(status.data.last_success_at + 'Z').toLocaleString() : 'never'}
          {status.data.last_run?.status === 'FAILED' && <span className="text-red-600"> · the latest pipeline run failed</span>}
        </p>
      )}

      {!notConfigured && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <Kpi label="Net revenue" value={summary.loading ? '…' : inr(s.net_revenue)} sub={`Collected incl. GST ${inr(s.gross_collected)}`} />
            <Kpi label="Paid orders" value={summary.loading ? '…' : num(s.revenue_orders)} sub={`${num(s.cancelled_orders)} cancelled of ${num(s.orders_placed)} placed`} />
            <Kpi label="Avg order value (net)" value={summary.loading ? '…' : inr(s.avg_order_value_net)} />
            <Kpi label="Refunded" value={summary.loading ? '…' : inr(s.refunded_amount)} sub={`${num(s.units_sold)} units sold`} />
          </div>

          <Panel title="Daily net revenue" note="Bars: each day. Line: 7-day average." state={daily}>
            <RevenueChart rows={daily.data?.rows || []} />
          </Panel>

          <div className="grid lg:grid-cols-2 gap-6">
            <Panel title="Top products" state={products}>
              <Table rows={products.data?.rows || []} cols={[
                { key: 'revenue_rank', label: '#' }, { key: 'product_name', label: 'Product' }, { key: 'category', label: 'Category' },
                { key: 'net_revenue', label: 'Net revenue', fmt: inr }, { key: 'units_sold', label: 'Units', fmt: num },
              ]} />
            </Panel>
            <Panel title="Seller performance" state={sellers}>
              <Table rows={sellers.data?.rows || []} cols={[
                { key: 'revenue_rank', label: '#' }, { key: 'seller_name', label: 'Seller' },
                { key: 'net_revenue', label: 'Net revenue', fmt: inr }, { key: 'cancellation_rate', label: 'Cancelled', fmt: pct },
                { key: 'revenue_growth_30d', label: '30d growth', fmt: pct },
              ]} />
            </Panel>
          </div>

          <Panel title="Monthly trend" note="Last 12 months, newest first. A partial month is still in progress." state={monthly}>
            <Table rows={monthly.data?.rows || []} cols={[
              { key: 'month_start_date', label: 'Month' }, { key: 'net_revenue', label: 'Net revenue', fmt: inr },
              { key: 'revenue_orders', label: 'Paid orders', fmt: num }, { key: 'net_revenue_mom_growth', label: 'MoM', fmt: pct },
              { key: 'net_revenue_yoy_growth', label: 'YoY', fmt: pct },
              { key: 'is_partial_month', label: '', fmt: (v) => (v ? 'partial' : '') },
            ]} />
          </Panel>

          <Panel title="Customer retention" note="Share of each monthly cohort that bought again N months later. Customers are never identified." state={retention}>
            <div className="text-sm mb-3 text-gray-600">
              Repeat-purchase rate: <b>{pct(repeat.data?.repeat_purchase_rate)}</b> of {num(repeat.data?.paying_customers)} paying customers
            </div>
            <Retention rows={retention.data?.rows || []} />
          </Panel>

          <Panel title="Inventory demand" note="Lowest days of cover first." state={inventory}>
            <select value={risk} onChange={(e) => setRisk(e.target.value)} className="border border-gray-200 rounded-lg px-2 py-1 text-sm mb-3 bg-white">
              <option value="">All risk levels</option>
              {['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'].map((r) => <option key={r}>{r}</option>)}
            </select>
            <Table rows={inventory.data?.rows || []} cols={[
              { key: 'product_name', label: 'Product' }, { key: 'sku', label: 'SKU' }, { key: 'current_stock', label: 'Stock', fmt: num },
              { key: 'days_of_cover', label: 'Days of cover', fmt: (v) => (v == null ? '–' : Number(v).toFixed(1)) },
              { key: 'stockout_risk', label: 'Risk', fmt: (v) => v }, { key: 'suggested_reorder_units', label: 'Reorder', fmt: num },
            ]} />
          </Panel>
        </>
      )}
    </div>
  );
}

function Retention({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="text-sm text-gray-400">No data yet.</p>;
  const cohorts = Array.from(new Set(rows.map((r) => r.cohort_month))).slice(-12);
  const maxM = Math.min(12, Math.max(...rows.map((r) => Number(r.months_since_first))));
  const cell = (c: string, m: number) => rows.find((r) => r.cohort_month === c && Number(r.months_since_first) === m);
  return (
    <div className="overflow-x-auto">
      <table className="text-xs">
        <thead><tr><th className="pr-3 text-left font-medium text-gray-500">Cohort</th><th className="px-2 font-medium text-gray-500">Size</th>
          {Array.from({ length: maxM + 1 }, (_, m) => <th key={m} className="px-2 font-medium text-gray-500">M{m}</th>)}</tr></thead>
        <tbody>
          {cohorts.map((c) => (
            <tr key={c}>
              <td className="pr-3 py-0.5 text-gray-700">{String(c).slice(0, 7)}</td>
              <td className="px-2 text-gray-500">{cell(c, 0)?.cohort_size ?? ''}</td>
              {Array.from({ length: maxM + 1 }, (_, m) => {
                const v = cell(c, m)?.retention_rate;
                return (
                  <td key={m} className="px-2 py-0.5 text-center" style={v == null ? undefined : { background: `rgba(37,99,235,${Math.min(Number(v), 1) * 0.8})`, color: Number(v) > 0.5 ? '#fff' : '#111827' }}>
                    {v == null ? '' : Math.round(Number(v) * 100)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function isoDaysAgo(n: number) {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
