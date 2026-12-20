// Sign-in and registration screens (#21), connected to the backend account endpoints.
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, CheckCircle2, LoaderCircle } from 'lucide-react';
import { Button, Field, Panel } from '../components/ui';
import { ApiError } from '../data/api';
import { useSession } from '../data/session';

const MIN_PASSWORD = 15;
const MAX_PASSWORD = 128;

type Errors = { email?: string; password?: string; confirm?: string; form?: string };

function validate(email: string, password: string, confirm: string, register: boolean): Errors {
  const errors: Errors = {};
  if (!email.trim()) errors.email = 'Enter your email address.';
  else if (!/^\S+@\S+\.\S+$/.test(email.trim())) errors.email = 'Enter a valid email address.';
  if (!password) errors.password = 'Enter your password.';
  else if (register && password.length < MIN_PASSWORD) errors.password = `Use at least ${MIN_PASSWORD} characters.`;
  else if (register && password.length > MAX_PASSWORD) errors.password = `Use at most ${MAX_PASSWORD} characters.`;
  if (register && password && confirm !== password) errors.confirm = 'The passwords do not match.';
  return errors;
}

// Maps backend errors to messages next to the right field, or above the form.
function fromApiError(e: unknown): Errors {
  if (!(e instanceof ApiError)) return { form: 'Could not reach the WattWise service. Check that the backend is running and try again.' };
  switch (e.code) {
    case 'invalid_credentials': return { form: 'Check your email and password.' };
    case 'account_conflict': return { email: 'An account with this email already exists. Sign in instead.' };
    case 'origin_forbidden':
    case 'secure_transport_required': return { form: 'This address is not allowed to sign in. Open the app at http://127.0.0.1:5173.' };
  }
  if (e.status === 429) return { form: `Too many sign-in attempts. Try again in ${e.retryAfterSeconds ?? 60} seconds.` };
  if (e.status === 422 && e.fieldErrors.length) {
    const errors: Errors = {};
    for (const f of e.fieldErrors) {
      if (f.path === 'email') errors.email = 'Enter a valid email address.';
      else if (f.path === 'password') errors.password = `Use between ${MIN_PASSWORD} and ${MAX_PASSWORD} characters.`;
      else errors.form = f.message;
    }
    return errors;
  }
  return { form: `${e.message}${e.requestId ? ` (request ${e.requestId})` : ''}` };
}

export function Account({ register = false }: { register?: boolean }) {
  const { state, signIn, register: createAccount, signOut } = useSession();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState(false);

  if (state.status === 'signed-in') {
    const { session } = state;
    return <Panel title="You are signed in" subtitle={session.user.email}>
      <div className="account-form">
        <p className="success"><CheckCircle2 size={18} />Signed in as {session.user.email}.</p>
        <Link to={session.householdId ? '/dashboard' : '/household/setup'} className="text-link">{session.householdId ? 'Go to your overview' : 'Set up your household'} <ArrowRight size={16} /></Link>
        <Button variant="secondary" onClick={() => void signOut()}>Sign out</Button>
      </div>
    </Panel>;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = validate(email, password, confirm, register);
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      const session = register ? await createAccount(email.trim(), password) : await signIn(email.trim(), password);
      setPassword('');
      setConfirm('');
      navigate(session.householdId ? '/dashboard' : '/household/setup');
    } catch (e) {
      setErrors(fromApiError(e));
    } finally {
      setBusy(false);
    }
  }

  return <Panel title={register ? 'Create an account' : 'Sign in to WattWise'} subtitle={register ? `Use at least ${MIN_PASSWORD} characters for your password.` : 'Use the email and password of your WattWise account.'}>
    <form className="account-form" onSubmit={submit} noValidate>
      {state.status === 'unavailable' && <div className="inline-notice" role="status"><AlertCircle size={18} /><div><strong>Could not check your session</strong><p>The WattWise service did not respond. You can still try to sign in.</p></div></div>}
      {errors.form && <div className="inline-notice" role="alert"><AlertCircle size={18} /><div><strong>{register ? 'Could not create the account' : 'Could not sign in'}</strong><p>{errors.form}</p></div></div>}
      <Field label="Email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} error={errors.email} disabled={busy} />
      <Field label="Password" type="password" autoComplete={register ? 'new-password' : 'current-password'} value={password} onChange={(e) => setPassword(e.target.value)} error={errors.password} hint={register ? `${MIN_PASSWORD}–${MAX_PASSWORD} characters.` : undefined} disabled={busy} />
      {register && <Field label="Confirm password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} error={errors.confirm} disabled={busy} />}
      <Button type="submit" disabled={busy || state.status === 'loading'}>{busy && <LoaderCircle className="spin" size={16} />}{register ? 'Create account' : 'Sign in'}</Button>
      <Link to={register ? '/sign-in' : '/register'} className="text-link">{register ? 'Already have an account? Sign in' : 'New to WattWise? Create an account'}</Link>
    </form>
  </Panel>;
}
