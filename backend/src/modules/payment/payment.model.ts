import mongoose, { Document, Schema } from 'mongoose';

export enum PaymentStatus {
    CREATED = 'CREATED', // Payment attempt started, money not collected
    CAPTURED = 'CAPTURED', // Money collected (may still have a partial refund)
    FAILED = 'FAILED', // Attempt failed, no money collected
    REFUNDED = 'REFUNDED', // Fully refunded (refundedAmount === amount)
}

export enum PaymentMethod {
    UPI = 'UPI',
    CARD = 'CARD',
    NETBANKING = 'NETBANKING',
    WALLET = 'WALLET',
    COD = 'COD',
    UNKNOWN = 'UNKNOWN', // Provider did not report a method (mock gateway)
}

export interface IPayment extends Document {
    orderId: mongoose.Types.ObjectId;
    buyerId: mongoose.Types.ObjectId;
    amount: number; // INR, same unit as Order.grandTotal
    currency: string;
    method: PaymentMethod;
    status: PaymentStatus;
    refundedAmount: number; // 0 unless refunded; partial refunds keep status CAPTURED
    providerOrderId?: string;
    providerPaymentId?: string;
    failureReason?: string;
    isSeedData: boolean;
    createdAt: Date;
    updatedAt: Date;
}

const paymentSchema = new Schema<IPayment>(
    {
        orderId: { type: Schema.Types.ObjectId, ref: 'Order', required: true, index: true },
        buyerId: { type: Schema.Types.ObjectId, ref: 'User', required: true, index: true },
        amount: { type: Number, required: true, min: 0 },
        currency: { type: String, default: 'INR' },
        method: {
            type: String,
            enum: Object.values(PaymentMethod),
            default: PaymentMethod.UNKNOWN,
        },
        status: {
            type: String,
            enum: Object.values(PaymentStatus),
            default: PaymentStatus.CREATED,
            index: true,
        },
        refundedAmount: { type: Number, default: 0, min: 0 },
        providerOrderId: { type: String },
        providerPaymentId: { type: String },
        failureReason: { type: String },
        // Marks rows created by the dev-only analytics seeder
        isSeedData: { type: Boolean, default: false },
    },
    { timestamps: true }
);

// Incremental-load watermark for the analytics pipeline
paymentSchema.index({ updatedAt: 1 });
paymentSchema.index({ orderId: 1, createdAt: 1 });

export const Payment = mongoose.model<IPayment>('Payment', paymentSchema);
