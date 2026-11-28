"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/lib/auth";
import {
  Activity,
  UserCheck,
  Stethoscope,
  Building2,
  ShieldCheck,
  LogOut,
  User,
} from "lucide-react";

export const Navbar = () => {
  const pathname = usePathname();
  const { user, logout } = useAuth();

  const navLinks = [
    { name: "Patient Portal", href: "/patient", icon: UserCheck, role: "patient" },
    { name: "Physician Portal", href: "/physician", icon: Stethoscope, role: "physician" },
    { name: "Hospital Portal", href: "/hospital", icon: Building2, role: "hospital_admin" },
    { name: "Admin Portal", href: "/admin", icon: ShieldCheck, role: "admin" },
  ];

  return (
    <header className="sticky top-0 z-50 bg-white/95 backdrop-blur border-b border-slate-200">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex justify-between items-center h-16">
          {/* Logo */}
          <Link href="/" className="flex items-center space-x-2">
            <div className="bg-primary-600 text-white p-2 rounded-lg">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <span className="font-bold text-lg text-slate-900 tracking-tight">CCIP</span>
              <span className="text-xs text-slate-500 block leading-none">Clinical GraphRAG</span>
            </div>
          </Link>

          {/* Portal Switcher Nav (only portals allowed for signed-in role) */}
          {user && (
            <nav className="hidden md:flex space-x-1">
              {navLinks
                .filter((link) => link.role === user.role)
                .map((link) => {
                const Icon = link.icon;
                const isActive = pathname.startsWith(link.href);
                return (
                  <Link
                    key={link.name}
                    href={link.href}
                    className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-primary-50 text-primary-700"
                        : "text-slate-600 hover:text-slate-900 hover:bg-slate-50"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                    <span>{link.name}</span>
                  </Link>
                );
              })}
            </nav>
          )}

          {/* User Profile & Role Switcher */}
          <div className="flex items-center space-x-3">
            {user ? (
              <div className="flex items-center space-x-3">
                <div className="text-right hidden sm:block">
                  <div className="text-sm font-medium text-slate-900">{user.name}</div>
                  <div className="text-xs text-primary-600 font-semibold uppercase tracking-wider">
                    {user.role.replace("_", " ")}
                  </div>
                </div>
                <button
                  onClick={logout}
                  title="Logout"
                  className="p-1.5 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <Link
                href="/login"
                className="inline-flex items-center space-x-1 text-sm bg-primary-600 text-white px-3 py-1.5 rounded-md hover:bg-primary-700"
              >
                <User className="h-4 w-4" />
                <span>Sign In</span>
              </Link>
            )}
          </div>
        </div>
      </div>
    </header>
  );
};

