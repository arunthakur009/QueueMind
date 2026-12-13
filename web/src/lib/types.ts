export type UserRole =
  | "support_agent"
  | "support_manager"
  | "ops_lead"
  | "admin";

export type Channel = "email" | "website_chat" | "instagram" | "x";

export type Priority =
  | "P0_CRITICAL"
  | "P1_HIGH"
  | "P2_ELEVATED"
  | "P3_NORMAL"
  | "P4_LOW"
  | "UNCLASSIFIED";

export type CaseStatus =
  | "NEW"
  | "TRIAGED"
  | "ASSIGNED"
  | "IN_PROGRESS"
  | "AWAITING_CUSTOMER"
  | "AWAITING_APPROVAL"
  | "ESCALATED"
  | "RESOLVED"
  | "CLOSED";

export type CaseCategory =
  | "PRODUCT_SAFETY"
  | "PRODUCT_DEFECT"
  | "DELIVERY"
  | "REFUND"
  | "CANCELLATION"
  | "INSTALLATION"
  | "LEGAL"
  | "FRAUD"
  | "GENERAL";

export type RelationshipType =
  | "PRIMARY"
  | "FOLLOW_UP"
  | "DUPLICATE"
  | "CROSS_CHANNEL";

export type ApprovalStatus =
  | "PENDING"
  | "APPROVED"
  | "REJECTED"
  | "CANCELLED";

export type ActorType = "SYSTEM" | "HUMAN" | "AGENT" | "SEED";

export type EvidenceSource =
  | "customer_message"
  | "company_record"
  | "system_inference"
  | "attachment_metadata";

export type ExternalActionStatus =
  | "EXECUTION_INITIATED"
  | "EXECUTION_SUCCEEDED"
  | "EXECUTION_FAILED";

export type SupportTeam =
  | "triage"
  | "safety_escalation"
  | "legal_compliance"
  | "fraud_risk"
  | "product_support"
  | "orders_fulfillment"
  | "refunds_billing";

export interface UserRead {
  id: string;
  tenant_id: string;
  username: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface OperatorPrincipal {
  user_id: string;
  tenant_id: string;
  tenant_slug: string;
  username: string;
  display_name: string;
  role: UserRole;
}

export interface FastApiAuthTokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: UserRead;
}

export interface SafeLoginResponse {
  authenticated: true;
  user: UserRead;
}

export interface SafeMeResponse {
  authenticated: true;
  principal: OperatorPrincipal;
}

export interface HealthResponse {
  status: string;
  service: string;
  database_connected: boolean;
}

export interface CaseMessageLink {
  case_id: string;
  message_id: string;
  linked_at: string;
  relationship_type: RelationshipType;
}

export interface CaseRead {
  id: string;
  case_reference: string;
  customer_id: string | null;
  title: string;
  description: string;
  category: CaseCategory;
  status: CaseStatus;
  priority: Priority;
  assigned_team: string | null;
  assigned_agent: string | null;
  product_name: string | null;
  order_reference: string | null;
  latest_customer_request: string | null;
  first_received_at: string;
  last_received_at: string;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
  case_messages: CaseMessageLink[];
}

export interface CustomerIdentityRead {
  id: string;
  customer_id: string;
  channel: Channel;
  external_identifier: string;
  verified: boolean;
  created_at: string;
}

export interface CustomerRead {
  id: string;
  display_name: string;
  email: string | null;
  phone: string | null;
  created_at: string;
  updated_at: string;
  identities: CustomerIdentityRead[];
}

export interface ComplaintMessageRead {
  id: string;
  channel: Channel;
  external_message_id: string | null;
  customer_id: string | null;
  sender_name: string;
  sender_identifier: string | null;
  raw_text: string;
  language: string | null;
  received_at: string;
  metadata: Record<string, unknown>;
  attachments: Array<Record<string, unknown>>;
  created_at: string;
}

export interface CaseMessageDetail {
  relationship_type: RelationshipType;
  linked_at: string;
  message: ComplaintMessageRead;
}

export interface EvidenceRecord {
  text?: string;
  risk_type?: string | null;
  category?: string | null;
  source?: EvidenceSource | string;
  message_id?: string | null;
}

export interface ScoreBreakdown {
  risk_severity: number;
  customer_impact: number;
  time_sensitivity: number;
  unresolved_history: number;
  public_exposure: number;
  weighted_score: number;
}

