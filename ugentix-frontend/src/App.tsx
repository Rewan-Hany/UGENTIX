import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AppLayout, PublicLayout } from './components/layout';
import { DesignSystemPage } from './pages/DesignSystemPage';
import { HomePage } from './pages/HomePage';
import { ProductPage } from './pages/ProductPage';
import { UseCasesPage } from './pages/UseCasesPage';
import { DocsPage } from './pages/DocsPage';
import { PricingPage } from './pages/PricingPage';
import { ResourcesPage } from './pages/ResourcesPage';
import { ScrollManager } from './components/layout/ScrollManager';
import { ForgotPasswordPage } from './pages/auth/ForgotPasswordPage';
import { LoginPage } from './pages/auth/LoginPage';
import { ResetPasswordPage } from './pages/auth/ResetPasswordPage';
import { SignupPage } from './pages/auth/SignupPage';
import { ApplicationDetailsPage } from './pages/app/ApplicationDetailsPage';
import { ApplicationsPage } from './pages/app/ApplicationsPage';
import { DashboardPage } from './pages/app/DashboardPage';
import { NewApplicationPage } from './pages/app/NewApplicationPage';
import { ProvidersPage } from './pages/app/ProvidersPage';
import { EvaluationPage } from './pages/evaluation/EvaluationPage';
import { MarketPage } from './pages/market/MarketPage';
import { NewTestPage } from './pages/tests/NewTestPage';
import { SimulationDetailsPage } from './pages/simulations/SimulationDetailsPage';
import { SimulationLivePage } from './pages/simulations/SimulationLivePage';
import { SimulationsPage } from './pages/simulations/SimulationsPage';
import { IssueDetailsPage } from './pages/issues/IssueDetailsPage';
import { IssuesPage } from './pages/issues/IssuesPage';
import { NotificationsPage } from './pages/account/NotificationsPage';
import { ProfilePage } from './pages/account/ProfilePage';
import { SettingsPage } from './pages/account/SettingsPage';
import { AnalyticsPage } from './pages/analytics/AnalyticsPage';
import { ReportDetailsPage } from './pages/reports/ReportDetailsPage';
import { ReportsPage } from './pages/reports/ReportsPage';
import { HowItWorksPage } from './pages/HowItWorksPage';
import { PlaceholderPage } from './pages/PlaceholderPage';
import { OptimizationPage } from './pages/OptimizationPage';
import { AnalysesPage } from './pages/analysis/AnalysesPage';
import { AnalysisPage } from './pages/analysis/AnalysisPage';

function RedirectKeepSearch({ to }: { to: string }) {
  const { search } = useLocation();
  return <Navigate to={`${to}${search}`} replace />;
}

export default function App() {
  return (
    <>
    <ScrollManager />
    <Routes>
      <Route element={<PublicLayout />}>
        <Route index element={<HomePage />} />
        <Route path="product" element={<ProductPage />} />
        <Route path="login" element={<LoginPage />} />
        <Route path="signup" element={<SignupPage />} />
        <Route path="forgot-password" element={<ForgotPasswordPage />} />
        <Route path="reset-password" element={<ResetPasswordPage />} />
        <Route path="how-it-works" element={<HowItWorksPage />} />
        <Route path="use-cases" element={<UseCasesPage />} />
        <Route path="pricing" element={<PricingPage />} />
        <Route path="docs" element={<DocsPage />} />
        <Route path="resources" element={<ResourcesPage />} />
        <Route path="design-system" element={<DesignSystemPage />} />
      </Route>
      <Route element={<AppLayout />}>
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="applications" element={<ApplicationsPage />} />
        <Route path="applications/new" element={<NewApplicationPage />} />
        <Route path="applications/:id" element={<ApplicationDetailsPage />} />
        <Route path="app" element={<Navigate to="/dashboard" replace />} />
        <Route path="agents" element={<Navigate to="/dashboard" replace />} />
        <Route path="providers" element={<ProvidersPage />} />
        <Route path="market" element={<MarketPage />} />
        <Route path="analyses" element={<AnalysesPage />} />
        <Route path="analyses/:id" element={<AnalysisPage />} />
        <Route path="tests/new" element={<NewTestPage />} />
        <Route path="app/new-test" element={<RedirectKeepSearch to="/tests/new" />} />
        <Route path="simulations" element={<SimulationsPage />} />
        <Route path="simulations/:id/live" element={<SimulationLivePage />} />
        <Route path="simulations/:id" element={<SimulationDetailsPage />} />
        <Route path="app/simulation" element={<Navigate to="/simulations" replace />} />
        <Route path="issues" element={<IssuesPage />} />
        <Route path="issues/:id" element={<IssueDetailsPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="reports/:id" element={<ReportDetailsPage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
        <Route path="evaluation" element={<EvaluationPage />} />
        <Route path="optimization" element={<OptimizationPage />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="app/reports" element={<Navigate to="/reports" replace />} />
        <Route path="app/agents" element={<Navigate to="/agents" replace />} />
      </Route>
      <Route path="*" element={<PlaceholderPage title="Page not found" />} />
    </Routes>
    </>
  );
}
