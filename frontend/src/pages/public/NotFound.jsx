import { Link, useLocation } from 'react-router-dom';
import ROUTES from '../../core/routes';
import '../../styles/pages/public.css';

/**
 * Shown for any address that doesn't match a page, instead of silently
 * bouncing the visitor to the homepage.
 */
export default function NotFound() {
  const { pathname } = useLocation();

  return (
    <section className="public-hero not-found anim-slide-up">
      <span className="public-hero__tagline">Error 404</span>
      <h1 className="public-hero__title">
        This page <span>doesn&apos;t exist</span>
      </h1>
      <p className="public-hero__desc">
        We couldn&apos;t find <code className="not-found__path">{pathname}</code>. It may have moved,
        or the link may be mistyped. Pick where you were heading:
      </p>

      <div className="not-found__grid">
        <Link to={ROUTES.USER.SIGNIN} className="not-found__card">
          <strong>Candidate sign in</strong>
          <span>Take assessments and see your reports</span>
        </Link>
        <Link to={ROUTES.ORG.SIGNIN} className="not-found__card">
          <strong>Organisation sign in</strong>
          <span>Manage drives and review candidates</span>
        </Link>
        <Link to={ROUTES.HOME} className="not-found__card">
          <strong>Back to home</strong>
          <span>Learn what SkillProof does</span>
        </Link>
      </div>
    </section>
  );
}
