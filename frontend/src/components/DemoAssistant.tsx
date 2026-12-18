import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Button, Field, Panel } from './ui';
import './DemoAssistant.css';

type Locale = 'en' | 'tr';
type Reference = { id: string; sourceType?: string; period?: { start: string; endExclusive: string } };
type Reply = { messageId: string; conversationId: string; answerText: string; references: Reference[] };
type Session = { username: string; household: string; expiresAt: string; csrfToken: string };
const base = '/api/v1/demo/assistant';
const text = {
  en: {
    title: 'Energy assistant', sample: 'Sign in to ask about your sample household.',
    language: 'Language', username: 'Demo username', password: 'Demo password',
    signIn: 'Sign in to chat', signOut: 'Sign out', sessionError: 'Couldn’t sign in. Check the demo credentials.',
    question: 'Ask about usage, appliances or budget', send: 'Send', wait: 'Checking the sample data…',
    error: 'Chat is unavailable. Check Ollama and try again.',
    starter: 'Which appliance used the most this week?', followUp: 'And what did it cost?',
  },
  tr: {
    title: 'Enerji asistanı', sample: 'Örnek haneniz hakkında soru sormak için giriş yapın.',
    language: 'Dil', username: 'Demo kullanıcı adı', password: 'Demo şifresi',
    signIn: 'Sohbet için giriş yap', signOut: 'Çıkış yap', sessionError: 'Giriş yapılamadı. Demo bilgilerini kontrol edin.',
    question: 'Tüketim, cihazlar veya bütçe hakkında soru sor', send: 'Gönder', wait: 'Örnek veriler kontrol ediliyor…',
    error: 'Sohbet kullanılamıyor. Ollama’yı kontrol edip tekrar deneyin.',
    starter: 'Bu hafta en çok elektriği hangi cihaz kullandı?', followUp: 'Peki maliyeti ne kadardı?',
  },
};

export function DemoAssistant() {
  const [locale, setLocale] = useState<Locale>('en');
  const [session, setSession] = useState<Session | null>(null);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [authBusy, setAuthBusy] = useState(true);
  const [authError, setAuthError] = useState(false);
  const [message, setMessage] = useState('');
  const [turns, setTurns] = useState<{ question: string; reply: Reply }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const pending = useRef<AbortController | null>(null);
  const copy = text[locale];

  useEffect(() => {
    const restore = new AbortController();
    void (async () => {
      try {
        const response = await fetch(`${base}/session`, { credentials: 'include', signal: restore.signal });
        if (response.ok && !restore.signal.aborted) setSession(await response.json());
      } catch {
        // The dashboard stays usable if the optional local chat service is offline.
      } finally {
        if (!restore.signal.aborted) setAuthBusy(false);
      }
    })();
    return () => {
      restore.abort();
      pending.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!session) return;
    const expiry = window.setTimeout(() => {
      pending.current?.abort();
      setSession(null);
      setTurns([]);
      setMessage('');
      setBusy(false);
    }, Math.max(0, Date.parse(session.expiresAt) - Date.now()));
    return () => window.clearTimeout(expiry);
  }, [session]);

  function reset() {
    setTurns([]);
    setMessage('');
    setError(false);
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAuthBusy(true);
    setAuthError(false);
    try {
      const response = await fetch(`${base}/sessions`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }), signal: AbortSignal.timeout(10000),
      });
      if (!response.ok) throw new Error('Sign-in failed');
      reset();
      setSession(await response.json());
    } catch {
      setAuthError(true);
    } finally {
      setPassword('');
      setAuthBusy(false);
    }
  }

  async function signOut() {
    if (!session) return;
    pending.current?.abort();
    setBusy(false);
    reset();
    setAuthBusy(true);
    try {
      const response = await fetch(`${base}/session`, {
        method: 'DELETE', credentials: 'include', headers: { 'X-CSRF-Token': session.csrfToken },
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok && response.status !== 401) throw new Error('Sign-out failed');
      setSession(null);
    } catch {
      setError(true);
    } finally {
      setAuthBusy(false);
    }
  }

  async function send(question: string) {
    if (!session || !question.trim() || busy || authBusy) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setError(false);
    try {
      const response = await fetch(`${base}/chat/messages`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrfToken },
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(100000)]),
        body: JSON.stringify({ message: question, locale, clientMessageId: crypto.randomUUID(),
          conversationId: turns.at(-1)?.reply.conversationId ?? null }),
      });
      if (controller.signal.aborted) return;
      if (response.status === 401) {
        reset();
        setSession(null);
        return;
      }
      if (!response.ok) throw new Error('Chat request failed');
      const reply: Reply = await response.json();
      if (controller.signal.aborted) return;
      setTurns(previous => [...previous, { question, reply }]);
      setMessage('');
    } catch {
      if (!controller.signal.aborted) setError(true);
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setBusy(false);
      }
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send(message);
  }

  return <Panel title={copy.title} subtitle={session?.household ?? copy.sample} className="demo-assistant">
    <div className="demo-assistant-controls">
      <label>{copy.language} <select value={locale} disabled={busy} onChange={event => {
        setLocale(event.target.value === 'tr' ? 'tr' : 'en');
        reset();
      }}><option value="en">English</option><option value="tr">Türkçe</option></select></label>
      {session && <Button type="button" variant="secondary" disabled={authBusy} onClick={() => void signOut()}>{copy.signOut}</Button>}
    </div>
    {!session ? <form className="demo-assistant-form" onSubmit={signIn}>
      <Field label={copy.username} autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} required />
      <Field label={copy.password} type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required />
      <Button type="submit" disabled={authBusy}>{copy.signIn}</Button>
      {authError && <p role="alert">{copy.sessionError}</p>}
    </form> : <>
    <div role="log" aria-live="polite" lang={locale}>
      {turns.map(({ question, reply }) => <div key={reply.messageId} className="demo-assistant-turn">
        <p><strong>{question}</strong></p>
        <p>{reply.answerText}</p>
        {reply.references.map(reference => <small key={reference.id} className="muted">
          {reference.id}
          {reference.period && ` · ${reference.period.start.slice(0, 10)} – ${reference.period.endExclusive.slice(0, 10)}`}
          {reference.sourceType === 'synthetic' && (locale === 'tr' ? ' · Örnek veri' : ' · Sample data')}
        </small>)}
      </div>)}
    </div>
    {busy && <p role="status">{copy.wait}</p>}
    {error && <p role="alert">{copy.error}</p>}
    <Button type="button" variant="secondary" disabled={busy || authBusy} onClick={() => void send(turns.length ? copy.followUp : copy.starter)}>
      {turns.length ? copy.followUp : copy.starter}
    </Button>
    <form className="demo-assistant-form" onSubmit={submit}>
      <Field label={copy.question} value={message} onChange={event => setMessage(event.target.value)}
        maxLength={4000} disabled={busy} />
      <Button type="submit" disabled={busy || authBusy || !message.trim()}>{copy.send}</Button>
    </form>
    </>}
  </Panel>;
}
