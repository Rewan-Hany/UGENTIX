import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { BackLink } from '../../components/applications/DetailLists';
import { Alert, Button, Card, Input } from '../../components/ui';
import { CapabilityNotice } from '../../components/capabilities/CapabilityNotice';
import { getServiceErrorMessage } from '../../services/applications';
import { testService } from '../../services/tests';
import '../../components/applications/applications.css';

/**
 * Start a test: a name, a URL, one button.
 *
 * Everything the run needs after that - how many visitors, who they are, what they try to do, how long the run may
 * take - the backend decides. The two optional numbers under "Options" are the only knobs, and leaving them empty
 * is the normal case.
 */
export function NewTestPage() {
  const navigate = useNavigate();
  const [url, setUrl] = useState('');
  const [maxPages, setMaxPages] = useState('');
  const [minutes, setMinutes] = useState('');
  const [errors, setErrors] = useState<{ name?: string; url?: string }>({});
  const [submitError, setSubmitError] = useState<string>();
  const [busy, setBusy] = useState(false);

  function validate(): boolean {
    const next: { name?: string; url?: string } = {};
    const target = url.trim();
    if (!target) next.url = 'Paste the address of the page to test.';
    else if (!/^https?:\/\//i.test(target)) next.url = 'The address must start with http:// or https://';
    setErrors(next);
    return Object.keys(next).length === 0;
  }

  async function start() {
    if (!validate()) return;
    setBusy(true);
    setSubmitError(undefined);
    try {
      const result = await testService.submitQuickTest({
        application_name: new URL(url.trim()).hostname.slice(0, 80),
        target_url: url.trim(),
        ...(maxPages ? { max_pages: Number(maxPages) } : {}),
        ...(minutes ? { time_budget_minutes: Number(minutes) } : {}),
      });
      navigate(`/analyses/${result.simulation_id}`);
    } catch (error) {
      setSubmitError(getServiceErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page" style={{ maxWidth: 720 }}>
      <BackLink to="/dashboard">Back to dashboard</BackLink>
      <div className="page-head">
        <div>
          <h1>Start a test</h1>
          <p>Paste the product URL. UGENTIX tests it, researches its market, identifies likely customers and prepares a prioritized improvement and marketing plan. Only test sites you are authorized to test.</p>
        </div>
      </div>
      <CapabilityNotice />
      <Card padding="lg">
        <div style={{ display: 'grid', gap: 'var(--space-4)' }}>
          <Input
            label="Address of the page to test"
            name="target_url"
            placeholder="https://example.com"
            value={url}
            error={errors.url}
            onChange={(e) => { setUrl(e.target.value); setErrors((x) => ({ ...x, url: undefined })); }}
            onKeyDown={(e) => { if (e.key === 'Enter') start(); }}
          />
          {submitError && <Alert tone="error">{submitError}</Alert>}
          <div style={{ display: 'flex', gap: 'var(--space-3)', alignItems: 'center', flexWrap: 'wrap' }}>
            <Button onClick={start} loading={busy} disabled={busy} icon="newTest">Start full analysis</Button>
            <span className="settings-note" style={{ margin: 0 }}>A run takes a few minutes. You can leave this page.</span>
          </div>
          <details className="ux-details">
            <summary>Options</summary>
            <p className="settings-note">Leave both empty unless you want to cap the run. The engine uses its own defaults.</p>
            <div className="goal-add">
              <Input label="Pages to visit (1 to 20)" name="max_pages" type="number" value={maxPages}
                     onChange={(e) => setMaxPages(e.target.value)} />
              <Input label="Time limit in minutes (1 to 15)" name="minutes" type="number" value={minutes}
                     onChange={(e) => setMinutes(e.target.value)} />
            </div>
          </details>
        </div>
      </Card>
    </div>
  );
}
