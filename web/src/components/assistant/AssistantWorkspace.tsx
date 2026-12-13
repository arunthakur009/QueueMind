"use client";

import { useCallback, useState } from "react";
import type { ClientSessionState } from "eve/client";
import { useOperatorPrincipal } from "@/components/OperatorContext";
import type { OperatorPrincipal } from "@/lib/types";
import { AssistantSessionPane } from "./AssistantSessionPane";

interface AssistantWorkspaceProps {
  principalOverride?: OperatorPrincipal;
}

function getStorageKey(principal: OperatorPrincipal): string {
  return `qm_eve_session:${principal.tenant_id}:${principal.user_id}`;
}

function loadSavedSession(principal: OperatorPrincipal): ClientSessionState | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const raw = window.sessionStorage.getItem(getStorageKey(principal));
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<ClientSessionState>;
    if (typeof parsed.sessionId !== "string" || typeof parsed.streamIndex !== "number") {
      return null;
    }
    return { sessionId: parsed.sessionId, streamIndex: parsed.streamIndex };
  } catch {
    return null;
  }
}

export function AssistantWorkspace({ principalOverride }: AssistantWorkspaceProps) {
  const contextPrincipal = useOperatorPrincipal();
  const principal = principalOverride ?? contextPrincipal;
  const [mountNonce, setMountNonce] = useState(0);
  const [initialSession, setInitialSession] = useState<ClientSessionState | null>(() =>
    principal ? loadSavedSession(principal) : null,
  );

  const handlePersistSession = useCallback(
    (next: ClientSessionState | null) => {
      if (!principal || typeof window === "undefined") {
        return;
      }
      const key = getStorageKey(principal);
      if (!next) {
        window.sessionStorage.removeItem(key);
        return;
      }
      // Store only Eve's non-secret session cursor (never JWTs or credentials)
      window.sessionStorage.setItem(
        key,
        JSON.stringify({ sessionId: next.sessionId, streamIndex: next.streamIndex }),
      );
    },
    [principal],
  );

  const handleResetSessionPane = useCallback(() => {
    setInitialSession(null);
    setMountNonce((n) => n + 1);
  }, []);

  if (!principal) {
    return null;
  }

  return (
    <AssistantSessionPane
      key={`${principal.tenant_id}:${principal.user_id}:${mountNonce}`}
      principal={principal}
      initialSession={initialSession}
      onPersistSession={handlePersistSession}
      onResetSessionPane={handleResetSessionPane}
    />
  );
}
