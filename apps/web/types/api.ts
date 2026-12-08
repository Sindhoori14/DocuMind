export interface OrganizationSummary {
  id: string;
  name: string;
  slug: string;
  org_role: string;
}

export interface UserSummary {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  active_organization: OrganizationSummary | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserSummary;
}

export interface WorkspaceOut {
  id: string;
  organization_id: string;
  name: string;
  slug: string;
  description: string | null;
  is_archived: boolean;
  require_approval: boolean;
  perm_epoch: number;
  manifest_epoch: number;
}

export interface OrganizationMemberOut {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  org_role: string;
  status: string;
}

export interface InvitationOut {
  id: string;
  organization_id: string;
  email: string;
  org_role: string;
  status: string;
  expires_at: string;
  invite_token?: string;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id: string;
    details?: Record<string, unknown>;
  };
}
