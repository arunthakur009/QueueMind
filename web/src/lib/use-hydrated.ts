import { useSyncExternalStore } from "react";

const subscribeNoop = () => () => {};
const getClientSnapshot = () => true;
const getServerSnapshot = () => false;

/**
 * Returns false during SSR/initial hydration and transitions cleanly to true
 * immediately after React hydrates on the client.
 */
export function useHydrated(): boolean {
  return useSyncExternalStore(subscribeNoop, getClientSnapshot, getServerSnapshot);
}
