/**
 * Config parsing and safety guards for the DEV-ONLY analytics seeder.
 *
 * Kept free of any database imports so it can be unit-tested.
 */

export interface SeedConfig {
    customers: number;
    sellers: number;
    products: number;
    orders: number;
    /** How many months of order history to generate, ending at `now`. */
    months: number;
    /** Seed for the pseudo-random generator: same seed => same data. */
    rngSeed: number;
    now: Date;
}

export interface SeedCommand extends SeedConfig {
    /** Delete previously seeded rows (isSeedData: true) and then seed again. */
    reset: boolean;
    /** Delete previously seeded rows and exit. */
    purge: boolean;
    /** Print the plan and exit without touching the database. */
    dryRun: boolean;
}

export const DEFAULTS: SeedConfig = {
    customers: 1000,
    sellers: 50,
    products: 500,
    orders: 10000,
    months: 12,
    rngSeed: 42,
    now: new Date(),
};

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]', 'mongo', 'host.docker.internal']);

/**
 * Refuse to run unless it is clearly a local/dev database.
 * Throws an Error describing the first failed guard.
 */
export function assertSeedAllowed(env: NodeJS.ProcessEnv): void {
    if ((env.NODE_ENV || '').toLowerCase() === 'production') {
        throw new Error('Refusing to seed: NODE_ENV is "production".');
    }
    if (env.ALLOW_SEED !== 'true') {
        throw new Error('Refusing to seed: set ALLOW_SEED=true to confirm this is a development database.');
    }
    const uri = env.MONGODB_URI;
    if (!uri) {
        throw new Error('MONGODB_URI is not set.');
    }
    if (env.ALLOW_REMOTE_SEED !== 'true' && !isLocalMongoUri(uri)) {
        throw new Error(
            'Refusing to seed: MONGODB_URI does not point at a local host. ' +
                'Set ALLOW_REMOTE_SEED=true only if you are certain it is not production.'
        );
    }
}

export function isLocalMongoUri(uri: string): boolean {
    if (uri.startsWith('mongodb+srv://')) return false; // Atlas-style: always remote
    try {
        const { hostname } = new URL(uri);
        return LOCAL_HOSTS.has(hostname.toLowerCase());
    } catch {
        return false; // multi-host or unparsable URI: treat as remote
    }
}

const BOUNDS: Record<string, [number, number]> = {
    customers: [1, 1_000_000],
    sellers: [1, 100_000],
    products: [1, 1_000_000],
    orders: [0, 5_000_000],
    months: [1, 36],
    seed: [0, 2 ** 31],
};

function readInt(name: string, raw: string | undefined, fallback: number): number {
    if (raw === undefined || raw === '') return fallback;
    if (!/^\d+$/.test(raw)) throw new Error(`--${name} must be a non-negative integer, got "${raw}"`);
    const n = Number(raw);
    const [lo, hi] = BOUNDS[name];
    if (n < lo || n > hi) throw new Error(`--${name} must be between ${lo} and ${hi}, got ${n}`);
    return n;
}

/** Parse `--key=value` / `--key value` flags, falling back to SEED_* env vars, then defaults. */
export function parseSeedCommand(argv: string[], env: NodeJS.ProcessEnv, now: Date = new Date()): SeedCommand {
    const flags = new Map<string, string>();
    const bools = new Set<string>();
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (!a.startsWith('--')) throw new Error(`Unexpected argument "${a}"`);
        const [key, inline] = a.slice(2).split('=', 2);
        if (['reset', 'purge', 'dry-run'].includes(key)) {
            bools.add(key);
        } else if (key in BOUNDS || key === 'now') {
            const value = inline ?? argv[++i];
            if (value === undefined) throw new Error(`--${key} needs a value`);
            flags.set(key, value);
        } else {
            throw new Error(`Unknown option --${key}`);
        }
    }

    const pick = (name: string, envName: string, fallback: number) =>
        readInt(name, flags.get(name) ?? env[envName], fallback);

    const nowOverride = flags.get('now');
    const resolvedNow = nowOverride ? new Date(nowOverride) : now;
    if (Number.isNaN(resolvedNow.getTime())) throw new Error(`--now is not a valid date: "${nowOverride}"`);

    const cfg: SeedCommand = {
        customers: pick('customers', 'SEED_CUSTOMERS', DEFAULTS.customers),
        sellers: pick('sellers', 'SEED_SELLERS', DEFAULTS.sellers),
        products: pick('products', 'SEED_PRODUCTS', DEFAULTS.products),
        orders: pick('orders', 'SEED_ORDERS', DEFAULTS.orders),
        months: pick('months', 'SEED_MONTHS', DEFAULTS.months),
        rngSeed: pick('seed', 'SEED_RNG', DEFAULTS.rngSeed),
        now: resolvedNow,
        reset: bools.has('reset'),
        purge: bools.has('purge'),
        dryRun: bools.has('dry-run'),
    };

    if (cfg.products < cfg.sellers) {
        throw new Error(`--products (${cfg.products}) must be >= --sellers (${cfg.sellers}) so every seller has a product`);
    }
    return cfg;
}
