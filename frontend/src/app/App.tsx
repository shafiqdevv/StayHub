import { Link, Outlet, Route, Routes } from "react-router-dom";
import { HomePage } from "../features/home/HomePage";

function AppShell() {
  return (
    <>
      <header className="site-header">
        <Link className="brand" to="/">
          StayHub
        </Link>
        <nav aria-label="Main navigation">
          <Link to="/">Home</Link>
        </nav>
      </header>
      <main className="page-content">
        <Outlet />
      </main>
    </>
  );
}

function NotFoundPage() {
  return (
    <section className="surface">
      <h1>Page not found</h1>
      <p>The page you requested does not exist.</p>
      <Link to="/">Return home</Link>
    </section>
  );
}

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<HomePage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
