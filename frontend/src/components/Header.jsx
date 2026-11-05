import React from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Terminal, Plus, LayoutDashboard, LogIn, LogOut } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

export const Header = () => {
  const location = useLocation();
  const { user, signOut } = useAuth();
  const navigate = useNavigate();

  const handleSignOut = async () => {
    await signOut();
    navigate('/login');
  };

  return (
    <header className="sticky top-0 z-50 glass-panel border-b border-slate-800/80 bg-slate-950/80">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          
          {/* Logo */}
          <Link to="/" className="flex items-center gap-3 group">
            <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-brand-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-brand-500/20 group-hover:scale-105 transition-transform">
              <Terminal className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold text-lg tracking-tight text-white group-hover:text-brand-400 transition-colors">
                  CodeCrew <span className="text-brand-500">AI</span>
                </span>

              </div>
              <p className="text-[11px] text-slate-400 hidden sm:block">Multi-Agent Engineering Platform</p>
            </div>
          </Link>

          {/* Navigation Links */}
          <nav className="flex items-center gap-1 sm:gap-2">
            {user ? (
              <>
                <Link
                  to="/dashboard"
                  className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs sm:text-sm font-medium transition-all ${
                    location.pathname === '/dashboard'
                      ? 'bg-slate-800 text-white border border-slate-700'
                      : 'text-slate-400 hover:text-white hover:bg-slate-900'
                  }`}
                >
                  <LayoutDashboard className="w-4 h-4 text-brand-400" />
                  <span>Dashboard</span>
                </Link>

                <Link
                  to="/create"
                  className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-xs sm:text-sm font-medium transition-all ${
                    location.pathname === '/create'
                      ? 'bg-brand-600 text-white shadow-md shadow-brand-600/30'
                      : 'bg-brand-600/90 text-white hover:bg-brand-500'
                  }`}
                >
                  <Plus className="w-4 h-4" />
                  <span>New Project</span>
                </Link>
                <button
                  onClick={handleSignOut}
                  className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-slate-400 hover:text-white hover:bg-slate-900"
                  title={`Sign out ${user.displayName || user.email}`}
                >
                  <LogOut className="w-4 h-4" />
                  <span className="hidden md:inline">Sign out</span>
                </button>
              </>
            ) : (
              <Link
                to="/login"
                className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg bg-brand-600/90 text-white hover:bg-brand-500 text-xs sm:text-sm font-medium"
              >
                <LogIn className="w-4 h-4" />
                <span>Sign in</span>
              </Link>
            )}
          </nav>


















        </div>
      </div>
    </header>
  );
};
