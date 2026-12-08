import { z } from "zod";

export const loginSchema = z.object({
  email: z.string().email("Enter a valid work email address"),
  password: z.string().min(1, "Password is required"),
});

export const registerSchema = z.object({
  fullName: z.string().min(2, "Full name must be at least 2 characters"),
  email: z.string().email("Enter a valid work email address"),
  password: z.string().min(10, "Password must be at least 10 characters"),
  organizationName: z.string().min(2, "Organization name must be at least 2 characters"),
});

export type LoginValues = z.infer<typeof loginSchema>;
export type RegisterValues = z.infer<typeof registerSchema>;
