import { Suspense } from 'react';
import PageErrorBoundary, { lazyPage } from './components/common/PageErrorBoundary';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import ROUTES from './core/routes';
import ProtectedRoute, { GuestRoute } from './core/auth/ProtectedRoute';

// ── Layouts ──────────────────────────────────────────────────────────────────
import PublicLayout from './layouts/PublicLayout';
import UserLayout from './layouts/UserLayout';
import OrganisationLayout from './layouts/OrganisationLayout';
import AdminLayout from './layouts/AdminLayout';

// Pages are loaded on demand (code-splitting) so the first load only downloads
// the page being opened, not all three portals.

// ── Pages: Public ────────────────────────────────────────────────────────────
// The landing page is the first screen most visitors see, so it ships in the
// main bundle instead of waiting for a separate chunk to download.
import LandingPage from './pages/public/LandingPage';
const NotFound = lazyPage(() => import('./pages/public/NotFound'));
const OrganizationLandingPage = lazyPage(() => import('./pages/public/OrganizationLandingPage'));
const HowItWorks = lazyPage(() => import('./pages/public/HowItWorks'));
const Security = lazyPage(() => import('./pages/public/Security'));
const PublicReportVerify = lazyPage(() => import('./pages/public/PublicReportVerify'));
const PublicCredentialVerify = lazyPage(() => import('./pages/public/PublicCredentialVerify'));
const LoadingDemosPage = lazyPage(() => import('./pages/public/LoadingDemosPage'));
const AmbientEffectsDemoPage = lazyPage(() => import('./pages/public/AmbientEffectsDemoPage'));

// ── Pages: Candidate / User Portal ───────────────────────────────────────────
const UserSignIn = lazyPage(() => import('./pages/user/SignIn'));
const UserSignUp = lazyPage(() => import('./pages/user/SignUp'));
const UserForgotPassword = lazyPage(() => import('./pages/user/ForgotPassword'));
const UserAccountTypeSetup = lazyPage(() => import('./pages/user/AccountTypeSetup'));
const UserFaceRegistration = lazyPage(() => import('./pages/user/FaceRegistration'));
const UserVoiceRegistration = lazyPage(() => import('./pages/user/VoiceRegistration'));
const UserDashboard = lazyPage(() => import('./pages/user/Dashboard'));
const UserNewAssessment = lazyPage(() => import('./pages/user/NewAssessment'));
const UserCertificateAssessment = lazyPage(() => import('./pages/user/CertificateAssessment'));
const UserSkillAssessment = lazyPage(() => import('./pages/user/SkillAssessment'));
const UserAssessmentReview = lazyPage(() => import('./pages/user/AssessmentReview'));
const UserInterviewCheck = lazyPage(() => import('./pages/user/InterviewCheck'));
const BiometricCheckPage = lazyPage(() => import('./pages/user/BiometricCheckPage'));
const UserInterviewSession = lazyPage(() => import('./pages/user/InterviewSession'));
const UserInterviewProcessing = lazyPage(() => import('./pages/user/InterviewProcessing'));
const UserReportsList = lazyPage(() => import('./pages/user/ReportsList'));
const UserReportDetail = lazyPage(() => import('./pages/user/ReportDetail'));
const UserCertificates = lazyPage(() => import('./pages/user/Certificates'));
const UserOrganizations = lazyPage(() => import('./pages/user/Organizations'));
const UserProfile = lazyPage(() => import('./pages/user/Profile'));
const UserSettings = lazyPage(() => import('./pages/user/Settings'));
const UserNotifications = lazyPage(() => import('./pages/user/Notifications'));
const UserDrives = lazyPage(() => import('./pages/user/Drives'));
const UserJoinDrive = lazyPage(() => import('./pages/user/JoinDrive'));

// ── Pages: Organisation Portal ───────────────────────────────────────────────
const OrgSignIn = lazyPage(() => import('./pages/org/SignIn'));
const OrgSignUp = lazyPage(() => import('./pages/org/SignUp'));
const OrgPendingApproval = lazyPage(() => import('./pages/org/PendingApproval'));
const OrgGoogleOnboard = lazyPage(() => import('./pages/org/GoogleOnboard'));
const OrgDashboard = lazyPage(() => import('./pages/org/Dashboard'));
const OrgCandidates = lazyPage(() => import('./pages/org/Candidates'));
const OrgCandidateDetail = lazyPage(() => import('./pages/org/CandidateDetail'));
const OrgReports = lazyPage(() => import('./pages/org/Reports'));
const OrgQRVerification = lazyPage(() => import('./pages/org/QRVerification'));
const OrgAnalytics = lazyPage(() => import('./pages/org/Analytics'));
const OrgDrives = lazyPage(() => import('./pages/org/Drives'));
const OrgDriveDetail = lazyPage(() => import('./pages/org/DriveDetail'));
const OrgProfile = lazyPage(() => import('./pages/org/Profile'));
const OrgSettings = lazyPage(() => import('./pages/org/Settings'));

