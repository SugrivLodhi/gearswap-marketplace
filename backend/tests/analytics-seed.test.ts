import {
    assertSeedAllowed,
    isLocalMongoUri,
    parseSeedCommand,
    DEFAULTS,
} from '../src/scripts/analytics-seed/config';
import { generateSeedData, round2 } from '../src/scripts/analytics-seed/generate';

const NOW = new Date('2026-06-01T00:00:00Z');
const small = { customers: 60, sellers: 6, products: 24, orders: 400, months: 6, rngSeed: 7, now: NOW };

describe('assertSeedAllowed', () => {
    const ok = { ALLOW_SEED: 'true', MONGODB_URI: 'mongodb://localhost:27017/gearswap' };

    it('allows a local dev database when explicitly confirmed', () => {
        expect(() => assertSeedAllowed(ok)).not.toThrow();
    });
    it('blocks production', () => {
        expect(() => assertSeedAllowed({ ...ok, NODE_ENV: 'production' })).toThrow(/production/);
    });
    it('requires ALLOW_SEED=true', () => {
        expect(() => assertSeedAllowed({ MONGODB_URI: ok.MONGODB_URI })).toThrow(/ALLOW_SEED/);
    });
    it('blocks remote hosts unless overridden', () => {
        const remote = { ...ok, MONGODB_URI: 'mongodb://db.prod.example.com:27017/gearswap' };
        expect(() => assertSeedAllowed(remote)).toThrow(/local host/);
        expect(() => assertSeedAllowed({ ...remote, ALLOW_REMOTE_SEED: 'true' })).not.toThrow();
    });
    it('treats Atlas SRV URIs and IPv6 loopback correctly', () => {
        expect(isLocalMongoUri('mongodb+srv://u:p@cluster0.mongodb.net/db')).toBe(false);
        expect(isLocalMongoUri('mongodb://[::1]:27017/gearswap')).toBe(true);
    });
});

describe('parseSeedCommand', () => {
    it('uses the documented defaults', () => {
        const c = parseSeedCommand([], {}, NOW);
        expect(c).toMatchObject({ customers: 1000, sellers: 50, products: 500, orders: 10000 });
        expect(DEFAULTS.months).toBe(12);
    });
    it('reads flags and env vars, flags winning', () => {
        const c = parseSeedCommand(['--orders=50', '--customers', '20', '--reset'], { SEED_ORDERS: '999', SEED_SELLERS: '3' }, NOW);
        expect(c).toMatchObject({ orders: 50, customers: 20, sellers: 3, reset: true });
    });
    it('rejects bad input', () => {
        expect(() => parseSeedCommand(['--orders=abc'], {}, NOW)).toThrow(/integer/);
        expect(() => parseSeedCommand(['--bogus=1'], {}, NOW)).toThrow(/Unknown/);
        expect(() => parseSeedCommand(['--sellers=10', '--products=5'], {}, NOW)).toThrow(/products/);
    });
});

