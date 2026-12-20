// App-wide sign-in state (#21). Screens read it with useSession(); only this file
// talks to the account functions in api.ts, so the session lives in one place.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import * as api from './api';
import type { Session } from './api';

type SessionState =
  | { status: 'loading' }
  | { status: 'signed-out' }
  | { status: 'signed-in'; session: Session }
  | { status: 'unavailable'; error: Error };

type SessionContextValue = {
  state: SessionState;
  signIn: (email: string, password: string) => Promise<Session>;
  register: (email: string, password: string) => Promise<Session>;
  signOut: () => Promise<void>;
  retry: () => void;
  /** Records the household created for the signed-in account. */
  setHouseholdId: (householdId: string) => void;
};

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => api.onSessionExpired(() => setState({ status: 'signed-out' })), []);

  // After a page reload, ask the backend whether the session cookie is still valid.
  useEffect(() => {
    const controller = new AbortController();
    setState({ status: 'loading' });
    api.restoreSession(controller.signal)
      .then((session) => setState(session ? { status: 'signed-in', session } : { status: 'signed-out' }))
      .catch((error: Error) => { if (!controller.signal.aborted) setState({ status: 'unavailable', error }); });
    return () => controller.abort();
  }, [attempt]);

  const signIn = useCallback(async (email: string, password: string) => {
    const session = await api.signIn(email, password);
    setState({ status: 'signed-in', session });
    return session;
  }, []);

  // The backend does not sign in on registration, so sign in right after it.
  const register = useCallback(async (email: string, password: string) => {
    await api.register(email, password);
    return signIn(email, password);
  }, [signIn]);

  const signOut = useCallback(async () => {
    try {
      await api.signOut();
    } finally {
      setState({ status: 'signed-out' });
    }
  }, []);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const setHouseholdId = useCallback((householdId: string) => {
    setState((current) => current.status === 'signed-in' ? { status: 'signed-in', session: { ...current.session, householdId } } : current);
  }, []);
  const value = useMemo(() => ({ state, signIn, register, signOut, retry, setHouseholdId }), [state, signIn, register, signOut, retry, setHouseholdId]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error('useSession must be used inside SessionProvider.');
  return value;
}
