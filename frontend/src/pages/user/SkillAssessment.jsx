import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../core/auth/AuthContext';
import { useToast } from '../../components/common/Toast';
import client from '../../core/api/client';
import Button from '../../components/common/Button';
import CatalogPicker from '../../components/common/CatalogPicker';
import ROUTES from '../../core/routes';
import '../../styles/pages/portal.css';

export default function SkillAssessment() {
  const navigate = useNavigate();
  const toast = useToast();
  const { user } = useAuth();

  // Only roles and skills from the server's catalogue can be chosen
  const [catalog, setCatalog] = useState({ roles: [], skills: [], max_skills: 10 });
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');

  const [role, setRole] = useState('');
  const [skills, setSkills] = useState([]);
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    client.get('/catalog/skills')
      .then(({ data }) => { if (!cancelled) setCatalog(data); })
      .catch(() => { if (!cancelled) setCatalogError('Could not load the list of skills. Please refresh the page.'); })
      .finally(() => { if (!cancelled) setCatalogLoading(false); });
    return () => { cancelled = true; };
  }, []);

  async function handleSubmit(e) {
    e.preventDefault();
    const nextErrors = {};
    if (!role) nextErrors.role = 'Choose your target role from the list.';
    if (!skills.length) nextErrors.skills = 'Choose at least one skill from the list.';
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) return;

    const startTime = Date.now();
    try {
      setLoading(true);
      const formData = new FormData();
      formData.append('role', role);
      formData.append('skill_text', skills.join(', '));
      if (user?.full_name) formData.append('candidate_name', user.full_name);
      if (user?.email) formData.append('candidate_email', user.email);

      // Trigger ingest endpoint with skill_text + role (the server re-checks both)
      const res = await client.post('/ingest', formData);

      const elapsed = Date.now() - startTime;
      const remaining = Math.max(0, 1100 - elapsed);
      setTimeout(() => {
        toast.success('Declared Successfully', 'Skills mapped to new session.');
        navigate(ROUTES.USER.ASSESSMENT_REVIEW(res.data.id));
      }, remaining);
    } catch (err) {
      console.error(err);
      toast.error('Submission Failed', err.response?.data?.detail || 'Failed to submit skill declaration.');
      setLoading(false);
    }
  }

  const max = catalog.max_skills || 10;

  return (
    <div className="anim-fade-in" style={{ maxWidth: 640, margin: '0 auto' }}>
      <div className="page-header">
        <h2 className="page-header__title">Declare Skills</h2>
        <p className="page-header__subtitle">Directly evaluate custom skills without certificate documents</p>
      </div>

      {catalogError && (
        <p className="common-input__error" role="alert" style={{ marginBottom: 16 }}>{catalogError}</p>
      )}

      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        <CatalogPicker
          id="skill-role"
          label="Target Role / Designation"
          required
          mode="single"
          items={catalog.roles}
          value={role}
          onChange={(v) => { setRole(v); setErrors((er) => ({ ...er, role: undefined })); }}
          placeholder="Start typing, e.g. Python Developer"
          loading={catalogLoading}
          disabled={Boolean(catalogError)}
          error={errors.role}
          emptyText="No matching role. Please choose from the list."
        />

        <CatalogPicker
          id="skill-list"
          label="Declared Skills"
          required
          mode="multi"
          items={catalog.skills}
          value={skills}
          onChange={(v) => { setSkills(v); setErrors((er) => ({ ...er, skills: undefined })); }}
          placeholder="Start typing, e.g. P for Python, PHP, PyTorch…"
          max={max}
          loading={catalogLoading}
          disabled={Boolean(catalogError)}
          error={errors.skills}
          helper={`Pick up to ${max} skills you want to be tested on (${skills.length}/${max} chosen).`}
          emptyText="No matching skill. Please choose from the list."
        />

        <div style={{ display: 'flex', gap: 12, justifyContent: 'flex-end', marginTop: 12 }}>
          <Button type="button" variant="secondary" onClick={() => navigate(ROUTES.USER.NEW_ASSESSMENT)}>
            Back
          </Button>
          <Button type="submit" loading={loading} disabled={!role || !skills.length}>
            Save and Review
          </Button>
        </div>
      </form>
    </div>
  );
}
