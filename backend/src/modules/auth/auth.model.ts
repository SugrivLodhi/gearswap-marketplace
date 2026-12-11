import mongoose, { Document, Schema } from 'mongoose';
import bcrypt from 'bcryptjs';

export enum UserRole {
    BUYER = 'BUYER',
    SELLER = 'SELLER',
    SUPER_ADMIN = 'SUPER_ADMIN',
}

export interface IUser extends Document {
    email: string;
    password: string;
    role: UserRole;
    // Optional profile/location fields (used by analytics filters)
    name?: string;
    city?: string;
    state?: string;
    country?: string;
    isDeleted: boolean;
    isSeedData: boolean;
    createdAt: Date;
    updatedAt: Date;
    comparePassword(candidatePassword: string): Promise<boolean>;
}

const userSchema = new Schema<IUser>(
    {
        email: {
            type: String,
            required: true,
            unique: true,
            lowercase: true,
            trim: true,
            match: [/^\S+@\S+\.\S+$/, 'Please provide a valid email address'],
        },
        password: {
            type: String,
            required: true,
            minlength: 6,
        },
        role: {
            type: String,
            enum: Object.values(UserRole),
            required: true,
        },
        name: { type: String, trim: true },
        city: { type: String, trim: true },
        state: { type: String, trim: true },
        country: { type: String, trim: true, default: 'India' },
        // Soft delete flag so the analytics pipeline can detect removals
        isDeleted: { type: Boolean, default: false },
        // Marks rows created by the dev-only analytics seeder
        isSeedData: { type: Boolean, default: false },
    },
    {
        timestamps: true,
    }
);

// Hash password before saving
userSchema.pre('save', async function (next) {
    if (!this.isModified('password')) {
        return next();
    }

    try {
        const salt = await bcrypt.genSalt(10);
        this.password = await bcrypt.hash(this.password, salt);
        next();
    } catch (error: any) {
        next(error);
    }
});

// Method to compare passwords
userSchema.methods.comparePassword = async function (
    candidatePassword: string
): Promise<boolean> {
    return bcrypt.compare(candidatePassword, this.password);
};

// Index for faster queries
userSchema.index({ email: 1 });
// Incremental-load watermark for the analytics pipeline
userSchema.index({ updatedAt: 1 });
userSchema.index({ role: 1, updatedAt: 1 });

export const User = mongoose.model<IUser>('User', userSchema);
