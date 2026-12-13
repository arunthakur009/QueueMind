"use client";

import { useCallback, useState } from "react";
import type { ClientSessionState } from "eve/client";
import { useOperatorPrincipal } from "@/components/OperatorContext";
import type { OperatorPrincipal } from "@/lib/types";
import { useHydrated } from "@/lib/use-hydrated";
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

interface HydratedAssistantWorkspaceProps {
  principal: OperatorPrincipal;
  onPersistSession: (next: ClientSessionState | null) => void;
  onResetSessionPane: () => void;
}

function HydratedAssistantWorkspace({
  principal,
  onPersistSession,
  onResetSessionPane,
}: HydratedAssistantWorkspaceProps) {
  // Read sessionStorage strictly after client hydration completes so SSR and
  // the browser's first hydration render start identically with null.
  const [initialSession] = useState<ClientSessionState | null>(() => loadSavedSession(principal));

  return (
    <AssistantSessionPane
      principal={principal}
      initialSession={initialSession}
      onPersistSession={onPersistSession}
      onResetSessionPane={onResetSessionPane}
    />
  );
}

export function AssistantWorkspace({ principalOverride }: AssistantWorkspaceProps) {
  const contextPrincipal = useOperatorPrincipal();
  const principal = principalOverride ?? contextPrincipal;
  const hydrated = useHydrated();
  const [mountNonce, setMountNonce] = useState(0);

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
    setMountNonce((n) => n + 1);
  }, []);

  if (!principal) {
    return null;
  }

  if (!hydrated) {
    return (
      <AssistantSessionPane
        key={`${principal.tenant_id}:${principal.user_id}:ssr`}
        principal={principal}
        initialSession={null}
        onPersistSession={handlePersistSession}
        onResetSessionPane={handleResetSessionPane}
      />
    );
  }

  return (
    <HydratedAssistantWorkspace
      key={`${principal.tenant_id}:${principal.user_id}:${mountNonce}`}
      principal={principal}
      onPersistSession={handlePersistSession}
      onResetSessionPane={handleResetSessionPane}
    />
  );
}
