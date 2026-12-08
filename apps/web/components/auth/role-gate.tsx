"use client";

import type { ReactNode } from "react";
import { useAuthStore } from "@/stores/auth-store";

interface RoleGateProps {
  allowedOrgRoles?: string[];
  fallback?: ReactNode;
  children: ReactNode;
}

/**
 * UX-only visibility gate. All authorization is strictly enforced server-side (ADR-009).
 */
export function RoleGate({ allowedOrgRoles, fallback = null, children }: RoleGateProps) {
  const orgRole = useAuthStore((s) => s.user?.active_organization?.org_role);
  if (!allowedOrgRoles || allowedOrgRoles.length === 0) {
    return <>{children}</>;
  }
  if (!orgRole || !allowedOrgRoles.includes(orgRole)) {
    return <>{fallback}</>;
  }
  return <>{children}</>;
}