describe('generateSeedData', () => {
    const data = generateSeedData(small, 'hash');

    it('produces the requested counts', () => {
        expect(data.users.filter((u) => u.role === 'BUYER')).toHaveLength(60);
        expect(data.users.filter((u) => u.role === 'SELLER')).toHaveLength(6);
        expect(data.products).toHaveLength(24);
        expect(data.orders).toHaveLength(400);
    });

    it('is deterministic for a given seed and differs across seeds', () => {
        const again = generateSeedData(small, 'hash');
        expect(again.orders[10].grandTotal).toBe(data.orders[10].grandTotal);
        expect(again.orders[10]._id.toString()).toBe(data.orders[10]._id.toString());
        const other = generateSeedData({ ...small, rngSeed: 8 }, 'hash');
        expect(other.orders[10]._id.toString()).not.toBe(data.orders[10]._id.toString());
    });

    it('marks every row as seed data with seed-only identifiers', () => {
        const all = [...data.users, ...data.products, ...data.orders, ...data.payments];
        expect(all.every((r) => r.isSeedData === true)).toBe(true);
        expect(data.users.every((u) => u.email.endsWith('@seed.gearswap.test'))).toBe(true);
    });

    it('keeps references consistent', () => {
        const buyers = new Set(data.users.filter((u) => u.role === 'BUYER').map((u) => u._id.toString()));
        const sellers = new Set(data.users.filter((u) => u.role === 'SELLER').map((u) => u._id.toString()));
        const productById = new Map(data.products.map((p) => [p._id.toString(), p]));
        const orderById = new Map(data.orders.map((o) => [o._id.toString(), o]));

        expect(data.products.every((p) => sellers.has(p.sellerId.toString()))).toBe(true);
        expect(new Set(data.products.map((p) => p.sellerId.toString())).size).toBe(6); // every seller sells
        for (const o of data.orders) {
            expect(buyers.has(o.buyerId.toString())).toBe(true);
            for (const it of o.items) {
                const p = productById.get(it.productId.toString())!;
                expect(p).toBeDefined();
                expect(it.sellerId.toString()).toBe(p.sellerId.toString());
                expect(p.variants.some((v) => v._id.toString() === it.variantId.toString())).toBe(true);
            }
        }
        for (const pay of data.payments) {
            const o = orderById.get(pay.orderId.toString())!;
            expect(o).toBeDefined();
            expect(pay.buyerId.toString()).toBe(o.buyerId.toString());
            expect(pay.amount).toBe(o.grandTotal);
        }
    });

    it('has unique SKUs and ids', () => {
        const skus = data.products.flatMap((p) => p.variants.map((v) => v.sku));
        expect(new Set(skus).size).toBe(skus.length);
        const ids = [...data.users, ...data.products, ...data.orders, ...data.payments].map((r) => r._id.toString());
        expect(new Set(ids).size).toBe(ids.length);
    });

    it('never dates anything in the future or before its parent', () => {
        const signup = new Map(data.users.map((u) => [u._id.toString(), u.createdAt.getTime()]));
        const orderCreated = new Map(data.orders.map((o) => [o._id.toString(), o.createdAt.getTime()]));
        for (const o of data.orders) {
            expect(o.createdAt.getTime()).toBeLessThanOrEqual(NOW.getTime());
            expect(o.updatedAt.getTime()).toBeLessThanOrEqual(NOW.getTime());
            expect(o.updatedAt.getTime()).toBeGreaterThanOrEqual(o.createdAt.getTime());
            expect(o.createdAt.getTime()).toBeGreaterThanOrEqual(signup.get(o.buyerId.toString())!);
        }
        for (const p of data.payments) {
            expect(p.createdAt.getTime()).toBeGreaterThanOrEqual(orderCreated.get(p.orderId.toString())!);
            expect(p.updatedAt.getTime()).toBeLessThanOrEqual(NOW.getTime());
        }
    });

    it('computes GST and totals consistently', () => {
        for (const o of data.orders) {
            for (const it of o.items) {
                expect(it.taxableAmount).toBe(round2(it.price * it.quantity));
                expect(it.gstAmount).toBe(round2(it.sgstAmount + it.cgstAmount + it.igstAmount));
                expect(it.totalAmount).toBe(round2(it.taxableAmount + it.gstAmount));
                // intra-state => SGST+CGST, inter-state => IGST, never both
                expect(it.igstAmount > 0 && it.sgstAmount > 0).toBe(false);
            }
            expect(o.grandTotal).toBeCloseTo(o.taxableSubtotal - o.discount + o.totalGst, 2);
            expect(o.totalGst).toBeCloseTo(o.totalSgst + o.totalCgst + o.totalIgst, 2);
        }
    });

    it('follows the status/payment rules the revenue definition relies on', () => {
        const paysByOrder = new Map<string, typeof data.payments>();
        for (const p of data.payments) {
            const k = p.orderId.toString();
            paysByOrder.set(k, [...(paysByOrder.get(k) ?? []), p]);
        }
        const statuses = new Set(data.orders.map((o) => o.status));
        expect(statuses.has('COMPLETED')).toBe(true);
        expect(statuses.has('CANCELLED')).toBe(true);

        for (const o of data.orders) {
            const pays = paysByOrder.get(o._id.toString()) ?? [];
            expect(pays.length).toBeGreaterThanOrEqual(1);
            const collected = pays.filter((p) => p.status === 'CAPTURED' || (p.status === 'REFUNDED' && o.status !== 'CANCELLED'));
            if (['PAID', 'SHIPPED', 'COMPLETED'].includes(o.status)) {
                expect(collected.length).toBeGreaterThanOrEqual(1); // paid orders have money collected
            }
            if (o.status === 'CANCELLED') expect(o.cancelledAt).toBeDefined();
            if (o.status === 'PENDING') expect(pays.every((p) => p.status !== 'CAPTURED')).toBe(true);
        }
        for (const p of data.payments) {
            if (p.status === 'REFUNDED') expect(p.refundedAmount).toBe(p.amount);
            if (p.status === 'FAILED' || p.status === 'CREATED') expect(p.refundedAmount).toBe(0);
            expect(p.refundedAmount).toBeLessThanOrEqual(p.amount);
        }
    });
});
