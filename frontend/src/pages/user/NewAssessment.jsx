import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import Button from '../../components/common/Button';
import ROUTES from '../../core/routes';
import '../../styles/pages/portal.css';

const HOW_IT_WORKS = [
  {
    title: 'Add your skills',
    text: 'Upload a certificate or list your skills. SkillProof picks the topics and prepares your interview questions.',
  },
  {
    title: 'Take the AI interview',
    text: 'Answer the AI interviewer by voice or text. Follow-up questions build on your previous answers.',
  },
  {
    title: 'Get your verified report',
    text: 'Receive a score breakdown and a certificate with a QR code that employers can scan to verify it.',
  },
];

export default function NewAssessment() {
  const [selected, setSelected] = useState(null);
  const navigate = useNavigate();

  function handleProceed() {
    if (!selected) return;
    if (selected === 'certificate') {
      navigate(ROUTES.USER.CERTIFICATE_ASSESSMENT);
    } else {
      navigate(ROUTES.USER.SKILL_ASSESSMENT);
    }
  }

  return (
    <div className="page-shell page-shell--narrow anim-fade-in" style={{ paddingBottom: 48 }}>
      <div className="page-header">
        <h2 className="page-header__title">Start a New Assessment</h2>
        <p className="page-header__subtitle">Choose how you want to ingest your credentials or skills</p>
      </div>

      <div className="intake-selector page-shell__grid" style={{ marginBottom: 32 }}>
        <div
          className={`intake-card${selected === 'certificate' ? ' intake-card--selected' : ''}`}
          onClick={() => setSelected('certificate')}
        >
          <div className="intake-card__icon">📄</div>
          <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--text-primary)' }}>Certificate Upload</h3>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
            Upload a PDF or image of your course/internship certificate. Our AI will automatically parse the issuer, role, and skills.
          </p>
        </div>

        <div
          className={`intake-card${selected === 'skill_only' ? ' intake-card--selected' : ''}`}
          onClick={() => setSelected('skill_only')}
        >
          <div className="intake-card__icon">⚡</div>
          <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--text-primary)' }}>Skill-only Declaration</h3>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
            Directly enter the programming languages and skills you possess. No files or certificates required.
          </p>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 12, justifyContent: 'flex-end', marginBottom: 48 }}>
        <Button variant="secondary" onClick={() => navigate(ROUTES.USER.DASHBOARD)}>
          Cancel
        </Button>
        <Button onClick={handleProceed} disabled={!selected} shimmer className="common-button--shimmer-slow">
          Proceed
        </Button>
      </div>

      {/* How it works: three plain steps */}
      <div style={{ paddingTop: 32, borderTop: '1px solid var(--border)' }}>
        <div style={{ marginBottom: 20 }}>
          <h3 style={{ fontSize: 18, fontWeight: 700, color: 'var(--text-primary)' }}>
            How the assessment works
          </h3>
          <p style={{ fontSize: 14, color: 'var(--text-secondary)', marginTop: 4 }}>
            Three steps from your skills to a verified report.
          </p>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 16 }}>
          {HOW_IT_WORKS.map((step, i) => (
            <div
              key={step.title}
              style={{
                padding: 20,
                background: 'var(--surface)',
                borderRadius: 'var(--radius-lg)',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                Step {i + 1}
              </span>
              <h4 style={{ fontSize: 15, fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>{step.title}</h4>
              <p style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.5, margin: 0 }}>{step.text}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