// ── Pages: Admin Portal ──────────────────────────────────────────────────────
const AdminLogin = lazyPage(() => import('./pages/admin/Login'));
const AdminTwoFactorVerify = lazyPage(() => import('./pages/admin/TwoFactorVerify'));
const AdminDashboard = lazyPage(() => import('./pages/admin/Dashboard'));
const AdminOrgsList = lazyPage(() => import('./pages/admin/OrganizationsList'));
const AdminOrgCreate = lazyPage(() => import('./pages/admin/OrganizationCreate'));
const AdminOrgDetail = lazyPage(() => import('./pages/admin/OrganizationDetail'));
const AdminOrgEdit = lazyPage(() => import('./pages/admin/OrganizationEdit'));
const AdminUsers = lazyPage(() => import('./pages/admin/Users'));
const AdminAssessments = lazyPage(() => import('./pages/admin/Assessments'));
const AdminActivity = lazyPage(() => import('./pages/admin/Activity'));
const AdminSettings = lazyPage(() => import('./pages/admin/Settings'));

import NetworkStatusFallback from './components/common/NetworkStatusFallback';
import CursorSpark from './components/common/CursorSpark';
import AppInitialSplash from './components/common/AppInitialSplash';
import AmbientHudRings from './components/common/AmbientHudRings';
import CommandPalette from './components/common/CommandPalette';

