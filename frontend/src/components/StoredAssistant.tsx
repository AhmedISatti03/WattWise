import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { askStoredAssistant } from '../data/api';
import type { Selection } from '../data/api';
import { Button, Field, Panel } from './ui';
import './DemoAssistant.css';

export function StoredAssistant({ householdId, selection }: { householdId: string; selection: Selection }) {
  const [locale, setLocale] = useState<'en' | 'tr'>('en');
  const [message, setMessage] = useState('');
  const [turns, setTurns] = useState<{ question: string; answer: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  const tr = locale === 'tr';

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!message.trim() || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setFailed(false);
    try {
      const reply = await askStoredAssistant(householdId, selection, message, locale,
        AbortSignal.any([controller.signal, AbortSignal.timeout(100000)]));
      if (controller.signal.aborted) return;
      setTurns((previous) => [...previous, { question: message, answer: reply.answerText }]);
      setMessage('');
    } catch {
      if (!controller.signal.aborted) setFailed(true);
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <Panel title={tr ? 'Enerji asistanı' : 'Energy assistant'}
    subtitle={tr ? 'Hanenizin kayıtlı örnek verileri' : 'Your household’s stored synthetic readings'} className="demo-assistant">
    <div className="demo-assistant-controls"><label>{tr ? 'Dil' : 'Language'}
      <select value={locale} disabled={busy} onChange={(event) => setLocale(event.target.value === 'tr' ? 'tr' : 'en')}>
        <option value="en">English</option><option value="tr">Türkçe</option>
      </select>
    </label></div>
    <div role="log" aria-live="polite">{turns.map((turn, index) =>
      <div className="demo-assistant-turn" key={index}><p><strong>{turn.question}</strong></p><p>{turn.answer}</p></div>)}</div>
    {busy && <p role="status">{tr ? 'Veriler kontrol ediliyor…' : 'Checking household data…'}</p>}
    {failed && <p role="alert">{tr ? 'Sohbet şu anda kullanılamıyor.' : 'Chat is unavailable. The dashboard still works.'}</p>}
    <form className="demo-assistant-form" onSubmit={(event) => void send(event)}>
      <Field label={tr ? 'Haneniz hakkında soru sorun' : 'Ask about your household'}
        value={message} onChange={(event) => setMessage(event.target.value)} maxLength={4000} disabled={busy} />
      <Button type="submit" disabled={busy || !message.trim()}>{tr ? 'Gönder' : 'Send'}</Button>
    </form>
  </Panel>;
}