export interface RiskAssessmentRead {
  id: string;
  case_id: string;
  priority: Priority;
  risk_score: number | null;
  confidence: number | null;
  risk_types: string[];
  evidence: Array<EvidenceRecord | Record<string, unknown>>;
  missing_information: string[];
  explanation: string;
  requires_human_review: boolean;
  assessed_at: string;
}

export interface AssessCaseResponse {
  case: CaseRead;
  assessment: RiskAssessmentRead;
  category: CaseCategory;
  applied_override: string | null;
  score_breakdown: ScoreBreakdown | null;
}

export interface ApprovalRead {
  id: string;
  case_id: string;
  action_type: string;
  proposed_action: Record<string, unknown>;
  status: ApprovalStatus;
  requested_by: string;
  reviewed_by: string | null;
  reviewer_comment: string | null;
  created_at: string;
  reviewed_at: string | null;
}

export interface ExternalActionExecutionRead {
  id: string;
  tenant_id: string;
  case_id: string;
  approval_id: string;
  adapter_name: string;
  action_type: string;
  idempotency_key: string;
  status: ExternalActionStatus;
  initiated_by: string;
  request_payload: Record<string, unknown>;
  response_payload: Record<string, unknown>;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
  deduplicated?: boolean;
}

export interface CaseDetailResponse {
  case: CaseRead;
  customer: CustomerRead | null;
  messages: CaseMessageDetail[];
  assessments: RiskAssessmentRead[];
  approvals: ApprovalRead[];
}

export interface QueueItemResponse {
  case: CaseRead;
  customer_name: string | null;
  message_count: number;
  latest_assessment: RiskAssessmentRead | null;
  channels?: Channel[];
  latest_channel?: Channel | null;
  conversation_ref?: string | null;
  customer_identity_verified?: boolean | null;
  has_attachments?: boolean;
  attachment_count?: number;
}

export interface QueueSummaryResponse {
  total_cases: number;
  total_messages: number;
  by_priority: Record<string, number>;
  by_category: Record<string, number>;
  by_status: Record<string, number>;
  requires_human_review_count: number;
  pending_approvals_count: number;
}

export interface AuditLogDetailRead {
  id: string;
  tenant_id: string;
  case_id: string | null;
  actor_type: ActorType;
  actor_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  sequence_number: number | null;
  prev_hash: string | null;
  record_hash: string | null;
  created_at: string;
}

export interface QueueFilters {
  priority?: Priority;
  status?: CaseStatus;
  category?: CaseCategory;
  search?: string;
}

export interface CaseAssignRequest {
  assigned_team?: SupportTeam | null;
  assigned_agent?: string | null;
}

export interface CaseStatusUpdateRequest {
  status: CaseStatus;
  reason?: string | null;
  expected_status?: CaseStatus | null;
}

export interface ApprovalDecisionRequest {
  decision: "APPROVED" | "REJECTED";
  reviewer_comment?: string | null;
}

export interface AuditLogListResponse {
  items: AuditLogDetailRead[];
  total: number;
  limit: number;
  offset: number;
}

export interface AuditVerificationResponse {
  valid: boolean;
  checked_count: number;
  errors: string[];
}

export interface AuditLogFilters {
  action?: string;
  case_id?: string;
  actor_id?: string;
  limit?: number;
  offset?: number;
}

export interface UserListFilters {
  role?: UserRole;
  isActive?: boolean;
  limit?: number;
  offset?: number;
}

export interface UserCreateRequest {
  username: string;
  display_name: string;
  password: string;
  role: UserRole;
}

export type VerificationType = "order" | "refund" | "installation" | "service_history";
export type VerificationStatus = "verified" | "contradicted" | "unverified" | "unavailable";

export interface VerificationFindingResponse {
  status: VerificationStatus;
  verification_type: VerificationType;
  case_reference: string;
  evidence_summary: string;
  evidence_source: string;
  evidence_timestamp: string | null;
  is_mock_source: boolean;
  source_mode: "mock_adapter" | "internal_case_database" | "unavailable";
  customer_claim_summary: string | null;
  company_record_summary: Record<string, unknown> | null;
  limitations: string[];
  missing_information: string[];
}

export type EvidenceProvenance =
  | "verified_company_record"
  | "customer_reported"
  | "unverified_external_claim"
  | "ai_inference"
  | "missing_information";

