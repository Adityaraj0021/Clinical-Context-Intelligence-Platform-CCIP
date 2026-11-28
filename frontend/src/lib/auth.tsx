"use client";

import React, { createContext, useContext, useState, useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { User, Role } from "./types";

const PROTECTED_PREFIXES = ["/patient", "/physician", "/hospital", "/admin"];

const ROLE_HOME: Record<Role, string> = {
  patient: "/patient",
  physician: "/physician",
  hospital_admin: "/hospital",
  admin: "/admin",
};

const ROLE_ALLOWED_PREFIXES: Record<Role, string[]> = {
  patient: ["/patient"],
  physician: ["/physician"],
  hospital_admin: ["/hospital"],
  admin: ["/admin"],
};

interface AuthContextType {
  user: User | null;
  token: string | null;
  login: (role: Role, email?: string) => void;
  setSession: (token: string, user: User) => void;
  logout: () => void;
  isAuthenticated: boolean;
}

const AuthContext = createContext<AuthContextType>({
  user: null,
  token: null,
  login: () => {},
  setSession: () => {},
  logout: () => {},
  isAuthenticated: false,
});

const DEMO_USERS: Record<Role, User> = {
  patient: {
    id: "550e8400-e29b-41d4-a716-446655440000",
    name: "Rohan Verma",
    email: "rohan.verma@example.com",
    role: "patient",
    tenant_id: "tenant-demo-1",
    patient_id: "550e8400-e29b-41d4-a716-446655440000",
  },
  physician: {
    id: "usr-doc-101",
    name: "Dr. Ananya Sharma, MD",
    email: "ananya.sharma@apollo.org",
    role: "physician",
    tenant_id: "tenant-demo-1",
    facility_name: "Apollo Multispeciality Hospital",
  },
  hospital_admin: {
    id: "usr-hosp-201",
    name: "Rajesh Iyer",
    email: "admin@maxhealth.org",
    role: "hospital_admin",
    tenant_id: "tenant-demo-1",
    facility_name: "Max Healthcare Institute",
  },
  admin: {
    id: "usr-admin-001",
    name: "Platform Super Admin",
    email: "admin@ccip.health",
    role: "admin",
    tenant_id: "tenant-demo-1",
  },
};

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [authReady, setAuthReady] = useState(false);

  useEffect(() => {
    const savedToken = localStorage.getItem("ccip_token");
    const savedUser = localStorage.getItem("ccip_user");
    if (savedToken && savedUser) {
      try {
        setToken(savedToken);
        setUser(JSON.parse(savedUser));
      } catch (e) {
        localStorage.removeItem("ccip_token");
        localStorage.removeItem("ccip_user");
      }
    }
    setAuthReady(true);
  }, []);

  useEffect(() => {
    if (!authReady) return;
    const isProtected = PROTECTED_PREFIXES.some((prefix) => pathname.startsWith(prefix));
    if (isProtected && !user) {
      router.replace("/login");
      return;
    }
    if (isProtected && user) {
      const allowed = ROLE_ALLOWED_PREFIXES[user.role] || [];
      const hasAccess = allowed.some((prefix) => pathname.startsWith(prefix));
      if (!hasAccess) {
        router.replace(ROLE_HOME[user.role] || "/");
      }
    }
  }, [authReady, user, pathname, router]);

  const login = (role: Role, customEmail?: string) => {
    const mockUser = {
      ...DEMO_USERS[role],
      email: customEmail || DEMO_USERS[role].email,
    };
    const mockToken = `mock_jwt_token_${role}_${Date.now()}`;
    setUser(mockUser);
    setToken(mockToken);
    localStorage.setItem("ccip_token", mockToken);
    localStorage.setItem("ccip_user", JSON.stringify(mockUser));
  };

  const setSession = (newToken: string, newUser: User) => {
    setUser(newUser);
    setToken(newToken);
    localStorage.setItem("ccip_token", newToken);
    localStorage.setItem("ccip_user", JSON.stringify(newUser));
  };

  const logout = () => {
    setUser(null);
    setToken(null);
    localStorage.removeItem("ccip_token");
    localStorage.removeItem("ccip_user");
    router.push("/");
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        login,
        setSession,
        logout,
        isAuthenticated: !!user,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);

