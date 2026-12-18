export type NoticeStatus = 'DRAFT' | 'ACTIVE' | 'INACTIVE';
export type EmailDeliveryStatus = 'PENDING' | 'PROCESSING' | 'SENT' | 'FAILED' | 'SKIPPED';

export interface RecipientSelection {
  all_active_users: boolean;
  user_ids: string[];
  department_ids: string[];
  user_type_ids: string[];
  role_ids: string[];
  project_ids: string[];
}

export interface NoticeAccessSummary {
  can_manage_global: boolean;
  can_manage_project: boolean;
  has_managed_projects: boolean;
  managed_project_count: number;
  can_manage: boolean;
}

export interface NoticeAttachmentDto {
  id: string;
  notice_id: string;
  original_file_name: string;
  file_extension: string;
  mime_type: string;
  file_size: number;
  is_previewable: boolean;
  created_at: string;
}

export interface NoticeAdminListItem {
  id: string;
  title: string;
  status: NoticeStatus;
  send_email: boolean;
  recipient_type: string;
  recipient_summary: string;
  total_recipients: number;
  attachment_count: number;
  attachment_names: string[];
  email_sent_count: number;
  email_failed_count: number;
  email_pending_count: number;
  email_skipped_count: number;
  published_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface NoticePagination {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
}

export interface NoticeSummaryCards {
  total_notices: number;
  active_notices: number;
  inactive_notices: number;
  total_email_failures: number;
}

export interface NoticeAdminListResponse {
  items: NoticeAdminListItem[];
  pagination: NoticePagination;
  summary: NoticeSummaryCards;
}

export interface NoticeRecipientReportItem {
  recipient_id: string;
  user_id: string;
  employee_name: string;
  email: string;
  department: string;
  email_log_id: string | null;
  email_status: EmailDeliveryStatus;
  sent_at: string | null;
  last_attempt_at: string | null;
  retry_count: number;
  error_message: string | null;
  can_retry: boolean;
  is_read: boolean;
  read_at: string | null;
}

export interface NoticeDetailMetrics {
  total_recipients: number;
  read_count: number;
  unread_count: number;
  email_sent_count: number;
  email_pending_count: number;
  email_failed_count: number;
  email_skipped_count: number;
}

export interface NoticeCriteriaSummary {
  label: string;
  all_active_users: boolean;
  users?: string[];
  departments?: string[];
  user_types?: string[];
  roles?: string[];
}

export interface NoticeAdminDetail {
  id: string;
  title: string;
  message: string;
  message_plain: string;
  recipient_type: string;
  recipient_filters: RecipientSelection;
  recipient_criteria: NoticeCriteriaSummary;
  send_email: boolean;
  status: NoticeStatus;
  created_by_name: string;
  updated_by_name: string;
  published_by_name: string | null;
  deactivated_by_name: string | null;
  published_at: string | null;
  deactivated_at: string | null;
  deactivation_reason: string | null;
  created_at: string;
  updated_at: string;
  attachments: NoticeAttachmentDto[];
  metrics: NoticeDetailMetrics;
  recipient_report: {
    items: NoticeRecipientReportItem[];
    pagination: NoticePagination;
  };
}

export interface EmployeeNoticeListItem {
  id: string;
  title: string;
  message_preview: string;
  published_by_name: string;
  published_at: string | null;
  attachment_count: number;
  is_read: boolean;
  read_at: string | null;
}

export interface EmployeeNoticeListResponse {
  items: EmployeeNoticeListItem[];
  unread_count: number;
  pagination: NoticePagination;
}

export interface EmployeeNoticeDetail {
  id: string;
  title: string;
  message: string;
  published_by_name: string;
  published_at: string | null;
  is_read: boolean;
  read_at: string | null;
  attachments: NoticeAttachmentDto[];
}

export interface NoticeNotificationItem {
  notice_id: string;
  title: string;
  message_preview: string;
  published_at: string | null;
  is_read: boolean;
  read_at: string | null;
}

export interface NoticeNotificationsResponse {
  unread_count: number;
  items: NoticeNotificationItem[];
}

export interface RecipientUserOption {
  id: string;
  name: string;
  email: string;
  department: string;
  user_type: string;
}

export interface RecipientGroupOption {
  id: string;
  name: string;
  code?: string;
  member_count?: number;
}

export interface RecipientPreviewResponse {
  total_recipients: number;
  sample: Array<{ id: string; name: string; email: string }>;
}

export const NOTICE_MAX_TITLE_LENGTH = 200;
export const NOTICE_MAX_ATTACHMENTS = 5;
export const NOTICE_MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024;
export const NOTICE_ALLOWED_EXTENSIONS = [
  '.png',
  '.jpg',
  '.jpeg',
  '.doc',
  '.docx',
  '.xls',
  '.xlsx',
  '.ppt',
  '.pptx',
  '.pdf',
  '.txt',
  '.csv',
] as const;

export function formatAttachmentSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
