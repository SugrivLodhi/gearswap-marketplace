/**
 * DEV-ONLY analytics data seeder.
 *
 *   ALLOW_SEED=true npm run seed:analytics -- [options]
 *
 * Options (each also readable from a SEED_* env var):
 *   --customers N  (default 1000)   --sellers N (50)   --products N (500)
 *   --orders N     (10000)          --months N  (12)   --seed N     (42)
 *   --now ISO_DATE  treat this as "today" (reproducible output)
 *   --dry-run       print the plan, do not touch the database
 *   --reset         delete earlier seed rows, then seed again
 *   --purge         delete earlier seed rows and exit
 *
 * Safety: refuses to run when NODE_ENV=production, when ALLOW_SEED is not
 * "true", or when MONGODB_URI is not a local host (override: ALLOW_REMOTE_SEED=true).
 * Only rows flagged isSeedData:true are ever deleted; existing data is untouched.
 */
import dotenv from 'dotenv';
import bcrypt from 'bcryptjs';
import mongoose from 'mongoose';
import { assertSeedAllowed, parseSeedCommand } from './analytics-seed/config';
import { generateSeedData, SEED_PASSWORD } from './analytics-seed/generate';
import { User } from '../modules/auth/auth.model';
import { Product } from '../modules/product/product.model';
import { Order } from '../modules/order/order.model';
import { Payment } from '../modules/payment/payment.model';

dotenv.config();

const BATCH = 1000;

async function insertInBatches(label: string, model: mongoose.Model<any>, docs: any[]): Promise<void> {
    for (let i = 0; i < docs.length; i += BATCH) {
        await model.insertMany(docs.slice(i, i + BATCH), { ordered: true });
    }
    console.log(`  inserted ${docs.length.toLocaleString()} ${label}`);
}

async function purge(): Promise<void> {
    const filter = { isSeedData: true };
    const [p, o, pr, u] = await Promise.all([
        Payment.deleteMany(filter),
        Order.deleteMany(filter),
        Product.deleteMany(filter),
        User.deleteMany(filter),
    ]);
    console.log(
        `  purged ${p.deletedCount} payments, ${o.deletedCount} orders, ${pr.deletedCount} products, ${u.deletedCount} users`
    );
}

async function main(): Promise<void> {
    const cmd = parseSeedCommand(process.argv.slice(2), process.env);

    if (cmd.dryRun) {
        // Dry run is safe anywhere: no DB access.
        console.log('Dry run - would seed:', { ...cmd, now: cmd.now.toISOString() });
        return;
    }

    assertSeedAllowed(process.env);
    await mongoose.connect(process.env.MONGODB_URI as string);
    console.log('Connected to', mongoose.connection.host, '/', mongoose.connection.name);

    try {
        if (cmd.purge || cmd.reset) {
            await purge();
            if (cmd.purge) return;
        } else if ((await User.countDocuments({ isSeedData: true })) > 0) {
            throw new Error('Seed data already present. Re-run with --reset to replace it, or --purge to remove it.');
        }

        console.log('Generating data...');
        // One bcrypt hash shared by all seed users: insertMany skips the pre-save hook.
        const hash = await bcrypt.hash(SEED_PASSWORD, 10);
        const data = generateSeedData(cmd, hash);

        console.log('Inserting...');
        await insertInBatches('users', User, data.users);
        await insertInBatches('products', Product, data.products);
        await insertInBatches('orders', Order, data.orders);
        await insertInBatches('payments', Payment, data.payments);
        console.log(`Done. Seed logins: seed.customer1@seed.gearswap.test / ${SEED_PASSWORD}`);
        console.log('Tip: run "npm run sync-search" to index the seeded products in Typesense.');
    } finally {
        await mongoose.disconnect();
    }
}

main().catch((err) => {
    console.error('Seed failed:', err instanceof Error ? err.message : err);
    process.exit(1);
});
