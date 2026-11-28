"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { authApi } from "@/lib/api";
import { Role } from "@/lib/types";
import { UserCheck, Stethoscope, Building2, ShieldCheck, Activity, AlertTriangle } from "lucide-react";

export default function LoginPage() {
  const router = useRouter();
  const { login, setSession } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [selectedRole, setSelectedRole] = useState<Role>("patient");
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const roles = [
    { id: "patient", label: "Patient / Consumer", icon: UserCheck, path: "/patient" },
    { id: "physician", label: "Physician / Specialist", icon: Stethoscope, path: "/physician" },
    { id: "hospital_admin", label: "Hospital Administrator", icon: Building2, path: "/hospital" },
    { id: "admin", label: "Super Admin", icon: ShieldCheck, path: "/admin" },
  ];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setLoading(true);

    try {
      if (mode === "register") {
        const regRole = selectedRole === "admin" ? "patient" : selectedRole;
        await authApi.register({
          email: email.trim(),
          password,
          full_name: fullName.trim(),
          phone: phone.trim() || undefined,
          role: regRole,
        });
      }

      const res = await authApi.login({ email: email.trim(), password });
      const data = res.data?.data || res.data;
      const apiUser = data.user || {};
      const role = (apiUser.role || selectedRole) as Role;

      setSession(data.access_token, {
        id: apiUser.id || apiUser.user_id,
        email: apiUser.email || email.trim(),
        name: apiUser.full_name || fullName.trim() || email.trim(),
        role,
        tenant_id: apiUser.tenant_id,
      });

      const target = roles.find((r) => r.id === role)?.path || "/";
      router.push(target);
    } catch (err: any) {
      const detail =
        err?.response?.data?.message ||
        err?.response?.data?.detail?.[0]?.msg ||
        err?.response?.data?.detail ||
        err?.message ||
        "Authentication failed";
      setErrorMsg(typeof detail === "string" ? detail : JSON.stringify(detail));
    } finally {
      setLoading(false);
    }
  };

  const handleDemoLogin = () => {
    login(selectedRole, email || undefined);
    const target = roles.find((r) => r.id === selectedRole)?.path || "/";
    router.push(target);
  };

  return (
    <div className="max-w-md mx-auto my-12 bg-white rounded-xl border border-slate-200 p-8 shadow-sm">
      <div className="text-center mb-6">
        <div className="inline-flex bg-blue-600 text-white p-3 rounded-xl mb-3">
          <Activity className="h-6 w-6" />
        </div>
        <h1 className="text-xl font-bold text-slate-900">
          {mode === "login" ? "Sign in to CCIP" : "Create CCIP Account"}
        </h1>
        <p className="text-xs text-slate-500 mt-1">
          {mode === "login"
            ? "Sign in with your account or switch to Create Account"
            : "Register as a Patient, Physician, or Hospital Administrator"}
        </p>
      </div>

      {/* Mode Tabs */}
      <div className="grid grid-cols-2 gap-1 bg-slate-100 p-1 rounded-lg mb-5">
        <button
          type="button"
          onClick={() => {
            setMode("login");
            setErrorMsg(null);
          }}
          className={`py-1.5 text-xs font-semibold rounded-md transition-colors ${
            mode === "login" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"
          }`}
        >
          Sign In
        </button>
        <button
          type="button"
          onClick={() => {
            setMode("register");
            setErrorMsg(null);
          }}
          className={`py-1.5 text-xs font-semibold rounded-md transition-colors ${
            mode === "register" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"
          }`}
        >
          Register
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
            {mode === "register" ? "Account Role" : "Select Role"}
          </label>
          <div className="grid grid-cols-2 gap-2">
            {roles
              .filter((r) => mode === "login" || r.id !== "admin")
              .map((r) => {
                const Icon = r.icon;
                const isSelected = selectedRole === r.id;
                return (
                  <button
                    type="button"
                    key={r.id}
                    onClick={() => setSelectedRole(r.id as Role)}
                    className={`p-3 rounded-lg border text-left flex flex-col justify-between transition-all ${
                      isSelected
                        ? "border-blue-600 bg-blue-50/50 text-blue-900 ring-1 ring-blue-600"
                        : "border-slate-200 hover:border-slate-300 text-slate-700"
                    }`}
                  >
                    <Icon className={`h-5 w-5 mb-2 ${isSelected ? "text-blue-600" : "text-slate-400"}`} />
                    <span className="text-xs font-medium">{r.label}</span>
                  </button>
                );
              })}
          </div>
        </div>

        {mode === "register" && (
          <>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Full Name *</label>
              <input
                required
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Rohan Verma"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Phone Number</label>
              <input
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+91 9876543210"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
          </>
        )}

        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1">Email Address *</label>
          <input
            required
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1">
            Password * {mode === "register" && <span className="text-[10px] text-slate-400">(8+ chars, A-Z, a-z, 0-9)</span>}
          </label>
          <input
            required
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
            className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        {errorMsg && (
          <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-900 flex items-start space-x-2">
            <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
            <span>{errorMsg}</span>
          </div>
        )}

        <button
          type="submit"
          disabled={loading}
          className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white py-2.5 rounded-lg text-sm font-semibold transition-colors"
        >
          {loading
            ? mode === "register"
              ? "Creating Account..."
              : "Signing In..."
            : mode === "register"
            ? `Register as ${roles.find((r) => r.id === selectedRole)?.label}`
            : "Sign In"}
        </button>

        {mode === "login" && (
          <button
            type="button"
            onClick={handleDemoLogin}
            className="w-full border border-slate-300 hover:bg-slate-50 text-slate-700 py-2 rounded-lg text-xs font-medium transition-colors"
          >
            Quick Demo Preview as {roles.find((r) => r.id === selectedRole)?.label}
          </button>
        )}
      </form>
    </div>
  );
}