export type ResponseType =
  | "ACKNOWLEDGEMENT"
  | "INFORMATION_REQUEST"
  | "TROUBLESHOOTING_GUIDANCE"
  | "STATUS_UPDATE"
  | "APOLOGY_AND_EXPLANATION"
  | "REFUND_PROPOSAL"
  | "REPLACEMENT_PROPOSAL"
  | "REPAIR_PROPOSAL"
  | "CANCELLATION_PROPOSAL"
  | "SAFETY_ESCALATION"
  | "LEGAL_ESCALATION"
  | "FRAUD_ESCALATION";

export type ResolutionActionType =
  | "REFUND"
  | "REPLACEMENT"
  | "REPAIR"
  | "ORDER_CANCELLATION"
  | "TECHNICAL_TROUBLESHOOTING"
  | "SERVICE_APPOINTMENT"
  | "ESCALATION"
  | "REQUEST_ADDITIONAL_INFO";

export type CustomerSentiment =
  | "CALM"
  | "CONCERNED"
  | "FRUSTRATED"
  | "ANGRY"
  | "URGENT_DISTRESS";

export type DraftStatus =
  | "GENERATED"
  | "NEEDS_REVIEW"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EDITED"
  | "READY_FOR_DELIVERY"
  | "SENT"
  | "DELIVERY_FAILED"
  | "SUPERSEDED";

export type DeliveryStatus =
  | "DELIVERY_INITIATED"
  | "DELIVERY_SUCCEEDED"
  | "DELIVERY_FAILED";

export interface EvidenceReferenceItem {
  ref_id: string;
  provenance: EvidenceProvenance;
  source_label: string;
  summary: string;
  is_mock_source: boolean;
  timestamp?: string | null;
}

export interface GroundedClaim {
  statement: string;
  provenance: EvidenceProvenance;
  evidence_ref_ids: string[];
  verified: boolean;
}

export interface ResolutionProposal {
  proposed_action: ResolutionActionType;
  reason: string;
  relevant_evidence: string[];
  preconditions: string[];
  customer_intent: string;
  expected_operator_role: UserRole;
  requires_approval: boolean;
  unresolved_uncertainty: string[];
  proposed_payload: Record<string, unknown>;
}

export interface DraftPolicyValidationResult {
  valid: boolean;
  violations: string[];
  warnings: string[];
  requires_human_review: boolean;
  requires_approval: boolean;
  required_role: UserRole | null;
  initial_status: DraftStatus;
  reasons: string[];
}

export interface ResponseDeliveryAttemptRead {
  id: string;
  tenant_id: string;
  case_id: string;
  draft_id: string;
  channel: Channel;
  adapter_name: string;
  idempotency_key: string;
  status: DeliveryStatus;
  is_simulated: boolean;
  initiated_by: string;
  delivered_text: string;
  request_payload: Record<string, unknown>;
  response_payload: Record<string, unknown>;
  external_reference: string | null;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
  deduplicated?: boolean;
}

export interface ResponseDraftRead {
  id: string;
  draft_id: string;
  tenant_id: string;
  case_id: string;
  case_reference: string;
  version: number;
  status: DraftStatus;
  channel: Channel;
  detected_language: string | null;
  language: string;
  intent_summary: string;
  customer_sentiment: CustomerSentiment;
  response_type: ResponseType;
  original_text: string;
  response_text: string;
  approved_text: string | null;
  evidence_references: EvidenceReferenceItem[];
  claims: GroundedClaim[];
  resolution_proposal: ResolutionProposal | null;
  policy_validation: DraftPolicyValidationResult;
  missing_information: string[];
  safety_escalation: boolean;
  requires_human_review: boolean;
  requires_approval: boolean;
  confidence: number;
  stale: boolean;
  stale_reason: string | null;
  approval_id: string | null;
  approval_status: ApprovalStatus | null;
  model_metadata: Record<string, unknown>;
  created_by: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
  created_at: string;
  updated_at: string;
  deliveries: ResponseDeliveryAttemptRead[];
}

export interface ResponseDraftEditRequest {
  response_text: string;
  language?: string | null;
  edit_note?: string | null;
}

export interface ResponseDraftDecisionRequest {
  decision: "APPROVED" | "REJECTED";
  comment?: string | null;
}
