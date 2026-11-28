"use client";

import React from "react";
import Link from "next/link";
import { useAuth } from "@/lib/auth";
import {
  UserCheck,
  Stethoscope,
  Building2,
  ShieldCheck,
  BrainCircuit,
  Network,
  Lock,
  ArrowRight,
  Database,
  Cpu,
} from "lucide-react";

export default function HomePage() {
  const { user } = useAuth();

  const portals = [
    {
      title: "Patient Portal",
      desc: "View longitudinal clinical history, lab trends, active prescriptions, manage ABHA and ABDM consent.",
      role: "patient",
      href: "/patient",
      icon: UserCheck,
      color: "from-blue-500 to-cyan-500",
      features: ["Timeline of Care", "Lab Results Trends", "ABHA & Consent Manager", "AI Health Assistant"],
    },
    {
      title: "Physician Portal",
      desc: "Cross-hospital patient context synthesis powered by GraphRAG, interactive Neo4j graphs, and conflict detection.",
      role: "physician",
      href: "/physician",
      icon: Stethoscope,
      color: "from-teal-500 to-emerald-600",
      features: ["GraphRAG Clinical Synthesis", "Multi-Hop Knowledge Graph", "Cross-Hospital Conflicts", "Clinical Q&A"],
    },
    {
      title: "Hospital Portal",
      desc: "Facility management, bulk FHIR bundle ingestion, ABDM HIP/HIU integration monitoring, and staff rosters.",
      role: "hospital_admin",
      href: "/hospital",
      icon: Building2,
      color: "from-amber-500 to-orange-600",
      features: ["Bulk FHIR Ingestion", "Facility Configuration", "Department & Staff Roles", "Integration Telemetry"],
    },
    {
      title: "Admin Portal",
      desc: "Platform administration, multi-tenant governance, immutable HIPAA/GDPR audit logs with CSV compliance export.",
      role: "admin",
      href: "/admin",
      icon: ShieldCheck,
      color: "from-purple-600 to-indigo-600",
      features: ["Immutable Audit Trail", "HIPAA/GDPR Compliance Export", "User & Tenant Access", "Service Health"],
    },
  ];

  return (
    <div className="space-y-12">
      {/* Hero Section */}
      <section className="text-center py-10 space-y-4">
        <div className="inline-flex items-center space-x-2 bg-blue-50 text-blue-700 px-3 py-1 rounded-full text-xs font-semibold uppercase tracking-wider">
          <BrainCircuit className="h-3.5 w-3.5" />
          <span>Clinical Context Intelligence Platform</span>
        </div>
        <h1 className="text-4xl sm:text-5xl font-extrabold text-slate-900 tracking-tight max-w-3xl mx-auto">
          ABDM-Compliant Clinical <span className="text-blue-600">GraphRAG Synthesizer</span>
        </h1>
        <p className="text-base sm:text-lg text-slate-600 max-w-2xl mx-auto">
          Unifying fragmented healthcare records across India's National Health Stack. Integrating temporal knowledge graphs, semantic vector search, and LLM reasoning for high-trust clinical intelligence.
        </p>

        {/* Stats bar */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 max-w-4xl mx-auto pt-6">
          <div className="bg-white p-4 rounded-lg border border-slate-200 shadow-sm">
            <div className="text-2xl font-bold text-blue-600">12 / 12</div>
            <div className="text-xs text-slate-500 mt-1">Microservices Active</div>
          </div>
          <div className="bg-white p-4 rounded-lg border border-slate-200 shadow-sm">
            <div className="text-2xl font-bold text-teal-600">FHIR R4</div>
            <div className="text-xs text-slate-500 mt-1">Dual JSONB + MinIO</div>
          </div>
          <div className="bg-white p-4 rounded-lg border border-slate-200 shadow-sm">
            <div className="text-2xl font-bold text-emerald-600">ABDM M3</div>
            <div className="text-xs text-slate-500 mt-1">X25519 ECDH + AES-GCM</div>
          </div>
          <div className="bg-white p-4 rounded-lg border border-slate-200 shadow-sm">
            <div className="text-2xl font-bold text-purple-600">GraphRAG</div>
            <div className="text-xs text-slate-500 mt-1">Neo4j + Qdrant + LLM</div>
          </div>
        </div>
      </section>

      {/* Portals Grid */}
      <section className="space-y-6">
        <div className="text-center">
          <h2 className="text-2xl font-bold text-slate-900">Select Portal Workspace</h2>
          <p className="text-sm text-slate-500">Access role-tailored dashboards and workflows</p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {portals
            .filter((portal) => !user || portal.role === user.role)
            .map((portal) => {
            const Icon = portal.icon;
            return (
              <div
                key={portal.title}
                className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm hover:shadow-md transition-shadow flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-center space-x-3 mb-4">
                    <div className={`p-2.5 rounded-lg bg-gradient-to-br ${portal.color} text-white shadow-sm`}>
                      <Icon className="h-6 w-6" />
                    </div>
                    <div>
                      <h3 className="text-lg font-bold text-slate-900">{portal.title}</h3>
                      <span className="text-xs text-slate-400 uppercase tracking-wider font-semibold">
                        Role: {portal.role}
                      </span>
                    </div>
                  </div>
                  <p className="text-sm text-slate-600 mb-4">{portal.desc}</p>
                  <ul className="space-y-1.5 mb-6 text-xs text-slate-500">
                    {portal.features.map((feat) => (
                      <li key={feat} className="flex items-center space-x-2">
                        <span className="h-1.5 w-1.5 rounded-full bg-blue-500" />
                        <span>{feat}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <Link
                  href={user ? portal.href : "/login"}
                  className="w-full inline-flex items-center justify-center space-x-2 bg-slate-900 text-white hover:bg-blue-600 px-4 py-2.5 rounded-lg text-sm font-semibold transition-colors"
                >
                  <span>{user ? `Launch ${portal.title}` : `Sign In for ${portal.title}`}</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}

