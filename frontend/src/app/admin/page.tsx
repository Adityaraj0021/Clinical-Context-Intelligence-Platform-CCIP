"use client";

import React, { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { auditApi } from "@/lib/api";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import {
  Download,
  Filter,
  RefreshCw,
} from "lucide-react";

interface LiveAuditRow {
  id: string;
  created_at?: string;
  timestamp?: string;
  user_id?: string;
  user_role?: string;
  action: string;
  resource_type: string;
  patient_id?: string | null;
  purpose?: string | null;
  ip_address?: string | null;
  outcome?: string;
}

export default function AdminPortalPage() {
  const { user } = useAuth();
  const [filterAction, setFilterAction] = useState("ALL");
  const [auditLogs, setAuditLogs] = useState<LiveAuditRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const loadLogs = async (actionFilter: string) => {
    setLoading(true);
    setError(null);
    try {
      const params: Record<string, string | number> = { limit: 50 };
      if (actionFilter !== "ALL") params.action = actionFilter;
      const res = await auditApi.getLogs(params);
      const payload: any = res.data;
      const items = payload?.items || payload?.data?.items || [];
      setAuditLogs(items);
    } catch (err: any) {
      setError(err?.response?.data?.message || "Unable to load live audit logs from /api/v1/audit/events.");
      setAuditLogs([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!user || user.role !== "admin") return;
    loadLogs(filterAction);
  }, [user, filterAction]);

  const handleExportCsv = async () => {
    setExporting(true);
    try {
      const params: Record<string, string | number> = { limit: 500 };
      if (filterAction !== "ALL") params.action = filterAction;
      const res = await auditApi.exportCsv(params);
      const blob = new Blob([res.data], { type: "text/csv;charset=utf-8;" });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ccip_audit_export_${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      setError("Failed to export audit CSV from /api/v1/audit/compliance/export.");
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Admin Header */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h1 className="text-2xl font-bold text-slate-900">Platform Governance & Security Audit</h1>
            <Badge variant="purple">HIPAA & GDPR Compliant</Badge>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Immutable append-only audit trail in <code>audit_schema.audit_logs</code>. Monitoring all electronic health record access.
          </p>
        </div>

        <div className="flex items-center space-x-2">
          <Button size="sm" variant="secondary" onClick={() => loadLogs(filterAction)} disabled={loading}>
            <RefreshCw className={`h-4 w-4 mr-1.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
          <Button size="sm" onClick={handleExportCsv} disabled={exporting}>
            <Download className="h-4 w-4 mr-1.5" />
            {exporting ? "Exporting..." : "Export Audit Trail (CSV)"}
          </Button>
        </div>
      </div>

      {/* Filter and Table Card */}
      <Card
        title="Access & Mutation Event Stream"
        subtitle="Live audit records from audit-service"
        action={
          <div className="flex items-center space-x-2">
            <Filter className="h-3.5 w-3.5 text-slate-400" />
            <select
              value={filterAction}
              onChange={(e) => setFilterAction(e.target.value)}
              className="text-xs border border-slate-300 rounded px-2 py-1 bg-white focus:outline-none"
            >
              <option value="ALL">All Actions</option>
              <option value="READ">READ (Access)</option>
              <option value="WRITE">WRITE (Mutation)</option>
              <option value="DELETE">DELETE</option>
              <option value="EXPORT">EXPORT</option>
              <option value="CONSENT_GRANT">CONSENT_GRANT</option>
            </select>
          </div>
        }
      >
        {error && (
          <div className="mb-3 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            {error}
          </div>
        )}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 uppercase tracking-wider text-[10px] border-b">
              <tr>
                <th className="py-2.5 px-3">Timestamp (UTC)</th>
                <th className="py-2.5 px-3">Actor / Role</th>
                <th className="py-2.5 px-3">Action</th>
                <th className="py-2.5 px-3">Resource Type</th>
                <th className="py-2.5 px-3">Patient Context</th>
                <th className="py-2.5 px-3">Purpose</th>
                <th className="py-2.5 px-3">IP Address</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 font-mono">
              {loading ? (
                <tr>
                  <td colSpan={7} className="py-6 text-center text-slate-500 font-sans">
                    Loading live audit events...
                  </td>
                </tr>
              ) : auditLogs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-6 text-center text-slate-500 font-sans">
                    No audit events recorded for the selected filter.
                  </td>
                </tr>
              ) : (
                auditLogs.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-50/50">
                    <td className="py-2.5 px-3 text-slate-500 font-sans">
                      {log.created_at || log.timestamp || "—"}
                    </td>
                    <td className="py-2.5 px-3 font-sans">
                      <span className="font-medium text-slate-900">{log.user_id || "System"}</span>
                      <span className="text-[10px] text-slate-400 block uppercase font-mono">
                        {log.user_role || "—"}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      <Badge variant={log.action === "READ" ? "blue" : log.action === "WRITE" ? "emerald" : "amber"}>
                        {log.action}
                      </Badge>
                    </td>
                    <td className="py-2.5 px-3 font-sans text-slate-800">{log.resource_type}</td>
                    <td className="py-2.5 px-3 font-sans text-slate-600">{log.patient_id || "System"}</td>
                    <td className="py-2.5 px-3 font-sans text-slate-500">{log.purpose || "—"}</td>
                    <td className="py-2.5 px-3 text-slate-400">{log.ip_address || "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