export default function App() {
  return (
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppInitialSplash />
      <AmbientHudRings />
      <CommandPalette />
      <CursorSpark />
      <NetworkStatusFallback />
      <PageErrorBoundary>
      <Suspense fallback={<div className="route-loading" aria-busy="true" />}>
      <Routes>
        {/* ── 1. Public Marketing Routes & QR Audit Verification ──────────────── */}
        <Route path="/verify/:id" element={<PublicReportVerify />} />
        <Route path="/credential/:hash" element={<PublicCredentialVerify />} />
        <Route path="/verify/credential/:hash" element={<PublicCredentialVerify />} />
        <Route path="/loading-demos" element={<LoadingDemosPage />} />
        <Route path="/loading-demos/:animId" element={<LoadingDemosPage />} />
        <Route path="/ambient-demos" element={<AmbientEffectsDemoPage />} />
        <Route element={<PublicLayout />}>
          <Route path={ROUTES.HOME} element={<LandingPage />} />
          <Route path={ROUTES.FOR_ORGANISATIONS} element={<OrganizationLandingPage />} />
          <Route path={ROUTES.HOW_IT_WORKS} element={<HowItWorks />} />
          <Route path={ROUTES.SECURITY} element={<Security />} />
        </Route>

        {/* ── 2. Guest-Only Auth Routes (No login required) ───────────────────── */}
        {/* Candidate Auth */}
        <Route
          path={ROUTES.USER.SIGNIN}
          element={
            <GuestRoute role="user">
              <UserSignIn />
            </GuestRoute>
          }
        />
        <Route
          path={ROUTES.USER.SIGNUP}
          element={
            <GuestRoute role="user">
              <UserSignUp />
            </GuestRoute>
          }
        />
        <Route path={ROUTES.USER.FORGOT_PASSWORD} element={<UserForgotPassword />} />

        {/* Organisation Auth */}
        <Route
          path={ROUTES.ORG.SIGNIN}
          element={
            <GuestRoute role="org">
              <OrgSignIn />
            </GuestRoute>
          }
        />
        <Route
          path={ROUTES.ORG.SIGNUP}
          element={
            <GuestRoute role="org">
              <OrgSignUp />
            </GuestRoute>
          }
        />
        <Route path={ROUTES.ORG.PENDING} element={<OrgPendingApproval />} />
        <Route
          path={ROUTES.ORG.GOOGLE_ONBOARD}
          element={
            <ProtectedRoute requiredRole="org">
              <OrgGoogleOnboard />
            </ProtectedRoute>
          }
        />

        {/* System Admin Auth */}
        <Route
          path={ROUTES.ADMIN.LOGIN}
          element={
            <GuestRoute role="admin">
              <AdminLogin />
            </GuestRoute>
          }
        />
        <Route path={ROUTES.ADMIN.TWO_FACTOR} element={<AdminTwoFactorVerify />} />

        {/* ── 3. Protected Candidate / User Routes ────────────────────────────── */}
        <Route
          path={ROUTES.USER.ACCOUNT_TYPE}
          element={
            <ProtectedRoute requiredRole="user">
              <UserAccountTypeSetup />
            </ProtectedRoute>
          }
        />
        <Route
          path={ROUTES.USER.FACE_REGISTRATION}
          element={
            <ProtectedRoute requiredRole="user">
              <UserFaceRegistration />
            </ProtectedRoute>
          }
        />
        <Route
          path={ROUTES.USER.VOICE_REGISTRATION}
          element={
            <ProtectedRoute requiredRole="user">
              <UserVoiceRegistration />
            </ProtectedRoute>
          }
        />

        <Route
          element={
            <ProtectedRoute requiredRole="user">
              <UserLayout pageTitle="" />
            </ProtectedRoute>
          }
        >
          <Route path={ROUTES.USER.DASHBOARD} element={<UserDashboard />} />
          <Route path={ROUTES.USER.NEW_ASSESSMENT} element={<UserNewAssessment />} />
          <Route path={ROUTES.USER.CERTIFICATE_ASSESSMENT} element={<UserCertificateAssessment />} />
          <Route path={ROUTES.USER.SKILL_ASSESSMENT} element={<UserSkillAssessment />} />
          <Route path={ROUTES.USER.ASSESSMENT_REVIEW()} element={<UserAssessmentReview />} />
          <Route path={ROUTES.USER.INTERVIEW_CHECK()} element={<UserInterviewCheck />} />
          <Route path={ROUTES.USER.BIOMETRIC_CHECK} element={<BiometricCheckPage />} />
          <Route path={ROUTES.USER.INTERVIEW_SESSION()} element={<UserInterviewSession />} />
          <Route path={ROUTES.USER.INTERVIEW_PROCESSING()} element={<UserInterviewProcessing />} />
          <Route path={ROUTES.USER.REPORTS_LIST} element={<UserReportsList />} />
          <Route path={ROUTES.USER.REPORT_DETAIL()} element={<UserReportDetail />} />
          <Route path={ROUTES.USER.CERTIFICATES} element={<UserCertificates />} />
          <Route path={ROUTES.USER.ORGANIZATIONS} element={<UserOrganizations />} />
          <Route path={ROUTES.USER.PROFILE} element={<UserProfile />} />
          <Route path={ROUTES.USER.SETTINGS} element={<UserSettings />} />
          <Route path={ROUTES.USER.NOTIFICATIONS} element={<UserNotifications />} />
          <Route path={ROUTES.USER.DRIVES} element={<UserDrives />} />
          <Route path={ROUTES.USER.JOIN_DRIVE()} element={<UserJoinDrive />} />
        </Route>

        {/* ── 4. Protected Organisation Routes ────────────────────────────────── */}
        <Route
          element={
            <ProtectedRoute requiredRole="org">
              <OrganisationLayout pageTitle="Institution Portal" />
            </ProtectedRoute>
          }
        >
          <Route path={ROUTES.ORG.DASHBOARD} element={<OrgDashboard />} />
          <Route path={ROUTES.ORG.CANDIDATES} element={<OrgCandidates />} />
          <Route path={ROUTES.ORG.CANDIDATE_DETAIL()} element={<OrgCandidateDetail />} />
          <Route path={ROUTES.ORG.REPORTS_LIST} element={<OrgReports />} />
          <Route path={ROUTES.ORG.QR_VERIFY} element={<OrgQRVerification />} />
          <Route path={ROUTES.ORG.ANALYTICS} element={<OrgAnalytics />} />
          <Route path={ROUTES.ORG.DRIVES} element={<OrgDrives />} />
          <Route path={ROUTES.ORG.DRIVE_DETAIL()} element={<OrgDriveDetail />} />
          <Route path={ROUTES.ORG.PROFILE} element={<OrgProfile />} />
          <Route path={ROUTES.ORG.SETTINGS} element={<OrgSettings />} />
        </Route>

        {/* ── 5. Protected System Admin Routes ────────────────────────────────── */}
        <Route
          element={
            <ProtectedRoute requiredRole="admin">
              <AdminLayout pageTitle="System Admin Panel" />
            </ProtectedRoute>
          }
        >
          <Route path={ROUTES.ADMIN.DASHBOARD} element={<AdminDashboard />} />
          <Route path={ROUTES.ADMIN.ORGS_LIST} element={<AdminOrgsList />} />
          <Route path={ROUTES.ADMIN.ORG_CREATE} element={<AdminOrgCreate />} />
          <Route path={ROUTES.ADMIN.ORG_DETAIL()} element={<AdminOrgDetail />} />
          <Route path={ROUTES.ADMIN.ORG_EDIT()} element={<AdminOrgEdit />} />
          <Route path={ROUTES.ADMIN.USERS} element={<AdminUsers />} />
          <Route path={ROUTES.ADMIN.ASSESSMENTS} element={<AdminAssessments />} />
          <Route path={ROUTES.ADMIN.ACTIVITY} element={<AdminActivity />} />
          <Route path={ROUTES.ADMIN.SETTINGS} element={<AdminSettings />} />
        </Route>

        {/* ── 6. Fallback: friendly "page not found" with links to each portal ── */}
        <Route element={<PublicLayout />}>
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
      </Suspense>
      </PageErrorBoundary>
    </BrowserRouter>
  );
}
