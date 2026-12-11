/**
 * Pure, deterministic generator for GearSwap-style analytics seed data.
 *
 * No database access here. Output is plain objects shaped like the Mongoose
 * models (User, Product, Order, Payment); the runner inserts them.
 * Every row carries `isSeedData: true` so it can be found and purged.
 */
import { Types } from 'mongoose';
import type { SeedConfig } from './config';

const DAY = 86_400_000;
const MIN = 60_000;

export const SEED_EMAIL_DOMAIN = 'seed.gearswap.test';
export const SEED_PASSWORD = 'password123';

// ---- helpers ---------------------------------------------------------------

/** mulberry32: tiny, fast, seedable PRNG returning floats in [0, 1). */
export function createRng(seed: number): () => number {
    let a = seed >>> 0;
    return () => {
        a = (a + 0x6d2b79f5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

export const round2 = (n: number): number => Math.round((n + Number.EPSILON) * 100) / 100;

type Rng = () => number;
const int = (rng: Rng, lo: number, hi: number) => lo + Math.floor(rng() * (hi - lo + 1));
const pick = <T>(rng: Rng, xs: readonly T[]): T => xs[Math.floor(rng() * xs.length)];

function weighted<T>(rng: Rng, entries: ReadonlyArray<readonly [T, number]>): T {
    const total = entries.reduce((s, [, w]) => s + w, 0);
    let r = rng() * total;
    for (const [v, w] of entries) {
        if ((r -= w) < 0) return v;
    }
    return entries[entries.length - 1][0];
}

/** Deterministic ObjectId (Mongoose's default would be random). */
function makeOid(rng: Rng): Types.ObjectId {
    let hex = '';
    for (let i = 0; i < 24; i++) hex += int(rng, 0, 15).toString(16);
    return new Types.ObjectId(hex);
}

/** Number of entries in a sorted-ascending array that are <= t. */
function countUpTo(sortedTimes: number[], t: number): number {
    let lo = 0;
    let hi = sortedTimes.length;
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (sortedTimes[mid] <= t) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

// ---- reference data --------------------------------------------------------

export const LOCATIONS = [
    { city: 'Mumbai', state: 'Maharashtra' },
    { city: 'Pune', state: 'Maharashtra' },
    { city: 'Delhi', state: 'Delhi' },
    { city: 'Gurugram', state: 'Haryana' },
    { city: 'Bengaluru', state: 'Karnataka' },
    { city: 'Chennai', state: 'Tamil Nadu' },
    { city: 'Hyderabad', state: 'Telangana' },
    { city: 'Kolkata', state: 'West Bengal' },
    { city: 'Ahmedabad', state: 'Gujarat' },
    { city: 'Jaipur', state: 'Rajasthan' },
    { city: 'Lucknow', state: 'Uttar Pradesh' },
    { city: 'Kochi', state: 'Kerala' },
    { city: 'Indore', state: 'Madhya Pradesh' },
    { city: 'Chandigarh', state: 'Chandigarh' },
] as const;

interface CatalogEntry {
    category: string;
    hsnCode: string;
    gstRate: number;
    brands: string[];
    models: string[];
    price: [number, number]; // INR, GST-exclusive
    attribute: string;
    options: string[];
}

export const CATALOG: CatalogEntry[] = [
    { category: 'Electric Guitars', hsnCode: '92071000', gstRate: 18, brands: ['Fender', 'Ibanez', 'Squier', 'Epiphone', 'Yamaha'], models: ['Stratocaster', 'Telecaster', 'Gio GRG', 'Pacifica', 'Les Paul Standard'], price: [12000, 160000], attribute: 'color', options: ['Sunburst', 'Black', 'Red', 'White'] },
    { category: 'Acoustic Guitars', hsnCode: '92071000', gstRate: 18, brands: ['Yamaha', 'Taylor', 'Cort', 'Martin', 'Fender'], models: ['F310', '214ce', 'AD810', 'D-10E', 'CD-60S'], price: [8000, 140000], attribute: 'finish', options: ['Natural', 'Sunburst', 'Black'] },
    { category: 'Bass Guitars', hsnCode: '92071000', gstRate: 18, brands: ['Fender', 'Ibanez', 'Yamaha', 'Squier'], models: ['Precision Bass', 'SR300E', 'TRBX304', 'Jazz Bass'], price: [15000, 110000], attribute: 'strings', options: ['4-string', '5-string'] },
    { category: 'Keyboards & Synthesizers', hsnCode: '92079000', gstRate: 18, brands: ['Yamaha', 'Korg', 'Roland', 'Casio', 'Nord'], models: ['PSR-E473', 'Kronos 2', 'Juno-DS', 'CT-S300', 'Stage 4'], price: [9000, 280000], attribute: 'keys', options: ['61 keys', '76 keys', '88 keys'] },
    { category: 'Drums & Percussion', hsnCode: '92069000', gstRate: 18, brands: ['Mapex', 'Roland', 'Pearl', 'Yamaha', 'Tama'], models: ['Tornado Kit', 'TD-07KV', 'Export EXX', 'Rydeen', 'Imperialstar'], price: [14000, 190000], attribute: 'config', options: ['5-piece', 'Electronic', 'Compact'] },
    { category: 'Wind Instruments', hsnCode: '92059000', gstRate: 18, brands: ['Yamaha', 'Hohner', 'Selmer', 'Jupiter'], models: ['Alto Sax YAS-280', 'Special 20 Harmonica', 'Flute JFL700', 'Trumpet JTR500'], price: [1500, 90000], attribute: 'key', options: ['C', 'G', 'Eb', 'Bb'] },
    { category: 'Audio Equipment', hsnCode: '85181000', gstRate: 18, brands: ['Shure', 'Focusrite', 'Audio-Technica', 'Behringer', 'Rode'], models: ['SM58 Microphone', 'Scarlett 2i2', 'AT2020', 'UMC22', 'NT1-A'], price: [2500, 45000], attribute: 'bundle', options: ['Standard', 'Studio Pack'] },
    { category: 'Amplifiers', hsnCode: '85182200', gstRate: 18, brands: ['Marshall', 'Blackstar', 'Fender', 'Boss', 'Orange'], models: ['MG15G', 'Fly 3', 'Frontman 20G', 'Katana 50', 'Crush 20'], price: [4000, 120000], attribute: 'wattage', options: ['15W', '30W', '50W', '100W'] },
];

const PAYMENT_METHODS = [
    ['UPI', 50],
    ['CARD', 25],
    ['NETBANKING', 10],
    ['WALLET', 8],
] as const;

// ---- output types ----------------------------------------------------------

export interface SeedUser {
    _id: Types.ObjectId;
    email: string;
    password: string;
    role: 'BUYER' | 'SELLER';
    name: string;
    city: string;
    state: string;
    country: string;
    isDeleted: boolean;
    isSeedData: true;
    createdAt: Date;
    updatedAt: Date;
}

export interface SeedProduct {
    _id: Types.ObjectId;
    name: string;
    description: string;
    category: string;
    imageUrl: string;
    sellerId: Types.ObjectId;
    hsnCode: string;
    gstRate: number;
    sgstRate: number;
    cgstRate: number;
    igstRate: number;
    variants: Array<{ _id: Types.ObjectId; sku: string; price: number; stock: number; attributes: Record<string, string> }>;
    isDeleted: boolean;
    isSeedData: true;
    createdAt: Date;
    updatedAt: Date;
}

export interface SeedOrder {
    _id: Types.ObjectId;
    buyerId: Types.ObjectId;
    items: any[];
    status: 'PENDING' | 'PAID' | 'SHIPPED' | 'COMPLETED' | 'CANCELLED';
    subtotal: number;
    discount: number;
    total: number;
    discountCode?: string;
    taxableSubtotal: number;
    totalGst: number;
    totalSgst: number;
    totalCgst: number;
    totalIgst: number;
    grandTotal: number;
    cancelledAt?: Date;
    isSeedData: true;
    createdAt: Date;
    updatedAt: Date;
}

export interface SeedPayment {
    _id: Types.ObjectId;
    orderId: Types.ObjectId;
    buyerId: Types.ObjectId;
    amount: number;
    currency: 'INR';
    method: string;
    status: 'CREATED' | 'CAPTURED' | 'FAILED' | 'REFUNDED';
    refundedAmount: number;
    providerOrderId: string;
    providerPaymentId?: string;
    failureReason?: string;
    isSeedData: true;
    createdAt: Date;
    updatedAt: Date;
}

export interface SeedData {
    users: SeedUser[];
    products: SeedProduct[];
    orders: SeedOrder[];
    payments: SeedPayment[];
}

// ---- generator -------------------------------------------------------------

export function generateSeedData(cfg: SeedConfig, passwordHash: string): SeedData {
    const rng = createRng(cfg.rngSeed);
    const nowMs = cfg.now.getTime();
    const startMs = nowMs - cfg.months * 30 * DAY;
    const span = nowMs - startMs;
    const at = (ms: number) => new Date(Math.min(ms, nowMs));

    // Sellers: joined before the order window opens.
    const sellers: SeedUser[] = [];
    for (let i = 0; i < cfg.sellers; i++) {
        const loc = pick(rng, LOCATIONS);
        const created = at(startMs - int(rng, 30, 150) * DAY);
        sellers.push({
            _id: makeOid(rng),
            email: `seed.seller${i + 1}@${SEED_EMAIL_DOMAIN}`,
            password: passwordHash,
            role: 'SELLER',
            name: `Seed Music Store ${i + 1}`,
            city: loc.city,
            state: loc.state,
            country: 'India',
            isDeleted: false,
            isSeedData: true,
            createdAt: created,
            updatedAt: created,
        });
    }

    // Customers: sign-ups grow over time; the first one predates the window
    // so every order date has at least one eligible customer.
    const customerTimes = Array.from({ length: cfg.customers }, () => startMs + span * Math.pow(rng(), 0.8));
    customerTimes.sort((a, b) => a - b);
    customerTimes[0] = startMs - DAY;
    const customers: SeedUser[] = customerTimes.map((t, i) => {
        const loc = pick(rng, LOCATIONS);
        const created = at(t);
        return {
            _id: makeOid(rng),
            email: `seed.customer${i + 1}@${SEED_EMAIL_DOMAIN}`,
            password: passwordHash,
            role: 'BUYER',
            name: `Seed Customer ${i + 1}`,
            city: loc.city,
            state: loc.state,
            country: 'India',
            isDeleted: false,
            isSeedData: true,
            createdAt: created,
            updatedAt: created,
        };
    });

    // Products: listed over the first half of the window; the first predates it.
    const productTimes = Array.from({ length: cfg.products }, () => startMs - 60 * DAY + (span * 0.6) * rng());
    productTimes.sort((a, b) => a - b);
    productTimes[0] = startMs - 45 * DAY;
    const sellerById = new Map(sellers.map((s) => [s._id.toString(), s]));
    const products: SeedProduct[] = productTimes.map((t, i) => {
        const cat = CATALOG[i % CATALOG.length];
        const seller = sellers[i % sellers.length]; // every seller gets products
        const brand = pick(rng, cat.brands);
        const model = pick(rng, cat.models);
        const basePrice = Math.round((cat.price[0] + (cat.price[1] - cat.price[0]) * Math.pow(rng(), 2)) / 50) * 50;
        const variantCount = int(rng, 1, 3);
        const options = [...cat.options].sort(() => rng() - 0.5).slice(0, variantCount);
        const created = at(Math.max(t, seller.createdAt.getTime()));
        const half = cat.gstRate / 2;
        return {
            _id: makeOid(rng),
            name: `${brand} ${model} #${i + 1}`,
            description: `${brand} ${model} - ${cat.category.toLowerCase()} (seed data).`,
            category: cat.category,
            imageUrl: `https://placehold.co/600x400.png?text=${encodeURIComponent(brand)}`,
            sellerId: seller._id,
            hsnCode: cat.hsnCode,
            gstRate: cat.gstRate,
            sgstRate: half,
            cgstRate: half,
            igstRate: 0,
            variants: options.map((opt, v) => ({
                _id: makeOid(rng),
                sku: `SEED-P${i + 1}-V${v + 1}`,
                price: basePrice + v * Math.round(basePrice * 0.1 / 50) * 50,
                stock: weighted(rng, [[0, 8], [int(rng, 1, 5), 15], [int(rng, 6, 120), 77]] as const),
                attributes: { [cat.attribute]: opt },
            })),
            isDeleted: false,
            isSeedData: true,
            createdAt: created,
            updatedAt: created,
        };
    });
    const productTimesSorted = products.map((p) => p.createdAt.getTime());
    const customerTimesSorted = customers.map((c) => c.createdAt.getTime());

    // Orders (+ payments)
    const orders: SeedOrder[] = [];
    const payments: SeedPayment[] = [];
    let providerSeq = 1;

    for (let n = 0; n < cfg.orders; n++) {
        // Growth over time: later dates are more likely.
        const createdMs = startMs + span * Math.pow(rng(), 0.6);
        const createdAtDate = at(createdMs);

        const eligibleCustomers = Math.max(1, countUpTo(customerTimesSorted, createdMs));
        const buyer = customers[Math.floor(eligibleCustomers * Math.pow(rng(), 1.8))]; // repeat buyers
        const eligibleProducts = Math.max(1, countUpTo(productTimesSorted, createdMs));

        const itemCount = weighted(rng, [[1, 60], [2, 25], [3, 10], [4, 5]] as const);
        const chosen = new Set<number>();
        for (let guard = 0; chosen.size < Math.min(itemCount, eligibleProducts) && guard < 50; guard++) {
            chosen.add(Math.floor(eligibleProducts * Math.pow(rng(), 2))); // popular products sell more
        }

        const items: any[] = [];
        for (const idx of chosen) {
            const product = products[idx];
            const variant = pick(rng, product.variants);
            const quantity = weighted(rng, [[1, 75], [2, 20], [3, 5]] as const);
            const seller = sellerById.get(product.sellerId.toString())!;
            const intraState = seller.state === buyer.state;
            const taxable = round2(variant.price * quantity);
            const half = round2((taxable * product.gstRate) / 200);
            const sgst = intraState ? half : 0;
            const cgst = intraState ? half : 0;
            const igst = intraState ? 0 : round2((taxable * product.gstRate) / 100);
            const gst = round2(sgst + cgst + igst);
            items.push({
                productId: product._id,
                productName: product.name,
                sellerId: product.sellerId,
                variantId: variant._id,
                variantSku: variant.sku,
                price: variant.price,
                quantity,
                subtotal: taxable,
                hsnCode: product.hsnCode,
                gstRate: product.gstRate,
                taxableAmount: taxable,
                gstAmount: gst,
                sgstRate: intraState ? product.gstRate / 2 : 0,
                cgstRate: intraState ? product.gstRate / 2 : 0,
                igstRate: intraState ? 0 : product.gstRate,
                sgstAmount: sgst,
                cgstAmount: cgst,
                igstAmount: igst,
                totalAmount: round2(taxable + gst),
            });
        }

        const sum = (key: string) => round2(items.reduce((s, it) => s + it[key], 0));
        const taxableSubtotal = sum('taxableAmount');
        let discount = 0;
        let discountCode: string | undefined;
        if (rng() < 0.18) {
            const pct = pick(rng, [5, 10, 15]);
            discountCode = `SEED${pct}`;
            discount = round2((taxableSubtotal * pct) / 100);
        }
        const totalGst = sum('gstAmount');
        const grandTotal = round2(taxableSubtotal - discount + totalGst);

        // Older orders are overwhelmingly finished; recent ones are in flight.
        const ageDays = (nowMs - createdMs) / DAY;
        const status = weighted(
            rng,
            (ageDays < 2
                ? [['PENDING', 25], ['PAID', 35], ['SHIPPED', 25], ['COMPLETED', 0], ['CANCELLED', 15]]
                : ageDays < 7
                  ? [['PENDING', 5], ['PAID', 10], ['SHIPPED', 30], ['COMPLETED', 45], ['CANCELLED', 10]]
                  : [['PENDING', 1], ['PAID', 1], ['SHIPPED', 2], ['COMPLETED', 84], ['CANCELLED', 12]]) as Array<
                readonly [SeedOrder['status'], number]
            >
        );

        const paidMs = createdMs + int(rng, 2, 15) * MIN;
        let updatedMs = createdMs;
        let cancelledAt: Date | undefined;
        if (status === 'PAID') updatedMs = paidMs;
        if (status === 'SHIPPED') updatedMs = paidMs + int(rng, 1, 3) * DAY;
        if (status === 'COMPLETED') updatedMs = paidMs + int(rng, 3, 9) * DAY;
        if (status === 'CANCELLED') {
            updatedMs = createdMs + int(rng, 5, 2880) * MIN;
            cancelledAt = at(updatedMs);
        }

        const order: SeedOrder = {
            _id: makeOid(rng),
            buyerId: buyer._id,
            items,
            status,
            subtotal: taxableSubtotal,
            discount,
            total: grandTotal,
            ...(discountCode ? { discountCode } : {}),
            taxableSubtotal,
            totalGst,
            totalSgst: sum('sgstAmount'),
            totalCgst: sum('cgstAmount'),
            totalIgst: sum('igstAmount'),
            grandTotal,
            ...(cancelledAt ? { cancelledAt } : {}),
            isSeedData: true,
            createdAt: createdAtDate,
            updatedAt: at(updatedMs),
        };
        orders.push(order);

        // ---- payments for this order ----
        const method = weighted(rng, PAYMENT_METHODS as unknown as Array<readonly [string, number]>);
        const mkPayment = (
            status: SeedPayment['status'],
            createdMsP: number,
            extra: Partial<SeedPayment> = {}
        ): SeedPayment => {
            const seq = providerSeq++;
            return {
                _id: makeOid(rng),
                orderId: order._id,
                buyerId: buyer._id,
                amount: grandTotal,
                currency: 'INR',
                method,
                status,
                refundedAmount: 0,
                providerOrderId: `order_seed_${seq}`,
                ...(status === 'CAPTURED' || status === 'REFUNDED' ? { providerPaymentId: `pay_seed_${seq}` } : {}),
                isSeedData: true,
                createdAt: at(createdMsP),
                updatedAt: at(createdMsP),
                ...extra,
            };
        };
        const failed = (ms: number) => mkPayment('FAILED', ms, { failureReason: 'Payment declined by bank' });
        const captured = (): SeedPayment => {
            const p = mkPayment('CAPTURED', paidMs);
            if (status === 'COMPLETED' && rng() < 0.04) {
                const refundMs = updatedMs + int(rng, 1, 5) * DAY;
                if (rng() < 0.6) {
                    p.status = 'REFUNDED';
                    p.refundedAmount = grandTotal;
                } else {
                    p.refundedAmount = round2(grandTotal * (0.1 + rng() * 0.4)); // partial: stays CAPTURED
                }
                p.updatedAt = at(refundMs);
            }
            return p;
        };

        if (status === 'PENDING') {
            payments.push(rng() < 0.8 ? mkPayment('CREATED', createdMs + MIN) : failed(createdMs + MIN));
        } else if (status === 'CANCELLED') {
            const r = rng();
            if (r < 0.4) payments.push(failed(createdMs + MIN));
            else if (r < 0.7) payments.push(mkPayment('CREATED', createdMs + MIN)); // abandoned
            else {
                const p = mkPayment('REFUNDED', paidMs, { refundedAmount: grandTotal });
                p.updatedAt = at(updatedMs);
                payments.push(p);
            }
        } else {
            if (rng() < 0.08) payments.push(failed(createdMs + MIN)); // failed first attempt, then success
            payments.push(captured());
        }
    }

    return { users: [...sellers, ...customers], products, orders, payments };
}
