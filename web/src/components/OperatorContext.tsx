"use client";

import { createContext, useContext } from "react";
import type { OperatorPrincipal } from "@/lib/types";

const OperatorContext = createContext<OperatorPrincipal | null>(null);

export function OperatorProvider({
  principal,
  children,
}: {
  principal: OperatorPrincipal;
  children: React.ReactNode;
}) {
  return <OperatorContext.Provider value={principal}>{children}</OperatorContext.Provider>;
}

export function useOperatorPrincipal(): OperatorPrincipal | null {
  return useContext(OperatorContext);
}
