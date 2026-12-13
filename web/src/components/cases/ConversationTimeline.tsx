import { formatChannelLabel, formatEnumLabel, formatTimestamp } from "@/lib/badges";
import type { CaseMessageDetail } from "@/lib/types";

interface ConversationTimelineProps {
  messages: readonly CaseMessageDetail[];
}

const HIDDEN_METADATA_KEYS = new Set(["password", "token", "secret", "authorization", "api_key"]);

function safeMetadataEntries(metadata: Record<string, unknown>): Array<[string, string]> {
  const entries: Array<[string, string]> = [];
  for (const [key, value] of Object.entries(metadata)) {
    if (HIDDEN_METADATA_KEYS.has(key.toLowerCase())) {
      continue;
    }
    if (value === null || value === undefined) {
      continue;
    }
    const formatted =
      typeof value === "object" ? JSON.stringify(value) : String(value);
    entries.push([key, formatted]);
  }
  return entries;
}

export function ConversationTimeline({ messages }: ConversationTimelineProps) {
  const ordered = [...messages].sort((a, b) => {
    const tA = new Date(a.message.received_at).getTime();
    const tB = new Date(b.message.received_at).getTime();
    if (tA !== tB) {
      return tA - tB;
    }
    return new Date(a.linked_at).getTime() - new Date(b.linked_at).getTime();
  });

  return (
    <section
      aria-label="Conversation timeline"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
          Complaint Conversation Timeline
        </h2>
        <span className="text-xs text-slate-500">
          {ordered.length} chronological {ordered.length === 1 ? "message" : "messages"}
        </span>
      </div>

      {ordered.length === 0 ? (
        <p className="mt-4 text-sm italic text-slate-500">
          No complaint messages linked to this case.
        </p>
      ) : (
        <ol className="mt-4 space-y-4" data-testid="conversation-messages">
          {ordered.map((entry, idx) => {
            const msg = entry.message;
            const rawMeta = msg.metadata ?? {};
            const metadataEntries = safeMetadataEntries(rawMeta);
            const attachments = msg.attachments ?? [];
            const emailProvider =
              typeof rawMeta.provider_inbound_email === "object" &&
              rawMeta.provider_inbound_email !== null
                ? (rawMeta.provider_inbound_email as Record<string, unknown>)
                : null;
            const emailThreading =
              emailProvider &&
              typeof emailProvider.email_threading === "object" &&
              emailProvider.email_threading !== null
                ? (emailProvider.email_threading as Record<string, unknown>)
                : null;
            const threadRef =
              typeof rawMeta.conversation_id === "string" && rawMeta.conversation_id.trim()
                ? rawMeta.conversation_id.trim()
                : emailThreading && typeof emailThreading.thread_id === "string"
                  ? emailThreading.thread_id
                  : null;
            const msgVerified =
              typeof rawMeta.identity_verified === "boolean" ? rawMeta.identity_verified : null;

            return (
              <li
                key={msg.id}
                data-testid={`conversation-message-${idx}`}
                className="rounded-lg border border-slate-200 bg-slate-50/60 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-sky-100 px-2 py-0.5 font-medium text-sky-900">
                      Inbound Customer
                    </span>
                    <span className="font-semibold text-slate-900">{msg.sender_name}</span>
                    {msg.sender_identifier ? (
                      <span className="font-mono text-slate-500">({msg.sender_identifier})</span>
                    ) : null}
                    <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-slate-700">
                      {formatChannelLabel(msg.channel)}
                    </span>
                    <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-slate-600">
                      {formatEnumLabel(entry.relationship_type)}
                    </span>
                    {msgVerified !== null ? (
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                          msgVerified
                            ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
                            : "border border-amber-200 bg-amber-50 text-amber-800"
                        }`}
                      >
                        {msgVerified ? "Verified Identity" : "Unverified Sender"}
                      </span>
                    ) : null}
                    {threadRef ? (
                      <span
                        className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600"
                        data-testid={`message-thread-ref-${idx}`}
                      >
                        Thread: {threadRef}
                      </span>
                    ) : null}
                    {msg.language ? (
                      <span className="text-slate-500">Lang: {msg.language}</span>
                    ) : null}
                  </div>
                  <time className="text-slate-500" dateTime={msg.received_at}>
                    {formatTimestamp(msg.received_at)}
                  </time>
                </div>

                <p className="mt-3 whitespace-pre-wrap break-words rounded border border-slate-200 bg-white p-3 text-sm text-slate-900">
                  {msg.raw_text}
                </p>

                {attachments.length > 0 ? (
                  <div className="mt-3 space-y-1.5">
                    <p className="text-xs font-semibold text-slate-700">
                      Attachments ({attachments.length})
                    </p>
                    {attachments.map((att, attIdx) => {
                      const filename =
                        typeof att.filename === "string"
                          ? att.filename
                          : typeof att.name === "string"
                            ? att.name
                            : `Attachment #${attIdx + 1}`;
                      const contentType =
                        typeof att.content_type === "string"
                          ? att.content_type
                          : typeof att.mime_type === "string"
                            ? att.mime_type
                            : null;
                      const extractedText =
                        typeof att.extracted_text === "string" && att.extracted_text.trim().length > 0
                          ? att.extracted_text
                          : null;

                      return (
                        <div
                          key={`${msg.id}-att-${attIdx}`}
                          className="rounded border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs"
                        >
                          <div className="flex flex-wrap items-center gap-2 font-medium text-slate-900">
                            <span>{filename}</span>
                            {contentType ? (
                              <span className="font-mono text-[11px] text-slate-600">
                                ({contentType})
                              </span>
                            ) : null}
                          </div>
                          {extractedText ? (
                            <p className="mt-1 whitespace-pre-wrap text-slate-700">
                              {extractedText}
                            </p>
                          ) : (
                            <p className="mt-1 italic text-amber-900">
                              Document content has not been extracted — attachment metadata only.
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : null}

                {metadataEntries.length > 0 ? (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {metadataEntries.map(([key, val]) => (
                      <span
                        key={key}
                        className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600"
                      >
                        {key}: {val}
                      </span>
                    ))}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
